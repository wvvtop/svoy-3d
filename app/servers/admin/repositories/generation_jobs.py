from sqlalchemy.ext.asyncio import AsyncSession
from app.database.models.generation_job import (
    GenerationJob,
    GenerationJobStatus,
    GenerationMode,
)
from sqlalchemy import select, text, func
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from app.database.models.generation_job import GenerationJob, GenerationMode
from app.database.models.order_model import OrderModel
from app.exceptions.generation import GenerationAlreadyRunningError


async def create_generation_job(
    session: AsyncSession,
    *,
    order_id: int,
    provider_name: str,
    model_name: str,
    generation_mode: GenerationMode,
    textured_mesh: bool | None,
    created_by: int,
) -> GenerationJob:
    """Создаёт задачу генерации и ставит её в очередь.

    PostgreSQL проверяет наличие активной задачи в момент вставки.
    Если для заказа одновременно поступят два запроса, частичный
    уникальный индекс позволит сохранить только одну активную задачу.

    Args:
        session: Сессия базы данных для текущего HTTP-запроса.
        order_id: Идентификатор заказа, для которого нужна генерация.
        provider_name: Идентификатор провайдера из каталога.
        model_name: Идентификатор выбранной модели провайдера.
        generation_mode: Режим, проверенный сервисом по каталогу.
        created_by: Идентификатор администратора, создавшего задачу.
        textured_mesh: выбранное значение текстурирования или None, если настройка недоступна.

    Returns:
        Созданная и сохранённая задача со статусом PENDING.

    Raises:
        GenerationAlreadyRunningError: У заказа уже есть задача
            со статусом PENDING или PROCESSING.
        SQLAlchemyError: База данных отклонила запрос по другой
            причине или не удалось зафиксировать транзакцию.
    """
    statement = (
        insert(GenerationJob)
        .values(
            order_id=order_id,
            provider_name=provider_name,
            model_name=model_name,
            generation_mode=generation_mode,
            created_by=created_by,
            status="PENDING",
            textured_mesh=textured_mesh,
        )
        .on_conflict_do_nothing(
            index_elements=[GenerationJob.order_id],
            index_where=text("status IN ('PENDING', 'PROCESSING')"),
        )
        .returning(GenerationJob)
    )

    result = await session.execute(statement)
    job = result.scalar_one_or_none()

    if job is None:
        raise GenerationAlreadyRunningError(details={"order_id": order_id})

    await session.commit()
    return job


async def get_generation_job_by_id(
    session: AsyncSession,
    job_id: int,
) -> GenerationJob | None:
    """
    Возвращает задачу по ID.

    Args:
        session: Сессия БД.
        job_id: ID задачи.

    Returns:
        GenerationJob | None: Задача или None.
    """

    result = await session.execute(
        select(GenerationJob).where(GenerationJob.id == job_id)
    )

    return result.scalar_one_or_none()


async def list_generation_jobs_for_order(
    session: AsyncSession,
    *,
    order_id: int,
) -> list[GenerationJob]:
    """Возвращает историю генераций заказа от новых задач к старым.

    Args:
        session: Сессия базы данных текущего запроса.
        order_id: Идентификатор заказа.

    Returns:
        Список задач во всех статусах. Если записей нет, возвращает
        пустой список. Существование заказа проверяет сервис.
    """
    statement = (
        select(GenerationJob)
        .where(GenerationJob.order_id == order_id)
        .order_by(GenerationJob.created_at.desc(), GenerationJob.id.desc())
    )

    result = await session.scalars(statement)
    return list(result.all())


async def list_order_models(
    session: AsyncSession,
    *,
    order_id: int,
) -> list[OrderModel]:
    """Возвращает все сохранённые файлы генераций заказа.

    Args:
        session: Сессия базы данных текущего запроса.
        order_id: Идентификатор заказа.

    Returns:
        Список записей о файлах, начиная с последних сохранённых.
        Каждый файл представлен отдельной записью. Если у заказа
        пока нет результатов, возвращает пустой список.
    """
    statement = (
        select(OrderModel)
        .where(OrderModel.order_id == order_id)
        .order_by(OrderModel.created_at.desc(), OrderModel.id.desc())
    )

    result = await session.scalars(statement)
    return list(result.all())


async def has_active_job_for_order(
    session: AsyncSession,
    order_id: int,
) -> bool:
    """
    Проверяет, есть ли PENDING/PROCESSING задача для заказа.

    Args:
        session: Сессия БД.
        order_id: ID заказа.

    Returns:
        bool: True, если активная задача существует.
    """

    result = await session.execute(
        select(func.count())
        .select_from(GenerationJob)
        .where(
            GenerationJob.order_id == order_id,
            GenerationJob.status.in_(
                [
                    GenerationJobStatus.PENDING.value,
                    GenerationJobStatus.PROCESSING.value,
                ]
            ),
        )
    )

    return result.scalar_one() > 0