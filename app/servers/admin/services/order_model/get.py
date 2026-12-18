from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models.generation_job import GenerationJob
from app.database.models.order_model import OrderModel
from app.exceptions.generation import (
    GenerationCatalogModelNotFoundError,
    GenerationJobNotFoundError,
    GenerationProviderNotFoundError,
)
from app.exceptions.order import OrderNotFoundError
from app.servers.admin.repositories.generation_jobs import (
    get_generation_job_by_id,
    list_generation_jobs_for_order,
    list_order_models,
)
from app.servers.admin.repositories.order.get import get_order_by_order_id
from app.services.generation.catalog import GenerationCatalog
from app.services.generation.exceptions import (
    GenerationModelNotFoundError as CatalogModelNotFoundError,
    ProviderNotFoundError as CatalogProviderNotFoundError,
)
from app.services.generation.schemas import GenerationModelConfig



def get_generation_providers(
    catalog: GenerationCatalog
) -> list[str]:
    """Получает идентификаторы провайдеров из каталога Admin API.

    Args:
        catalog: Каталог моделей и провайдеров, доступных в Admin API.

    Returns:
        Список провайдеров, из которого администратор может выбрать
        provider_name при создании задачи. Для пустого каталога
        возвращается пустой список.
    """
    return list(catalog.list_providers())


def get_provider_models(
    provider_name: str,
    catalog: GenerationCatalog
) -> list[GenerationModelConfig]:
    """Получает список моделей выбранного провайдера.

    Args:
        provider_name: Идентификатор провайдера из каталога.
        catalog: Каталог моделей и провайдеров, доступных в Admin API.

    Returns:
        Описания моделей провайдера с поддерживаемыми режимами
        и требованиями к фотографиям.

    Raises:
        GenerationProviderNotFoundError: Провайдер отсутствует в каталоге.
    """
    if provider_name not in catalog.list_providers():
        raise GenerationProviderNotFoundError(
            details={"provider_name": provider_name},
        )

    return list(catalog.list_models(provider_name))


def get_provider_model(
    provider_name: str,
    model_name: str,
    catalog: GenerationCatalog
) -> GenerationModelConfig:
    """Получает описание одной модели у выбранного провайдера.

    Args:
        provider_name: Идентификатор провайдера из каталога.
        model_name: Идентификатор модели внутри провайдера.
        catalog: Каталог моделей и провайдеров, доступных в Admin API.

    Returns:
        Конфигурация модели с названием, режимами, обязательными
        и дополнительными ракурсами фотографий.

    Raises:
        GenerationProviderNotFoundError: Провайдер отсутствует.
        GenerationCatalogModelNotFoundError: У провайдера нет такой модели.
    """
    try:
        return catalog.get_model(provider_name, model_name)
    except CatalogProviderNotFoundError as exc:
        raise GenerationProviderNotFoundError(
            details={"provider_name": provider_name},
        ) from exc
    except CatalogModelNotFoundError as exc:
        raise GenerationCatalogModelNotFoundError(
            details={
                "provider_name": provider_name,
                "model_name": model_name,
            },
        ) from exc


async def get_generation_job(
    session: AsyncSession,
    job_id: int,
) -> GenerationJob:
    """Получает задачу генерации по её внутреннему идентификатору.

    Args:
        session: Сессия PostgreSQL для текущего запроса.
        job_id: Идентификатор записи в таблице задач генерации.

    Returns:
        Сохранённая задача с текущим статусом и сведениями об ошибке,
        если она возникла при выполнении.

    Raises:
        GenerationJobNotFoundError: Задача с таким id отсутствует.
    """
    job = await get_generation_job_by_id(session, job_id)

    if job is None:
        raise GenerationJobNotFoundError(details={"job_id": job_id})

    return job

async def _ensure_order_exists(session: AsyncSession, order_id: int) -> None:
    """Проверяет существование заказа перед чтением связанных данных.

    Args:
        session: Сессия базы данных текущего запроса.
        order_id: Идентификатор заказа, переданный администратором.

    Returns:
        None, если заказ существует.

    Raises:
        OrderNotFoundError: Заказ с указанным идентификатором отсутствует.
    """
    order = await get_order_by_order_id(session, order_id=order_id)

    if order is None:
        raise OrderNotFoundError(details={"order_id": order_id})


async def get_order_generation_history(
    session: AsyncSession,
    order_id: int,
) -> list[GenerationJob]:
    """Возвращает историю задач генерации для одного заказа.

    Args:
        session: Сессия базы данных текущего запроса.
        order_id: Идентификатор заказа, историю которого нужно получить.

    Returns:
        Задачи во всех статусах, начиная с самой новой. Если заказ
        существует, но генерации ещё не запускались, возвращается
        пустой список.

    Raises:
        OrderNotFoundError: Заказ с указанным идентификатором отсутствует.
    """
    await _ensure_order_exists(session, order_id)
    return await list_generation_jobs_for_order(session, order_id=order_id)


async def get_order_generation_files(
    session: AsyncSession,
    order_id: int,
) -> list[OrderModel]:
    """Возвращает сохранённые файлы всех генераций заказа.

    Args:
        session: Сессия базы данных текущего запроса.
        order_id: Идентификатор заказа, для которого нужны результаты.

    Returns:
        Записи о файлах, начиная с последних сохранённых. Каждая запись
        содержит идентификатор задачи, создавшей файл. Если результатов
        ещё нет, возвращается пустой список.

    Raises:
        OrderNotFoundError: Заказ с указанным идентификатором отсутствует.
    """
    await _ensure_order_exists(session, order_id)
    return await list_order_models(session, order_id=order_id)
