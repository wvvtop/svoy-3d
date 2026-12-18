class GenerationError(Exception):
    """
    Базовое исключение системы генерации.

    Attributes:
        code: Код ошибки для идентификации её причины.
    """

    code = "GENERATION_ERROR"


class GenerationTemporaryError(GenerationError):
    """
    Временная ошибка выполнения операции.

    Возникает при временной недоступности сервиса,
    сетевых сбоях и других ошибках, допускающих повтор
    при условии безопасности выполняемой операции.

    Attributes:
        code: Код временной ошибки.
    """

    code = "TEMPORARY_ERROR"


class GenerationPermanentError(GenerationError):
    """
    Постоянная ошибка выполнения операции.

    Возникает при некорректных данных, неверной
    конфигурации или других условиях, требующих
    вмешательства администратора.

    Attributes:
        code: Код постоянной ошибки.
    """

    code = "PERMANENT_ERROR"


class GenerationProviderFailedError(GenerationError):
    """
    Ошибка выполнения генерации на стороне провайдера.

    Возникает, когда внешний сервис сообщает
    о неудачном завершении задачи генерации.

    Attributes:
        code: Код ошибки провайдера.
    """

    code = "PROVIDER_FAILED"


class GenerationSubmissionUnknownError(GenerationError):
    """
    Ошибка с неопределённым результатом отправки генерации.

    Возникает, когда запрос создания генерации был
    отправлен, но результат его выполнения неизвестен.

    Attributes:
        code: Код неопределённого результата отправки.
    """

    code = "SUBMISSION_UNKNOWN"


class ProviderNotFoundError(GenerationPermanentError):
    """
    Запрошенный провайдер генерации не найден.

    Attributes:
        code: Код отсутствующего провайдера.
    """

    code = "PROVIDER_NOT_FOUND"


class GenerationModelNotFoundError(GenerationPermanentError):
    """
    Запрошенная модель генерации не найдена у провайдера.

    Attributes:
        code: Код отсутствующей модели.
    """

    code = "MODEL_NOT_FOUND"


class GenerationModeNotSupportedError(GenerationPermanentError):
    """
    Выбранная модель не поддерживает указанный режим генерации.

    Attributes:
        code: Код неподдерживаемого режима.
    """

    code = "MODE_NOT_SUPPORTED"