from abc import ABC, abstractmethod

from app.services.generation.schemas import (
    GenerationRequest,
    GenerationHandle,
    GenerationStatusResult,
    GenerationResult,
    ProviderStatus,
)


class GenerationProvider(ABC):
    """
    Абстрактный провайдер генерации 3D-моделей.

    Определяет общий интерфейс взаимодействия
    с внешними и локальными сервисами генерации.

    Attributes:
        name: Уникальное имя провайдера.
        supports_presigned_urls: Поддерживает ли провайдер
            получение фотографий по временным ссылкам.
    """

    name: str
    supports_presigned_urls: bool = False

    @abstractmethod
    async def start_generation(
        self,
        request: GenerationRequest,
    ) -> GenerationHandle:
        """
        Запускает генерацию 3D-модели у провайдера.

        Args:
            request: Данные генерации, включая выбранную
                модель, режим и фотографии.

        Returns:
            GenerationHandle: Идентификатор запущенной
                генерации во внешнем сервисе.

        Raises:
            GenerationTemporaryError: Временная ошибка,
                при которой безопасен повтор запроса.
            GenerationPermanentError: Ошибка входных данных
                или конфигурации провайдера.
            GenerationSubmissionUnknownError: Результат
                отправки запроса неизвестен.
        """

        ...

    @abstractmethod
    async def get_status(
        self,
        handle: GenerationHandle,
    ) -> GenerationStatusResult:
        """
        Получает текущее состояние генерации.

        Args:
            handle: Идентификатор задачи у провайдера.

        Returns:
            GenerationStatusResult: Статус генерации,
                прогресс выполнения и информация об ошибке.

        Raises:
            GenerationTemporaryError: Временная ошибка
                получения статуса.
            GenerationPermanentError: Невозможно получить
                статус указанной генерации.
        """

        ...

    @abstractmethod
    async def download_result(
        self,
        handle: GenerationHandle,
    ) -> GenerationResult:
        """
        Получает файлы завершённой генерации.

        Args:
            handle: Идентификатор задачи у провайдера.

        Returns:
            GenerationResult: Список полученных файлов.

        Raises:
            GenerationTemporaryError: Результат ещё не готов
                или произошла временная ошибка скачивания.
            GenerationPermanentError: Получен некорректный
                результат или отсутствуют файлы.
            GenerationProviderFailedError: Генерация
                завершилась ошибкой на стороне провайдера.
        """

        ...

    async def close(self) -> None:
        """
        Освобождает ресурсы, используемые провайдером.

        Может переопределяться для закрытия HTTP-клиентов
        и других открытых соединений.

        Returns:
            None.
        """