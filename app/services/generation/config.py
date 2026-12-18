from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings


class GenerationConfig(BaseSettings):
    """
    Общие настройки системы генерации 3D-моделей.

    Attributes:
        GENERATION_PROVIDER: Провайдер по умолчанию.
        GENERATION_MODEL: Модель по умолчанию.
        GENERATION_MODE: Режим генерации по умолчанию.
        GENERATION_MAX_CONCURRENT_JOBS: Максимальное количество
            одновременно выполняемых задач.
        GENERATION_QUEUE_POLL_INTERVAL: Интервал проверки очереди.
        GENERATION_POLL_INTERVAL: Интервал проверки статуса генерации.
        GENERATION_MAX_POLL_WAIT: Максимальное время ожидания
            результата за одну попытку.
        GENERATION_REQUEST_TIMEOUT: Таймаут запросов к провайдеру.
        GENERATION_DOWNLOAD_TIMEOUT: Таймаут скачивания результата.
        GENERATION_MAX_ATTEMPTS: Максимальное количество попыток.
        GENERATION_RETRY_DELAY: Начальная задержка перед повтором.
        GENERATION_LEASE_SECONDS: Срок владения задачей.
        GENERATION_HEARTBEAT_INTERVAL: Интервал продления владения.
        GENERATION_RECOVERY_INTERVAL: Интервал восстановления задач.
        GENERATION_SHUTDOWN_TIMEOUT: Время ожидания завершения Worker.
        GENERATION_PHOTO_URL_EXPIRES: Срок действия ссылок на фото
            в минутах.
    """

    GENERATION_PROVIDER: str = "genapi"
    GENERATION_MODEL: str = "hunyuan-3d"
    GENERATION_MODE: str = "multi_view"

    # Параллельность
    GENERATION_MAX_CONCURRENT_JOBS: int = Field(default=5, ge=1)

    # Очередь
    GENERATION_QUEUE_POLL_INTERVAL: int = Field(default=2, ge=1)

    # Генерация
    GENERATION_POLL_INTERVAL: int = Field(default=5, ge=1)
    GENERATION_MAX_POLL_WAIT: int = Field(default=1800, ge=1)

    # HTTP-запросы
    GENERATION_REQUEST_TIMEOUT: int = Field(default=60, ge=1)
    GENERATION_DOWNLOAD_TIMEOUT: int = Field(default=300, ge=1)

    # Повторные попытки
    GENERATION_MAX_ATTEMPTS: int = Field(default=3, ge=1)
    GENERATION_RETRY_DELAY: int = Field(default=30, ge=1)

    # Владение задачей
    GENERATION_LEASE_SECONDS: int = Field(default=120, ge=1)
    GENERATION_HEARTBEAT_INTERVAL: int = Field(default=30, ge=1)
    GENERATION_RECOVERY_INTERVAL: int = Field(default=30, ge=1)

    # Остановка Worker
    GENERATION_SHUTDOWN_TIMEOUT: int = Field(default=30, ge=1)

    # Фотографии
    GENERATION_PHOTO_URL_EXPIRES: int = Field(default=60, ge=1)

    @model_validator(mode="after")
    def validate_generation_settings(self) -> "GenerationConfig":
        """
        Проверяет согласованность настроек генерации.

        Returns:
            GenerationConfig: Проверенная конфигурация.

        Raises:
            ValueError: Интервал продления владения задачей
                превышает или равен сроку владения.
        """

        if (
            self.GENERATION_HEARTBEAT_INTERVAL
            >= self.GENERATION_LEASE_SECONDS
        ):
            raise ValueError(
                "GENERATION_HEARTBEAT_INTERVAL должен быть "
                "меньше GENERATION_LEASE_SECONDS"
            )

        return self


class GenAPIConfig(BaseSettings):
    """
    Настройки подключения к провайдеру GenAPI.

    Attributes:
        GENAPI_ENABLED: Признак доступности провайдера.
        GENAPI_API_KEY: Ключ авторизации в GenAPI.
        GENAPI_BASE_URL: Базовый адрес API.
        GENAPI_IMAGE_SOURCE: Способ передачи фотографий.
        GENAPI_MAX_CONCURRENT_JOBS: Максимальное количество
            одновременно выполняемых задач GenAPI.
    """

    GENAPI_ENABLED: bool = True

    GENAPI_API_KEY: str = ""
    GENAPI_BASE_URL: str = "https://api.gen-api.ru"

    GENAPI_IMAGE_SOURCE: Literal["minio", "direct"] = "minio"

    GENAPI_MAX_CONCURRENT_JOBS: int = Field(default=5, ge=1)


class GenerationSettings(GenerationConfig, GenAPIConfig):
    """
    Объединённая конфигурация системы генерации.

    Содержит общие настройки Worker и настройки
    всех подключённых провайдеров генерации.
    """

    pass