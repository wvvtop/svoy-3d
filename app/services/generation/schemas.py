from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from app.schemas.enums.order import PhotoPosition


class ProviderStatus(str, Enum):
    """
    Общие статусы генерации у провайдеров.

    Attributes:
        QUEUED: Генерация ожидает выполнения.
        PROCESSING: Генерация выполняется.
        SUCCEEDED: Генерация успешно завершена.
        FAILED: Генерация завершилась ошибкой.
    """

    QUEUED = "QUEUED"
    PROCESSING = "PROCESSING"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"


@dataclass(frozen=True)
class GenerationModeConfig:
    """
    Описание поддерживаемого режима генерации.

    Определяет требования к фотографиям для конкретного
    режима работы нейросети.

    Attributes:
        name: Название режима генерации.
        required_positions: Обязательные позиции фотографий.
        optional_positions: Необязательные позиции фотографий.
        textured_mesh_default: Значение текстурирования по умолчанию.
            None означает, что режим не поддерживает выбор текстурирования.
            False и True означают, что настройка доступна.
    """

    name: str
    required_positions: tuple[PhotoPosition, ...]
    optional_positions: tuple[PhotoPosition, ...] = ()
    textured_mesh_default: bool | None = None


@dataclass(frozen=True)
class GenerationModelConfig:
    """
    Описание доступной модели генерации.

    Содержит информацию о модели, её принадлежности
    к провайдеру и поддерживаемых режимах генерации.

    Attributes:
        name: Уникальное имя модели внутри провайдера.
        title: Отображаемое название модели.
        provider_name: Имя провайдера генерации.
        modes: Поддерживаемые режимы генерации.
    """

    name: str
    title: str
    provider_name: str
    modes: tuple[GenerationModeConfig, ...]


@dataclass
class ImagePayload:
    """
    Представление фотографии для передачи провайдеру.

    В зависимости от способа взаимодействия с провайдером
    содержит временную ссылку на фотографию или её байты.

    Attributes:
        position: Позиция фотографии.
        object_key: Ключ исходного объекта в MinIO.
        content_type: MIME-тип фотографии.
        filename: Исходное имя файла.
        presigned_url: Временная ссылка на фотографию.
        data: Бинарное содержимое фотографии.
    """

    position: PhotoPosition
    object_key: str
    content_type: str
    filename: str

    presigned_url: str | None = None
    data: bytes | None = None


@dataclass
class GenerationRequest:
    """
    Данные для запуска генерации у провайдера.

    Attributes:
        model_name: Имя выбранной модели генерации.
        mode: Режим генерации.
        images: Словарь фотографий, где ключом является
            позиция фотографии, а значением — ImagePayload.
        textured_mesh: Необходимость текстурирования модели.
            None означает, что параметр не используется.
    """

    model_name: str
    mode: str
    images: dict[PhotoPosition, ImagePayload]
    textured_mesh: bool | None = None


@dataclass
class GenerationHandle:
    """
    Идентификатор задачи во внешнем сервисе генерации.

    Используется для дальнейшего получения статуса
    и скачивания результатов генерации.

    Attributes:
        provider_name: Имя провайдера генерации.
        external_id: Идентификатор задачи у провайдера.
    """

    provider_name: str
    external_id: str


@dataclass
class GenerationStatusResult:
    """
    Результат проверки состояния внешней генерации.

    Attributes:
        status: Текущий статус генерации.
        progress: Прогресс выполнения в процентах (0–100).
        error: Причина ошибки генерации, если она произошла.
        raw: Исходный ответ провайдера для диагностики.
    """

    status: ProviderStatus
    progress: int | None = None
    error: str | None = None
    raw: dict[str, Any] | None = None


@dataclass
class GenerationResultFile:
    """
    Отдельный файл, полученный в результате генерации.

    Может представлять самостоятельную 3D-модель
    или архив связанных файлов.

    Attributes:
        filename: Имя файла с расширением.
        format: Формат файла (glb, obj, stl, zip и т. д.).
        content_type: MIME-тип файла.
        data: Бинарное содержимое файла.
    """

    filename: str
    format: str
    content_type: str
    data: bytes

    @property
    def size(self) -> int:
        """
        Возвращает размер файла.

        Returns:
            int: Размер файла в байтах.
        """

        return len(self.data)


@dataclass
class GenerationResult:
    """
    Результат выполнения задачи генерации.

    Attributes:
        files: Список полученных файлов генерации.
    """

    files: list[GenerationResultFile] = field(
        default_factory=list
    )