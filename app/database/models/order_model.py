from datetime import datetime

from sqlalchemy import (
    BigInteger,
    DateTime,
    ForeignKey,
    String,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base


class OrderModel(Base):
    """
    Файл 3D-модели, полученный в результате генерации.

    Один заказ может содержать несколько моделей.
    Одна задача генерации может вернуть несколько файлов.

    Attributes:
        id: Уникальный идентификатор модели.
        order_id: Идентификатор связанного заказа.
        generation_job_id: Идентификатор задачи генерации.
        storage_key: Ключ объекта в MinIO.
        filename: Имя файла с расширением.
        format: Формат модели (glb, obj, stl, zip и т. д.).
        content_type: MIME-тип файла.
        size: Размер файла в байтах.
        created_at: Время сохранения модели.
        order: Связанный заказ.
        generation_job: Связанная задача генерации.
    """

    __tablename__ = "order_models"

    id: Mapped[int] = mapped_column(
        primary_key=True,
        autoincrement=True,
    )

    order_id: Mapped[int] = mapped_column(
        ForeignKey("orders.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    generation_job_id: Mapped[int] = mapped_column(
        ForeignKey(
            "generation_jobs.id",
            ondelete="CASCADE",
        ),
        nullable=False,
        index=True,
    )

    # Данные файла

    storage_key: Mapped[str] = mapped_column(
        String(500),
        nullable=False,
        unique=True,
    )

    filename: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )

    format: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
    )

    content_type: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )

    size: Mapped[int | None] = mapped_column(
        BigInteger,
        nullable=True,
    )

    # Метаданные

    created_at: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
        default=datetime.now,
    )

    # Связи

    order: Mapped["Order"] = relationship(
        "Order",
        back_populates="models",
    )

    generation_job: Mapped["GenerationJob"] = relationship(
        "GenerationJob",
        back_populates="models",
    )