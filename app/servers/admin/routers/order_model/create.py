from typing import Annotated
from fastapi import APIRouter, Depends,status
from sqlalchemy.ext.asyncio import AsyncSession
from app.servers.admin.services.order_model.catalog import catalog
from app.database.dependencies import get_session
from app.schemas.generation_job import GenerationJobCreate, GenerationJobResponse
from app.servers.admin.config import config
from app.servers.admin.dependencies import CurrentAdmin
from app.servers.admin.services.order_model.create import (
    create_generation_task,
)


router = APIRouter()


@router.post(
    "/{order_id}/generate",
    response_model=GenerationJobResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Создать задачу генерации для заказа",
    responses={
        404: {"description": "Заказ не найден"},
        409: {"description": "Для заказа уже есть активная задача"},
        422: {"description": "Ошибка параметров или не хватает фотографий"},
    },
)
async def create_order_generation(
    order_id: int,
    payload: GenerationJobCreate,
    current_admin: CurrentAdmin,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> GenerationJobResponse:
    """Создаёт задачу генерации по фотографиям заказа.

    Args:
        order_id: Идентификатор заказа из пути запроса.
        payload: Параметры из JSON-тела запроса. Пустой объект {}
            означает использование настроек по умолчанию.
        current_admin: Авторизованный администратор, создающий задачу.
        session: Сессия PostgreSQL для текущего HTTP-запроса.

    Returns:
        Данные сохранённой задачи, включая её идентификатор, статус,
        выбранного провайдера, модель и режим генерации.

    Raises:
        OrderNotFoundError: Заказ отсутствует.
        GenerationSelectionError: Выбранные параметры несовместимы.
        MissingPhotosForGenerationError: Не хватает обязательных ракурсов.
        GenerationAlreadyRunningError: У заказа уже есть активная задача.
    """
    job = await create_generation_task(
        session,
        user=current_admin,
        order_id=order_id,
        payload=payload,
        catalog=catalog,
        settings=config,
    )
    return GenerationJobResponse.model_validate(job)
