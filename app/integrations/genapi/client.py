from typing import Any

import httpx

from app.integrations.genapi.exceptions import (
    GenAPIPermanentError,
    GenAPISubmissionUnknownError,
    GenAPITemporaryError,
)
from app.integrations.genapi.schemas import (
    GenAPICreateResponse,
    GenAPIStatusResponse,
)


class GenAPIClient:
    """
    Асинхронный HTTP-клиент сервиса GenAPI.

    Обеспечивает создание генераций, получение статусов
    и скачивание файлов результатов.

    Attributes:
        _api_client: HTTP-клиент для запросов к GenAPI.
        _download_client: HTTP-клиент для скачивания файлов.
    """

    def __init__(
        self,
        api_key: str,
        base_url: str,
        request_timeout: int = 60,
        download_timeout: int = 300,
    ) -> None:
        """
        Инициализирует HTTP-клиенты GenAPI.

        Args:
            api_key: Ключ авторизации GenAPI.
            base_url: Базовый адрес API.
            request_timeout: Таймаут запросов к API в секундах.
            download_timeout: Таймаут скачивания в секундах.

        Returns:
            None.
        """

        self._api_client = httpx.AsyncClient(
            base_url=base_url.rstrip("/"),
            headers={
                "Authorization": f"Bearer {api_key}",
                "Accept": "application/json",
            },
            timeout=httpx.Timeout(
                request_timeout,
                connect=10.0,
            ),
        )

        self._download_client = httpx.AsyncClient(
            timeout=httpx.Timeout(
                download_timeout,
                connect=10.0,
            ),
        )

    async def close(self) -> None:
        """
        Закрывает HTTP-клиенты и освобождает соединения.

        Returns:
            None.
        """

        try:
            await self._api_client.aclose()
        finally:
            await self._download_client.aclose()

    @staticmethod
    def _raise_for_status(
        response: httpx.Response,
    ) -> None:
        """
        Проверяет HTTP-статус ответа.

        Args:
            response: Полученный HTTP-ответ.

        Returns:
            None.

        Raises:
            GenAPITemporaryError: Временная ошибка сервера
                или превышение лимита запросов.
            GenAPIPermanentError: Некорректный запрос
                или другой неожиданный HTTP-статус.
        """

        status_code = response.status_code

        if status_code in (408, 429) or status_code >= 500:
            raise GenAPITemporaryError(
                f"Временная ошибка GenAPI: HTTP {status_code}"
            )

        if not 200 <= status_code < 300:
            raise GenAPIPermanentError(
                f"Ошибка GenAPI: HTTP {status_code}"
            )

    @staticmethod
    def _parse_json(
        response: httpx.Response,
    ) -> dict[str, Any]:
        """
        Преобразует HTTP-ответ в словарь.

        Args:
            response: HTTP-ответ сервиса.

        Returns:
            dict[str, Any]: Данные JSON-ответа.

        Raises:
            GenAPIPermanentError: Ответ не является
                корректным JSON-объектом.
        """

        try:
            data = response.json()
        except ValueError as exc:
            raise GenAPIPermanentError(
                "GenAPI вернул некорректный JSON"
            ) from exc

        if not isinstance(data, dict):
            raise GenAPIPermanentError(
                "Ожидался JSON-объект"
            )

        return data

    async def create_generation(
        self,
        network: str,
        model: str,
        image_params: dict[str, Any],
        *,
        mode: str = "multi_view",
        textured_mesh: bool | None = None,
    ) -> GenAPICreateResponse:
        """
        Создаёт задачу генерации в GenAPI.

        Поддерживает передачу фотографий в виде ссылок
        через JSON или файлов через multipart/form-data.

        Args:
            network: Идентификатор сети GenAPI.
            model: Идентификатор модели GenAPI.
            image_params: Параметры фотографий,
                подготовленные адаптером провайдера.
            mode: Режим генерации.
            textured_mesh: Необходимость текстурирования модели.
                Если None, параметр не передаётся в GenAPI.

        Returns:
            GenAPICreateResponse: Идентификатор созданной
                задачи и информация о её состоянии.

        Raises:
            GenAPITemporaryError: Не удалось установить
                соединение с GenAPI.
            GenAPIPermanentError: Запрос отклонён.
            GenAPISubmissionUnknownError: Неизвестно,
                была ли создана задача генерации.
        """

        url = f"/api/v1/networks/{network}"

        uses_files = any(
            isinstance(value, tuple)
            for value in image_params.values()
        )

        try:
            if uses_files:
                data = {
                    "model": model,
                    "mode": mode,
                }

                files = {}

                if textured_mesh is not None:
                    data["textured_mesh"] = "true" if textured_mesh else "false"

                for key, value in image_params.items():
                    if isinstance(value, tuple):
                        files[key] = value
                    else:
                        data[key] = value

                response = await self._api_client.post(
                    url,
                    data=data,
                    files=files,
                )

            else:
                payload = {
                    "model": model,
                    "mode": mode,
                    **image_params,
                }

                if textured_mesh is not None:
                    payload["textured_mesh"] = textured_mesh

                response = await self._api_client.post(
                    url,
                    json=payload,
                )

        except (
            httpx.ConnectError,
            httpx.ConnectTimeout,
            httpx.PoolTimeout,
        ) as exc:
            raise GenAPITemporaryError(
                "Не удалось установить соединение с GenAPI"
            ) from exc

        except httpx.TransportError as exc:
            raise GenAPISubmissionUnknownError(
                "Не получено подтверждение создания генерации"
            ) from exc

        # Неопределённый результат отправки
        if (
            response.status_code == 408
            or response.status_code >= 500
        ):
            raise GenAPISubmissionUnknownError(
                f"Результат создания генерации неизвестен: "
                f"HTTP {response.status_code}"
            )

        self._raise_for_status(response)

        try:
            data = self._parse_json(response)
        except GenAPIPermanentError as exc:
            raise GenAPISubmissionUnknownError(
                "Получен некорректный ответ на создание генерации"
            ) from exc

        request_id = data.get("request_id")

        if (
            not isinstance(request_id, (str, int))
            or isinstance(request_id, bool)
            or not str(request_id).strip()
        ):
            raise GenAPISubmissionUnknownError(
                "GenAPI не вернул корректный request_id"
            )

        return GenAPICreateResponse(
            request_id=str(request_id),
            status=str(data.get("status", "starting")),
            raw=data,
        )

    async def get_status(
        self,
        request_id: str,
    ) -> GenAPIStatusResponse:
        """
        Получает текущий статус задачи генерации.

        Args:
            request_id: Идентификатор задачи в GenAPI.

        Returns:
            GenAPIStatusResponse: Статус и информация
                о результатах генерации.

        Raises:
            GenAPITemporaryError: Временная ошибка
                получения статуса.
            GenAPIPermanentError: Некорректный запрос
                или ответ сервиса.
        """

        url = f"/api/v1/request/get/{request_id}"

        try:
            response = await self._api_client.get(url)

        except httpx.TransportError as exc:
            raise GenAPITemporaryError(
                "Не удалось получить статус генерации"
            ) from exc

        self._raise_for_status(response)
        data = self._parse_json(response)

        return GenAPIStatusResponse(
            request_id=request_id,
            status=str(data.get("status", "unknown")),
            result=data.get("result"),
            full_response=data.get("full_response"),
            output=data.get("output"),
            raw=data,
        )

    async def download_model(
        self,
        url: str,
    ) -> bytes:
        """
        Скачивает файл результата генерации.

        Args:
            url: Адрес файла результата.

        Returns:
            bytes: Бинарное содержимое файла.

        Raises:
            GenAPITemporaryError: Временная ошибка скачивания.
            GenAPIPermanentError: Ошибка HTTP или пустой файл.
        """

        try:
            response = await self._download_client.get(url)

        except httpx.TransportError as exc:
            raise GenAPITemporaryError(
                "Не удалось скачать результат генерации"
            ) from exc

        self._raise_for_status(response)

        if not response.content:
            raise GenAPIPermanentError(
                "Получен пустой файл генерации"
            )

        return response.content