from pydantic_settings import SettingsConfigDict

from app.core.config import (
    AppConfig,
    DatabaseConfig,
    StorageConfig,
)
from app.services.generation.config import GenerationSettings


class WorkerConfig(
    AppConfig,
    DatabaseConfig,
    StorageConfig,
    GenerationSettings,
):
    """
    Конфигурация приложения Worker.

    Объединяет настройки приложения, PostgreSQL,
    объектного хранилища и системы генерации.
    """

    model_config = SettingsConfigDict(
        env_file=".env.admin",
        extra="ignore",
    )


config = WorkerConfig()