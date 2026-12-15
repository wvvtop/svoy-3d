from urllib.parse import urlsplit

from app.integrations.genapi.client import GenAPIClient
from app.integrations.genapi.exceptions import (
    GenAPITemporaryError,
    GenAPIPermanentError,
    GenAPISubmissionUnknownError,
)
from app.integrations.genapi.models import GenAPIModelConfig
from app.integrations.genapi.schemas import GenAPIStatusResponse
from app.schemas.enums.order import PhotoPosition
from app.services.generation.catalog import GenerationCatalog
from app.services.generation.exceptions import (
    GenerationTemporaryError,
    GenerationPermanentError,
    GenerationProviderFailedError,
    GenerationSubmissionUnknownError,
)
from app.services.generation.provider import GenerationProvider
from app.services.generation.schemas import (
    GenerationRequest,
    GenerationHandle,
    GenerationStatusResult,
    GenerationResult,
    GenerationResultFile,
    ImagePayload,
    ProviderStatus,
)


_IMAGE_PARAM_NAMES: dict[PhotoPosition, str] = {
    PhotoPosition.FRONT: "front_image_url",
    PhotoPosition.BACK: "back_image_url",
    PhotoPosition.LEFT: "left_image_url",
    PhotoPosition.RIGHT: "right_image_url",
}


_STATUS_MAP: dict[str, ProviderStatus] = {
    "starting": ProviderStatus.QUEUED,
    "queued": ProviderStatus.QUEUED,
    "pending": ProviderStatus.QUEUED,
    "processing": ProviderStatus.PROCESSING,
    "running": ProviderStatus.PROCESSING,
    "success": ProviderStatus.SUCCEEDED,
    "succeeded": ProviderStatus.SUCCEEDED,
    "failed": ProviderStatus.FAILED,
    "error": ProviderStatus.FAILED,
}


class GenAPIProvider(GenerationProvider):
    """
    Провайдер генерации 3D-моделей через GenAPI.

    Преобразует общие структуры данных системы генерации
    в формат запросов и ответов GenAPI.

    Attributes:
        name: Имя провайдера.
        supports_presigned_urls: Поддержка временных ссылок.
        _client: HTTP-клиент GenAPI.
        _catalog: Каталог доступных моделей.
        _image_source: Способ передачи фотографий.
    """

    name = "genapi"

    def __init__(
        self,
        client: GenAPIClient,
        catalog: GenerationCatalog,
        image_source: str = "minio",
    ) -> None:
        """
        Инициализирует провайдера GenAPI.

        Args:
            client: HTTP-клиент GenAPI.
            catalog: Общий каталог моделей генерации.
            image_source: Способ передачи изображений
                (minio или direct).

        Returns:
            None.

        Raises:
            ValueError: Указан неизвестный способ
                передачи фотографий.
        """

        if image_source not in ("minio", "direct"):
            raise ValueError(
                f"Неизвестный источник фото: {image_source}"
            )

        self._client = client
        self._catalog = catalog
        self._image_source = image_source

        self.supports_presigned_urls = (
            image_source == "minio"
        )

    async def start_generation(
        self,
        request: GenerationRequest,
    ) -> GenerationHandle:
        """
        Запускает генерацию выбранной модели через GenAPI.

        Args:
            request: Данные генерации, содержащие модель,
                режим и подготовленные фотографии.

        Returns:
            GenerationHandle: Идентификатор созданной
                задачи во внешнем сервисе.

        Raises:
            GenerationTemporaryError: Временная ошибка.
            GenerationPermanentError: Некорректные данные
                генерации или конфигурации.
            GenerationSubmissionUnknownError: Результат
                создания генерации неизвестен.
        """

        model = self._catalog.get_model(
            self.name,
            request.model_name,
        )

        if not isinstance(model, GenAPIModelConfig):
            raise GenerationPermanentError(
                "Некорректная конфигурация модели GenAPI"
            )

        self._catalog.get_mode_config(
            self.name,
            request.model_name,
            request.mode,
        )

        params = self._build_image_params(request.images)

        try:
            response = await self._client.create_generation(
                network=model.network,
                model=model.api_model,
                image_params=params,
                mode=request.mode,
                textured_mesh=request.textured_mesh,
            )

        except GenAPITemporaryError as exc:
            raise GenerationTemporaryError(str(exc)) from exc

        except GenAPIPermanentError as exc:
            raise GenerationPermanentError(str(exc)) from exc

        except GenAPISubmissionUnknownError as exc:
            raise GenerationSubmissionUnknownError(
                str(exc)
            ) from exc

        return GenerationHandle(
            provider_name=self.name,
            external_id=response.request_id,
        )

    async def get_status(
        self,
        handle: GenerationHandle,
    ) -> GenerationStatusResult:
        """
        Получает и преобразует статус генерации GenAPI.

        Args:
            handle: Идентификатор внешней задачи.

        Returns:
            GenerationStatusResult: Общий статус генерации
                и информация об ошибке.

        Raises:
            GenerationTemporaryError: Временная ошибка
                получения статуса.
            GenerationPermanentError: Ошибка запроса.
        """

        response = await self._get_status_response(handle)

        status = _STATUS_MAP.get(
            response.status.lower(),
            ProviderStatus.PROCESSING,
        )

        return GenerationStatusResult(
            status=status,
            error=(
                str(response.raw.get("error")
                    or "GenAPI завершил генерацию с ошибкой")
                if status == ProviderStatus.FAILED
                else None
            ),
            raw=response.raw,
        )

    async def download_result(
        self,
        handle: GenerationHandle,
    ) -> GenerationResult:
        """
        Скачивает доступные результаты генерации.

        Args:
            handle: Идентификатор внешней задачи.

        Returns:
            GenerationResult: Полученные файлы модели.

        Raises:
            GenerationTemporaryError: Результат ещё
                не готов или произошла ошибка скачивания.
            GenerationPermanentError: Файлы отсутствуют
                или имеют некорректный формат.
            GenerationProviderFailedError: Генерация
                завершилась ошибкой.
        """

        response = await self._get_status_response(handle)

        status = _STATUS_MAP.get(
            response.status.lower(),
            ProviderStatus.PROCESSING,
        )

        if status == ProviderStatus.FAILED:
            raise GenerationProviderFailedError(
                "GenAPI завершил генерацию с ошибкой"
            )

        if status != ProviderStatus.SUCCEEDED:
            raise GenerationTemporaryError(
                "Результат генерации ещё не готов"
            )

        urls = self._extract_model_urls(response)

        if not urls:
            raise GenerationPermanentError(
                "GenAPI не вернул ссылки на модели"
            )

        files: list[GenerationResultFile] = []

        for index, url in enumerate(urls, start=1):
            try:
                data = await self._client.download_model(url)

            except GenAPITemporaryError as exc:
                raise GenerationTemporaryError(
                    str(exc)
                ) from exc

            except GenAPIPermanentError as exc:
                raise GenerationPermanentError(
                    str(exc)
                ) from exc

            if len(data) < 12 or data[:4] != b"glTF":
                raise GenerationPermanentError(
                    "Получен некорректный GLB-файл"
                )

            files.append(
                GenerationResultFile(
                    filename=f"model_{index}.glb",
                    format="glb",
                    content_type="model/gltf-binary",
                    data=data,
                )
            )

        return GenerationResult(files=files)

    async def close(self) -> None:
        """
        Закрывает HTTP-клиент провайдера.

        Returns:
            None.
        """

        await self._client.close()

    async def _get_status_response(
        self,
        handle: GenerationHandle,
    ) -> GenAPIStatusResponse:
        """
        Получает исходный ответ о статусе генерации.

        Args:
            handle: Идентификатор внешней задачи.

        Returns:
            GenAPIStatusResponse: Ответ GenAPI.

        Raises:
            GenerationTemporaryError: Временная ошибка.
            GenerationPermanentError: Ошибка запроса.
        """

        try:
            return await self._client.get_status(
                handle.external_id
            )

        except GenAPITemporaryError as exc:
            raise GenerationTemporaryError(str(exc)) from exc

        except GenAPIPermanentError as exc:
            raise GenerationPermanentError(str(exc)) from exc

    def _build_image_params(
        self,
        images: dict[PhotoPosition, ImagePayload],
    ) -> dict:
        """
        Преобразует фотографии в параметры GenAPI.

        Args:
            images: Фотографии с указанием их позиций.

        Returns:
            dict: Параметры запроса, содержащие ссылки
                или данные файлов.

        Raises:
            GenerationPermanentError: Неизвестная позиция
                фотографии или отсутствуют её данные.
        """

        params = {}

        for position, payload in images.items():
            name = _IMAGE_PARAM_NAMES.get(position)

            if name is None:
                raise GenerationPermanentError(
                    f"Неизвестная позиция фото: {position}"
                )

            if self._image_source == "minio":
                if not payload.presigned_url:
                    raise GenerationPermanentError(
                        f"Отсутствует ссылка на фото: {position}"
                    )

                params[name] = payload.presigned_url

            else:
                if not payload.data:
                    raise GenerationPermanentError(
                        f"Отсутствуют данные фото: {position}"
                    )

                params[name] = (
                    payload.filename,
                    payload.data,
                    payload.content_type,
                )

        return params

    @staticmethod
    def _extract_model_urls(
        response: GenAPIStatusResponse,
    ) -> list[str]:
        """
        Извлекает ссылки на результаты генерации.

        Поддерживает известные структуры ответов GenAPI.

        Args:
            response: Ответ GenAPI о статусе генерации.

        Returns:
            list[str]: Список уникальных ссылок на модели.
        """

        candidates = []

        for item in response.result or []:
            if isinstance(item, str):
                candidates.append(item)

            elif isinstance(item, dict):
                candidates.append(item.get("url"))

        for item in response.full_response or []:
            if isinstance(item, dict):
                candidates.append(
                    item.get("model_url") or item.get("url")
                )

        if isinstance(response.output, dict):
            for key in ("model_url", "glb_url", "url"):
                candidates.append(response.output.get(key))

        urls = []

        for candidate in candidates:
            if not isinstance(candidate, str):
                continue

            parsed = urlsplit(candidate)

            if (
                parsed.scheme in ("http", "https")
                and parsed.hostname
                and candidate not in urls
            ):
                urls.append(candidate)

        return urls