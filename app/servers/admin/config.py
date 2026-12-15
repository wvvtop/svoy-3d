from pydantic_settings import SettingsConfigDict

from app.core.config import Config
from app.services.generation.config import GenerationSettings


class AdminConfig(Config, GenerationSettings):
    """
    Конфигурация административного API.

    Объединяет базовые настройки приложения,
    административного сервера и системы генерации.

    Attributes:
        APP_HOST: Адрес административного сервера.
        APP_PORT: Порт административного сервера.
    """

    APP_HOST: str = "0.0.0.0"
    APP_PORT: int = 8001

    model_config = SettingsConfigDict(
        env_file=".env.admin",
        extra="ignore",
    )


config = AdminConfig()