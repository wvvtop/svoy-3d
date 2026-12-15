from sqlalchemy.ext.asyncio import AsyncSession
from app.database.models.generation_job import (
    GenerationJob,
    GenerationMode,
)
from app.database.models.user import User
from app.exceptions.generation import (
    GenerationSelectionError,
    MissingPhotosForGenerationError,
)
from app.exceptions.order import OrderNotFoundError
from app.schemas.generation_job import GenerationJobCreate
from app.servers.admin.repositories.generation_jobs import (
    create_generation_job,
)
from app.servers.admin.repositories.order.get import (
    get_order_by_order_id,
)
from app.servers.admin.repositories.order_image.get import(
    get_order_photos_by_positions
)
from app.services.generation.catalog import GenerationCatalog
from app.services.generation.config import GenerationSettings
from app.services.generation.exceptions import GenerationModeNotSupportedError, GenerationModelNotFoundError, ProviderNotFoundError


async def create_generation_task(
    session: AsyncSession,
    *,
    user: User,
    order_id: int,
    payload: GenerationJobCreate,
    catalog: GenerationCatalog,
    settings: GenerationSettings,
) -> GenerationJob:
    """Проверяет параметры генерации и создаёт задачу для заказа.

    Значения, которые администратор пропустил в запросе, берутся
    из конфигурации приложения. Полученное сочетание провайдера,
    модели и режима проверяется по каталогу.

    Args:
        session: Сессия базы данных текущего HTTP-запроса.
        user: Администратор, создающий задачу.
        order_id: Идентификатор заказа с исходными фотографиями.
        payload: Параметры генерации из тела запроса.
        catalog: Каталог доступных моделей и поддерживаемых режимов.
        settings: Конфигурация со значениями генерации по умолчанию.

    Returns:
        Сохранённая задача генерации со статусом PENDING.

    Raises:
        OrderNotFoundError: Заказ с указанным идентификатором отсутствует.
        GenerationSelectionError: Провайдер, модель или режим недоступны.
        MissingPhotosForGenerationError: В заказе отсутствует хотя бы
            одна обязательная фотография для выбранного режима.
        GenerationAlreadyRunningError: Для этого заказа уже есть
            задача в очереди или в работе.
    """
    order = await get_order_by_order_id(session, order_id=order_id)
    if order is None:
        raise OrderNotFoundError(details={"order_id": order_id})

    provider_name = payload.provider_name or settings.GENERATION_PROVIDER
    model_name = payload.model_name or settings.GENERATION_MODEL
    mode_name = payload.generation_mode or settings.GENERATION_MODE

    selection = {
        "provider_name": provider_name,
        "model_name": model_name,
        "generation_mode": mode_name,
    }

    try:
        mode_config = catalog.get_mode_config(
            provider_name=provider_name,
            model_name=model_name,
            mode=mode_name,
        )
    except ProviderNotFoundError as exc:
        raise GenerationSelectionError(
            details={**selection, "reason": "Провайдер недоступен."}
        ) from exc
    except GenerationModelNotFoundError as exc:
        raise GenerationSelectionError(
            details={**selection, "reason": "У провайдера нет такой модели."}
        ) from exc
    except GenerationModeNotSupportedError as exc:
        raise GenerationSelectionError(
            details={**selection, "reason": "Модель не поддерживает этот режим."}
        ) from exc

    textured_mesh = mode_config.textured_mesh_default

    if payload.textured_mesh is not None:
        if mode_config.textured_mesh_default is None:
            raise GenerationSelectionError(
                details={
                    **selection,
                    "parameter": "textured_mesh",
                    "reason": "Этот режим не поддерживает выбор текстурирования.",
                }
            )

        textured_mesh = payload.textured_mesh

    # Поле задачи в ORM использует GenerationMode.
    try:
        generation_mode = GenerationMode(mode_name)
    except ValueError as exc:
        raise GenerationSelectionError(
            details={
                **selection,
                "reason": "Режим есть в каталоге, но ещё не поддерживается "
                          "моделью задачи в базе данных.",
            }
        ) from exc

    required_positions = [
        position.value for position in mode_config.required_positions
    ]

    if required_positions:
        photos = await get_order_photos_by_positions(
            session,
            order_id=order_id,
            positions=required_positions,
        )
        available_positions = {photo.position for photo in photos}
        missing_positions = [
            position for position in required_positions
            if position not in available_positions
        ]

        if missing_positions:
            raise MissingPhotosForGenerationError(
                details={
                    "order_id": order_id,
                    **selection,
                    "missing_positions": missing_positions,
                }
            )

    return await create_generation_job(
        session,
        order_id=order_id,
        provider_name=provider_name,
        model_name=model_name,
        generation_mode=generation_mode,
        created_by=user.id,
        textured_mesh=textured_mesh
    )