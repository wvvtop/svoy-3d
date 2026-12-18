from datetime import datetime
from enum import Enum
from uuid import UUID

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base


class GenerationJobStatus(str, Enum):
    """
    Статусы задачи генерации.

    Attributes:
        PENDING: Задача ожидает выполнения.
        PROCESSING: Задача выполняется Worker.
        SUCCESS: Генерация успешно завершена.
        FAILED: Генерация завершилась ошибкой.
    """

    PENDING = "PENDING"
    PROCESSING = "PROCESSING"
    SUCCESS = "SUCCESS"
    FAILED = "FAILED"


class GenerationMode(str, Enum):
    """
    Основные режимы генерации 3D-моделей.

    Attributes:
        MULTI_VIEW: Генерация по нескольким фотографиям.
        SINGLE_VIEW: Генерация по одной фотографии.
    """

    MULTI_VIEW = "multi_view"
    SINGLE_VIEW = "single_view"


class GenerationJob(Base):
    """
    Задача генерации 3D-модели.

    Используется в качестве записи очереди PostgreSQL.
    Содержит параметры генерации, состояние выполнения,
    информацию об ошибках и данные для восстановления.

    Attributes:
        id: Уникальный идентификатор задачи.
        order_id: Идентификатор заказа.
        status: Текущий статус выполнения.
        provider_name: Имя выбранного провайдера.
        model_name: Имя выбранной нейросети.
        external_request_id: Идентификатор внешней генерации.
        generation_mode: Режим генерации.
        attempts: Количество начатых попыток выполнения.
        error: Описание последней ошибки.
        error_code: Код последней ошибки.
        retryable: Допустимость ручного повторного запуска.
        next_attempt_at: Время следующей попытки.
        claim_token: Уникальный идентификатор захвата задачи.
        lease_expires_at: Время окончания владения задачей.
        submission_started_at: Время начала отправки запроса
            создания генерации во внешний сервис.
        created_by: Идентификатор администратора.
        created_at: Время создания задачи.
        started_at: Время начала выполнения.
        finished_at: Время завершения.
        order: Связанный заказ.
        models: Полученные результаты генерации.
    """

    __tablename__ = "generation_jobs"

    __table_args__ = (
        Index(
            "uq_active_generation_per_order",
            "order_id",
            unique=True,
            postgresql_where=text(
                "status IN ('PENDING', 'PROCESSING')"
            ),
        ),
        Index(
            "ix_generation_jobs_pending",
            "provider_name",
            "next_attempt_at",
            "created_at",
            "id",
            postgresql_where=text("status = 'PENDING'"),
        ),
        Index(
            "ix_generation_jobs_lease",
            "lease_expires_at",
            postgresql_where=text("status = 'PROCESSING'"),
        ),
    )

    id: Mapped[int] = mapped_column(
        primary_key=True,
        autoincrement=True,
    )

    order_id: Mapped[int] = mapped_column(
        ForeignKey("orders.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    # Состояние задачи

    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default=GenerationJobStatus.PENDING.value,
        index=True,
    )

    # Параметры генерации

    provider_name: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
    )

    model_name: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )

    generation_mode: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
    )

    textured_mesh: Mapped[bool | None] = mapped_column(Boolean, nullable=True)

    external_request_id: Mapped[str | None] = mapped_column(
        String(150),
        nullable=True,
        index=True,
    )

    # Повторные попытки

    attempts: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
    )

    next_attempt_at: Mapped[datetime | None] = mapped_column(
        DateTime,
        nullable=True,
    )

    # Информация об ошибках

    error: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    error_code: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
    )

    retryable: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("false"),
    )

    # Владение задачей

    claim_token: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        nullable=True,
    )

    lease_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime,
        nullable=True,
    )

    submission_started_at: Mapped[datetime | None] = (
        mapped_column(
            DateTime,
            nullable=True,
        )
    )

    # Метаданные

    created_by: Mapped[int] = mapped_column(
        ForeignKey("users.id"),
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
        default=datetime.now,
    )

    started_at: Mapped[datetime | None] = mapped_column(
        DateTime,
        nullable=True,
    )

    finished_at: Mapped[datetime | None] = mapped_column(
        DateTime,
        nullable=True,
    )

    # Связи

    order: Mapped["Order"] = relationship(
        "Order",
        back_populates="generation_jobs",
    )

    models: Mapped[list["OrderModel"]] = relationship(
        "OrderModel",
        back_populates="generation_job",
    )