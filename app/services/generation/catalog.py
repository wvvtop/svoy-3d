from app.services.generation.exceptions import (
    ProviderNotFoundError,
    GenerationModelNotFoundError,
    GenerationModeNotSupportedError,
)
from app.services.generation.schemas import (
    GenerationModelConfig,
    GenerationModeConfig,
)


class GenerationCatalog:
    """
    Каталог доступных моделей генерации.

    Предоставляет информацию о зарегистрированных
    провайдерах, моделях и поддерживаемых режимах.

    Attributes:
        _models: Вложенный словарь моделей.
            Первый ключ — имя провайдера.
            Второй ключ — имя модели.
            Значение — описание модели.
    """

    def __init__(self) -> None:
        """
        Инициализирует пустой каталог моделей.

        Returns:
            None.
        """

        self._models: dict[
            str, dict[str, GenerationModelConfig]
        ] = {}

    def register(
        self,
        model: GenerationModelConfig,
    ) -> None:
        """
        Регистрирует новую модель генерации в каталоге.

        Args:
            model: Описание регистрируемой модели.

        Returns:
            None.

        Raises:
            ValueError: Модель с таким именем уже
                зарегистрирована у указанного провайдера.
        """

        provider_models = self._models.setdefault(
            model.provider_name, {}
        )

        if model.name in provider_models:
            raise ValueError(
                f"Модель '{model.name}' уже зарегистрирована "
                f"у провайдера '{model.provider_name}'"
            )

        provider_models[model.name] = model

    def list_providers(self) -> list[str]:
        """
        Возвращает имена всех провайдеров каталога.

        Returns:
            list[str]: Список имён провайдеров,
                имеющих зарегистрированные модели.
        """

        return list(self._models)

    def list_models(
        self,
        provider_name: str,
    ) -> list[GenerationModelConfig]:
        """
        Возвращает список моделей указанного провайдера.

        Args:
            provider_name: Имя провайдера генерации.

        Returns:
            list[GenerationModelConfig]: Список доступных
                моделей провайдера.

        Raises:
            ProviderNotFoundError: Провайдер отсутствует
                в каталоге.
        """

        if provider_name not in self._models:
            raise ProviderNotFoundError(
                f"Провайдер '{provider_name}' не найден"
            )

        return list(self._models[provider_name].values())

    def get_model(
        self,
        provider_name: str,
        model_name: str,
    ) -> GenerationModelConfig:
        """
        Возвращает описание выбранной модели генерации.

        Args:
            provider_name: Имя провайдера генерации.
            model_name: Имя модели внутри провайдера.

        Returns:
            GenerationModelConfig: Описание модели,
                включая поддерживаемые режимы генерации.

        Raises:
            ProviderNotFoundError: Провайдер отсутствует
                в каталоге.
            GenerationModelNotFoundError: Модель отсутствует
                у указанного провайдера.
        """

        if provider_name not in self._models:
            raise ProviderNotFoundError(
                f"Провайдер '{provider_name}' не найден"
            )

        model = self._models[provider_name].get(model_name)

        if model is None:
            raise GenerationModelNotFoundError(
                f"Модель '{model_name}' не найдена "
                f"у провайдера '{provider_name}'"
            )

        return model

    def get_mode_config(
        self,
        provider_name: str,
        model_name: str,
        mode: str,
    ) -> GenerationModeConfig:
        """
        Получает требования указанного режима генерации
        и проверяет его поддержку выбранной моделью.
    
        Args:
            provider_name: Имя провайдера генерации.
            model_name: Имя модели внутри провайдера.
            mode: Режим генерации, указанный в задаче.
    
        Returns:
            GenerationModeConfig: Требования режима,
                включая обязательные и необязательные
                позиции фотографий.
    
        Raises:
            ProviderNotFoundError: Провайдер не найден.
            GenerationModelNotFoundError: Модель не найдена.
            GenerationModeNotSupportedError: Указанный режим
                не поддерживается моделью.
        """

        model = self.get_model(provider_name, model_name)

        for mode_config in model.modes:
            if mode_config.name == mode:
                return mode_config

        raise GenerationModeNotSupportedError(
            f"Модель '{model_name}' не поддерживает "
            f"режим '{mode}'"
        )