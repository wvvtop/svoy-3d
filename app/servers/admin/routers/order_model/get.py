from typing import Annotated
from sqlalchemy.ext.asyncio import AsyncSession
from fastapi import APIRouter, Depends
from app.database.dependencies import get_session
from app.schemas.generation_job import (
    GenerationJobResponse, 
    GenerationModelResponse, 
    GenerationProviderResponse
)
from app.schemas.order_model import OrderModelResponse
from app.servers.admin.dependencies import CurrentAdmin
from app.servers.admin.services.order_model import get as read_service
from app.servers.admin.services.order_model.catalog import catalog


router = APIRouter()


@router.get(
    "/generation/providers",
    response_model=list[GenerationProviderResponse],
    summary="Получить список провайдеров генерации",
)
async def list_generation_providers(
    current_admin: CurrentAdmin,
) -> list[GenerationProviderResponse]:
    """Возвращает провайдеров, доступных администратору для выбора.

    Args:
        current_admin: Администратор, авторизованный для просмотра каталога.

    Returns:
        Список объектов с полем name. Значение name можно передать
        в provider_name при создании задачи.
    """
    names = read_service.get_generation_providers(catalog=catalog)
    return [GenerationProviderResponse(name=name) for name in names]


@router.get(
    "/generation/providers/{provider_name}/models",
    response_model=list[GenerationModelResponse],
    summary="Получить модели провайдера",
    responses={404: {"description": "Провайдер не найден"}},
)
async def list_generation_models(
    provider_name: str,
    current_admin: CurrentAdmin,
) -> list[GenerationModelResponse]:
    """Возвращает модели выбранного провайдера.

    Args:
        provider_name: Идентификатор провайдера из пути запроса.
        current_admin: Администратор, авторизованный для просмотра каталога.

    Returns:
        Список моделей с их режимами и требованиями к фотографиям.

    Raises:
        GenerationProviderNotFoundError: Провайдер отсутствует в каталоге.
    """
    models = read_service.get_provider_models(provider_name=provider_name, catalog=catalog)
    return [GenerationModelResponse.model_validate(model) for model in models]


@router.get(
    "/generation/providers/{provider_name}/models/{model_name}",
    response_model=GenerationModelResponse,
    summary="Получить режимы модели и требования к фотографиям",
    responses={404: {"description": "Провайдер или модель не найдены"}},
)
async def get_generation_model(
    provider_name: str,
    model_name: str,
    current_admin: CurrentAdmin,
) -> GenerationModelResponse:
    """Возвращает настройки и ограничения выбранной модели.

    Args:
        provider_name: Идентификатор провайдера.
        model_name: Идентификатор модели внутри провайдера.
        current_admin: Администратор, авторизованный для просмотра каталога.

    Returns:
        Описание модели и её режимов в формате Admin API.

    Raises:
        GenerationProviderNotFoundError: Провайдер отсутствует в каталоге.
        GenerationCatalogModelNotFoundError: Модель отсутствует у провайдера.
    """
    model = read_service.get_provider_model(provider_name, model_name, catalog)
    return GenerationModelResponse.model_validate(model)


@router.get(
    "/generation/{job_id}",
    response_model=GenerationJobResponse,
    summary="Получить статус задачи генерации",
    responses={404: {"description": "Задача генерации не найдена"}},
)
async def get_generation_status(
    job_id: int,
    current_admin: CurrentAdmin,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> GenerationJobResponse:
    """Возвращает текущее состояние задачи генерации.

    Args:
        job_id: Идентификатор задачи, полученный при её создании.
        current_admin: Администратор, авторизованный для просмотра задачи.
        session: Сессия PostgreSQL для текущего запроса.

    Returns:
        Данные задачи с её текущим статусом. При ошибке выполнения
        ответ также содержит сохранённые сведения об ошибке.

    Raises:
        GenerationJobNotFoundError: Задача с таким id отсутствует.
    """
    job = await read_service.get_generation_job(session, job_id)
    return GenerationJobResponse.model_validate(job)

@router.get(
    "/orders/{order_id}/generations",
    response_model=list[GenerationJobResponse],
    summary="Получить историю генераций заказа",
    responses={404: {"description": "Заказ не найден"}},
)
async def list_order_generations(
    order_id: int,
    current_admin: CurrentAdmin,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> list[GenerationJobResponse]:
    """Возвращает все задачи генерации конкретного заказа.

    Args:
        order_id: Идентификатор заказа из пути запроса.
        current_admin: Авторизованный администратор.
        session: Сессия PostgreSQL для текущего запроса.

    Returns:
        Список задач от новых к старым. Для каждой задачи доступны
        статус, выбранная модель и сведения об ошибке, если она возникла.

    Raises:
        OrderNotFoundError: Заказ с указанным идентификатором отсутствует.
    """
    jobs = await read_service.get_order_generation_history(session, order_id)
    return [GenerationJobResponse.model_validate(job) for job in jobs]


@router.get(
    "/orders/{order_id}/models",
    response_model=list[OrderModelResponse],
    summary="Получить файлы генераций заказа",
    responses={404: {"description": "Заказ не найден"}},
)
async def list_order_generation_files(
    order_id: int,
    current_admin: CurrentAdmin,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> list[OrderModelResponse]:
    """Возвращает сведения обо всех сгенерированных файлах заказа.

    Args:
        order_id: Идентификатор заказа из пути запроса.
        current_admin: Авторизованный администратор.
        session: Сессия PostgreSQL для текущего запроса.

    Returns:
        По одной записи на каждый сохранённый файл. Запись содержит
        имя, формат, размер, ключ в хранилище и generation_job_id.

    Raises:
        OrderNotFoundError: Заказ с указанным идентификатором отсутствует.
    """
    files = await read_service.get_order_generation_files(session, order_id)
    return [OrderModelResponse.model_validate(file) for file in files]