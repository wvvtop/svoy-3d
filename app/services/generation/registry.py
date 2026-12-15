import logging

from app.services.generation.exceptions import (
    ProviderNotFoundError,
)
from app.services.generation.provider import (
    GenerationProvider,
)


logger = logging.getLogger(__name__)


class ProviderRegistry:
    """
    Реестр зарегистрированных провайдеров генерации.

    Позволяет получать экземпляры провайдеров по имени
    и централизованно освобождать их ресурсы.

    Attributes:
        _providers: Словарь зарегистрированных провайдеров,
            где ключ — имя провайдера, а значение —
            экземпляр GenerationProvider.
    """

    def __init__(self) -> None:
        """
        Инициализирует пустой реестр провайдеров.

        Returns:
            None.
        """

        self._providers: dict[str, GenerationProvider] = {}

    def register(
        self,
        provider: GenerationProvider,
    ) -> None:
        """
        Регистрирует экземпляр провайдера генерации.

        Args:
            provider: Экземпляр класса, реализующего
                интерфейс GenerationProvider.

        Returns:
            None.

        Raises:
            ValueError: Провайдер с таким именем
                уже зарегистрирован.
        """

        if provider.name in self._providers:
            raise ValueError(
                f"Провайдер '{provider.name}' уже зарегистрирован"
            )

        self._providers[provider.name] = provider

    def get(
        self,
        name: str,
    ) -> GenerationProvider:
        """
        Возвращает зарегистрированного провайдера по имени.

        Args:
            name: Имя провайдера генерации.

        Returns:
            GenerationProvider: Экземпляр провайдера.

        Raises:
            ProviderNotFoundError: Провайдер отсутствует
                в реестре.
        """

        if name not in self._providers:
            raise ProviderNotFoundError(
                f"Провайдер '{name}' не зарегистрирован"
            )

        return self._providers[name]

    def has(self, name: str) -> bool:
        """
        Проверяет наличие провайдера в реестре.

        Args:
            name: Имя провайдера генерации.

        Returns:
            bool: True, если провайдер зарегистрирован,
                иначе False.
        """

        return name in self._providers

    def list_names(self) -> list[str]:
        """
        Возвращает имена зарегистрированных провайдеров.

        Returns:
            list[str]: Список имён провайдеров генерации.
        """

        return list(self._providers)

    async def close(self) -> None:
        """
        Освобождает ресурсы зарегистрированных провайдеров.

        Последовательно вызывает метод close() каждого
        провайдера. Ошибки закрытия записываются в журнал.

        Returns:
            None.
        """

        for provider in self._providers.values():
            try:
                await provider.close()

            except Exception:
                logger.exception(
                    "Ошибка закрытия провайдера '%s'",
                    provider.name,
                )