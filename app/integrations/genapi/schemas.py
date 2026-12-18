from dataclasses import dataclass, field
from typing import Any


@dataclass
class GenAPICreateResponse:
    """
    Ответ GenAPI на создание задачи генерации.

    Attributes:
        request_id: Идентификатор задачи в GenAPI.
        status: Начальный статус генерации.
        raw: Исходное содержимое ответа сервиса.
    """

    request_id: str
    status: str
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass
class GenAPIStatusResponse:
    """
    Ответ GenAPI на запрос статуса генерации.

    Attributes:
        request_id: Идентификатор задачи в GenAPI.
        status: Текущий статус генерации.
        result: Результаты генерации, представленные
            ссылками или объектами с информацией о файлах.
        full_response: Расширенная информация о результате.
        output: Дополнительные сведения о результате.
        raw: Исходное содержимое ответа сервиса.
    """

    request_id: str
    status: str

    result: list[str | dict[str, Any]] | None = None
    full_response: list[dict[str, Any]] | None = None
    output: dict[str, Any] | None = None
    raw: dict[str, Any] = field(default_factory=dict)