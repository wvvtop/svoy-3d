from app.integrations.genapi.client import GenAPIClient
from app.integrations.genapi.models import GENAPI_MODELS
from app.integrations.genapi.provider import GenAPIProvider

from app.services.generation.catalog import GenerationCatalog
from app.services.generation.config import GenerationSettings
from app.services.generation.registry import ProviderRegistry


class GenerationFactory:
    """
    Фабрика компонентов системы генерации.

    Создаёт каталог доступных моделей, экземпляры
    провайдеров и формирует ограничения параллельности.

    Attributes:
        _config: Конфигурация системы генерации.
    """

    def __init__(
        self,
        config: GenerationSettings,
    ) -> None:
        """
        Инициализирует фабрику генерации.

        Args:
            config: Общая конфигурация генерации
                и подключённых провайдеров.

        Returns:
            None.
        """

        self._config = config

    def build_catalog(self) -> GenerationCatalog:
        """
        Создаёт и заполняет каталог моделей.

        Регистрирует модели включённых провайдеров
        согласно переданной конфигурации.

        Returns:
            GenerationCatalog: Заполненный каталог моделей.

        Raises:
            ValueError: Обнаружена повторная регистрация
                модели.
        """

        catalog = GenerationCatalog()

        if self._config.GENAPI_ENABLED:
            for model in GENAPI_MODELS:
                catalog.register(model)

        return catalog

    async def build_registry(
        self,
        catalog: GenerationCatalog,
    ) -> ProviderRegistry:
        """
        Создаёт реестр экземпляров провайдеров.

        Инициализирует HTTP-клиенты и регистрирует
        включённых провайдеров генерации.

        Args:
            catalog: Каталог доступных моделей генерации.

        Returns:
            ProviderRegistry: Заполненный реестр провайдеров.

        Raises:
            ValueError: Некорректная конфигурация провайдера.
        """

        registry = ProviderRegistry()

        try:
            if self._config.GENAPI_ENABLED:
                provider = self._build_genapi_provider(catalog)
                registry.register(provider)

        except BaseException:
            await registry.close()
            raise

        return registry

    def build_provider_limits(self) -> dict[str, int]:
        """
        Формирует ограничения параллельности провайдеров.

        Returns:
            dict[str, int]: Словарь, где ключом является
                имя провайдера, а значением — максимальное
                количество одновременно выполняемых задач.
        """

        limits: dict[str, int] = {}

        if self._config.GENAPI_ENABLED:
            limits["genapi"] = (
                self._config.GENAPI_MAX_CONCURRENT_JOBS
            )

        return limits

    def _build_genapi_provider(
        self,
        catalog: GenerationCatalog,
    ) -> GenAPIProvider:
        """
        Создаёт экземпляр провайдера GenAPI.

        Инициализирует HTTP-клиент с настройками
        авторизации и таймаутами запросов.

        Args:
            catalog: Каталог доступных моделей генерации.

        Returns:
            GenAPIProvider: Готовый экземпляр провайдера.

        Raises:
            ValueError: API-ключ GenAPI отсутствует.
        """

        if not self._config.GENAPI_API_KEY.strip():
            raise ValueError("Не задан GENAPI_API_KEY")

        client = GenAPIClient(
            api_key=self._config.GENAPI_API_KEY,
            base_url=self._config.GENAPI_BASE_URL,
            request_timeout=(
                self._config.GENERATION_REQUEST_TIMEOUT
            ),
            download_timeout=(
                self._config.GENERATION_DOWNLOAD_TIMEOUT
            ),
        )

        return GenAPIProvider(
            client=client,
            catalog=catalog,
            image_source=self._config.GENAPI_IMAGE_SOURCE,
        )