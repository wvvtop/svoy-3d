from fastapi import status

from app.exceptions.app_exception import AppError


class GenerationError(AppError):
    """Базовая ошибка генерации в API."""

    status_code = status.HTTP_400_BAD_REQUEST
    code = "generation_error"
    message = "Generation operation failed"


class GenerationJobNotFoundError(GenerationError):
    """404 — задача генерации не найдена."""

    status_code = status.HTTP_404_NOT_FOUND
    code = "generation_job_not_found"
    message = "Generation job not found"


class GenerationAlreadyRunningError(GenerationError):
    """409 — для заказа уже есть активная задача."""

    status_code = status.HTTP_409_CONFLICT
    code = "generation_already_running"
    message = "A generation job is already running for this order"


class MissingPhotosForGenerationError(GenerationError):
    """422 — не хватает обязательных фотографий."""

    status_code = status.HTTP_422_UNPROCESSABLE_CONTENT
    code = "missing_photos_for_generation"
    message = "Required photos are missing"


class UnsupportedGenerationModeError(GenerationError):
    """400 — неподдерживаемый режим генерации."""

    status_code = status.HTTP_400_BAD_REQUEST
    code = "unsupported_generation_mode"
    message = "Unsupported generation mode"


class GenerationRetryNotAllowedError(GenerationError):
    """Повторный запуск задачи генерации недоступен.

    Используется, когда администратор запрашивает повтор задачи,
    которая ещё выполняется, уже успешно завершена или завершилась
    ошибкой, для которой повтор запрещён.

    Attributes:
        status_code: HTTP-код конфликта с текущим состоянием задачи.
        code: Машиночитаемый код ошибки для клиента API.
        message: Сообщение для администратора.
    """

    status_code = 409
    code = "generation_retry_not_allowed"
    message = "Эту задачу генерации нельзя запустить повторно."


class GenerationSelectionError(GenerationError):
    """Выбранное сочетание провайдера, модели и режима недоступно.

    Attributes:
        status_code: HTTP-статус ошибки проверки параметров.
        code: Постоянный код ошибки для клиента API.
        message: Общее описание ошибки. Конкретная причина и выбранные
            параметры передаются сервисом в details.
    """

    status_code = 422
    code = "generation_selection_error"
    message = "Не удалось выбрать параметры генерации."


class GenerationProviderNotFoundError(GenerationError):
    """Запрошенный провайдер отсутствует в каталоге Admin API."""

    status_code = 404
    code = "generation_provider_not_found"
    message = "Провайдер генерации не найден."


class GenerationCatalogModelNotFoundError(GenerationError):
    """У выбранного провайдера отсутствует запрошенная модель."""

    status_code = 404
    code = "generation_model_not_found"
    message = "Модель у выбранного провайдера не найдена."
