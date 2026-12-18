from datetime import datetime

from pydantic import BaseModel, ConfigDict


class OrderModelResponse(BaseModel):
    """Информация о сгенерированном файле 3D-модели.

    Одна запись соответствует одному файлу,
    полученному в результате генерации.

    Одна задача генерации может содержать несколько
    таких записей.

    Attributes:
        id: Идентификатор сгенерированной модели.
        order_id: Идентификатор заказа.
        generation_job_id: Идентификатор задачи генерации.
        storage_key: Ключ объекта в файловом хранилище.
        filename: Название файла модели.
        format: Формат файла модели.
        content_type: MIME-тип файла.
        size: Размер файла в байтах.
        created_at: Время сохранения модели.
    """

    model_config = ConfigDict(from_attributes=True)

    id: int
    order_id: int
    generation_job_id: int

    storage_key: str

    filename: str
    format: str
    content_type: str
    size: int

    created_at: datetime