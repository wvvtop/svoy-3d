from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, StrictBool


class GenerationJobCreate(BaseModel):
    """Параметры создания задачи генерации 3D-модели.

    Если параметры не указаны, используются значения
    по умолчанию из конфигурации приложения.

    Attributes:
        provider_name: Идентификатор провайдера генерации.
        model_name: Идентификатор модели провайдера.
        generation_mode: Режим генерации 3D-модели.
    """

    model_config = ConfigDict(extra="forbid")

    provider_name: str | None = Field(
        default=None,
        min_length=1,
        description="Идентификатор провайдера генерации",
    )

    model_name: str | None = Field(
        default=None,
        min_length=1,
        description="Идентификатор модели провайдера",
    )

    generation_mode: str | None = Field(
        default=None,
        min_length=1,
        description="Режим генерации",
    )

    textured_mesh: StrictBool | None = Field(
        default=None,
        description=(
            "Включить текстурирование модели. Если поле пропущено или равно null, "
            "используется значение по умолчанию из каталога."
        ),
    )


class GenerationJobResponse(BaseModel):
    """Информация о задаче генерации 3D-модели.

    Используется для получения состояния задачи,
    истории генераций и результата создания задачи.

    Attributes:
        id: Идентификатор задачи.
        order_id: Идентификатор заказа.
        status: Текущее состояние задачи.
        provider_name: Идентификатор провайдера.
        model_name: Идентификатор модели провайдера.
        generation_mode: Режим генерации.
        external_request_id: Идентификатор задачи у провайдера.
        attempts: Количество начатых попыток выполнения.
        next_attempt_at: Время следующей попытки выполнения.
        error: Описание ошибки выполнения задачи.
        error_code: Код ошибки выполнения задачи.
        retryable: Возможность повторного запуска генерации.
        created_at: Время создания задачи.
        started_at: Время начала выполнения задачи.
        finished_at: Время завершения задачи.
    """

    model_config = ConfigDict(from_attributes=True)

    id: int
    order_id: int

    status: str

    provider_name: str
    model_name: str
    generation_mode: str

    external_request_id: str | None

    attempts: int
    next_attempt_at: datetime | None

    error: str | None
    error_code: str | None
    retryable: bool

    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None

    textured_mesh: bool | None = Field(
        description="Значение текстурирования, сохранённое для этой задачи.",
    )


class GenerationProviderResponse(BaseModel):
    """Информация о доступном провайдере генерации.

    Attributes:
        name: Уникальный идентификатор провайдера.
    """

    name: str


class GenerationModeResponse(BaseModel):
    """Описание режима генерации модели провайдера.

    Attributes:
        name: Идентификатор режима генерации.
        required_positions: Обязательные позиции фотографий.
        optional_positions: Дополнительные позиции фотографий.
    """

    model_config = ConfigDict(from_attributes=True)

    name: str
    required_positions: list[str]
    optional_positions: list[str]

    textured_mesh_default: bool | None = Field(
        default=None,
        description=(
            "Значение текстурирования по умолчанию. "
            "Если равно null, настройка для режима недоступна."
        ),
    )


class GenerationModelResponse(BaseModel):
    """Описание модели генерации, доступной у провайдера.

    Attributes:
        name: Уникальный идентификатор модели
            в рамках провайдера.
        title: Отображаемое название модели.
        provider_name: Идентификатор провайдера.
        modes: Список поддерживаемых режимов генерации.
    """

    model_config = ConfigDict(from_attributes=True)

    name: str
    title: str
    provider_name: str
    modes: list[GenerationModeResponse]