from uuid import UUID

from app.database.models.generation_job import GenerationJob, GenerationMode
from app.schemas.enums.order import PhotoPosition
from app.services.generation.catalog import GenerationCatalog
from app.services.generation.config import GenerationSettings
from app.services.generation.exceptions import GenerationModeNotSupportedError, GenerationModelNotFoundError, GenerationPermanentError, GenerationProviderFailedError, GenerationSubmissionUnknownError, GenerationTemporaryError, ProviderNotFoundError
from app.services.generation.provider import GenerationProvider
from app.services.generation.schemas import GenerationHandle, GenerationModeConfig, GenerationRequest, ImagePayload, ProviderStatus
from app.utils.logger import setup_logger
import asyncio
from datetime import timedelta
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from app.servers.admin.repositories.order_image.get import (
    get_order_photos_by_positions,
)
from app.services.storage import StorageService
from app.workers.generation.repositories.generation_job import StoredGenerationFile, complete_job, fail_job, mark_submission_started, renew_job_lease, requeue_job, save_external_request_id


class SubmissionNotAcceptedError(GenerationTemporaryError):
    """Провайдер не принял запрос на запуск. Отправку можно повторить."""


logger = setup_logger(__name__)

def build_generation_request(
    job: GenerationJob,
    *,
    images: dict[PhotoPosition, ImagePayload],
) -> GenerationRequest:
    """Собирает запрос провайдеру из задачи и подготовленных фотографий.

    Args:
        job: Задача с выбранной моделью, режимом и значением текстурирования.
        images: Фотографии, подготовленные prepare_generation_images()
            для модели и режима этой задачи.

    Returns:
        Запрос, готовый для передачи в provider.start_generation().
    """
    mode = job.generation_mode
    mode_name = mode.value if isinstance(mode, GenerationMode) else mode

    return GenerationRequest(
        model_name=job.model_name,
        mode=mode_name,
        images=images,
        textured_mesh=job.textured_mesh,
    )

async def prepare_generation_images(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    order_id: int,
    mode_config: GenerationModeConfig,
    photo_storage: StorageService,
    use_presigned_urls: bool,
    url_expires_minutes: int,
) -> dict[PhotoPosition, ImagePayload]:
    """Подготавливает фотографии заказа для выбранного режима генерации.

    Читает из PostgreSQL метаданные нужных ракурсов. Затем закрывает
    сессию БД и для каждого найденного фото получает временную ссылку
    или читает содержимое файла из MinIO.

    Args:
        session_factory: Фабрика сессий для чтения фотографий заказа.
        order_id: Идентификатор заказа, которому принадлежат фотографии.
        mode_config: Описание режима с обязательными и дополнительными
            ракурсами выбранной модели.
        photo_storage: Хранилище исходных фотографий заказа.
        use_presigned_urls: Если True, подготовить ссылки для провайдера.
            Если False, загрузить содержимое фотографий в байтах.
        url_expires_minutes: Время действия временной ссылки в минутах.
            Используется только при use_presigned_urls=True.

    Returns:
        Словарь, где ключ — ракурс PhotoPosition, а значение — фотография
        с заполненным presigned_url или data. Отсутствующие дополнительные
        ракурсы в словарь не включаются.

    Raises:
        ValueError: Для временных ссылок задан неположительный срок.
        GenerationPermanentError: В заказе отсутствуют обязательные ракурсы.
    """
    if use_presigned_urls and url_expires_minutes <= 0:
        raise ValueError("Срок действия ссылки должен быть больше нуля")

    positions = (
        *mode_config.required_positions,
        *mode_config.optional_positions,
    )
    if not positions:
        return {}

    async with session_factory() as session:
        photos = await get_order_photos_by_positions(
            session=session,
            order_id=order_id,
            positions=[position.value for position in positions],
        )

        # Копируем поля до закрытия сессии.
        images = {
            PhotoPosition(photo.position): ImagePayload(
                position=PhotoPosition(photo.position),
                object_key=photo.original_object_key,
                content_type=photo.content_type,
                filename=photo.original_filename,
            )
            for photo in photos
        }

    missing_positions = [
        position.value
        for position in mode_config.required_positions
        if position not in images
    ]
    if missing_positions:
        raise GenerationPermanentError(
            "Для генерации не хватает обязательных ракурсов: "
            + ", ".join(missing_positions)
        )

    for image in images.values():
        if use_presigned_urls:
            image.presigned_url = await asyncio.to_thread(
                photo_storage.get_presigned_url,
                image.object_key,
                timedelta(minutes=url_expires_minutes),
            )
        else:
            image.data = await asyncio.to_thread(
                photo_storage.get_object,
                image.object_key,
            )

    return images


async def get_or_start_generation(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    job: GenerationJob,
    claim_token: UUID,
    provider: GenerationProvider,
    catalog: GenerationCatalog,
    settings: GenerationSettings,
    photo_storage: StorageService,
) -> GenerationHandle | None:
    """Возвращает внешний идентификатор задачи или запускает генерацию.

    Для ранее отправленной задачи восстанавливает GenerationHandle
    из записи в PostgreSQL. Для новой задачи подготавливает фотографии,
    фиксирует начало отправки и сохраняет ID, полученный от провайдера.

    Args:
        session_factory: Фабрика отдельных сессий PostgreSQL.
        job: Задача, полученная через claim_next_job().
        claim_token: Токен текущей попытки выполнения.
        provider: Провайдер, выбранный по job.provider_name.
        catalog: Каталог моделей и поддерживаемых режимов.
        settings: Настройки генерации, включая срок действия ссылок на фото.
        photo_storage: Хранилище исходных фотографий заказа.

    Returns:
        GenerationHandle для дальнейшего опроса задачи у провайдера.
        Возвращает None, если PostgreSQL не разрешил текущей попытке
        начать отправку или записать внешний ID. В этом случае текущий
        исполнитель прекращает обработку задачи.

    Raises:
        GenerationSubmissionUnknownError: Начало отправки уже зафиксировано,
            но внешний ID неизвестен, либо провайдер не смог подтвердить
            результат нового запроса.
        GenerationPermanentError: Для запуска не хватает обязательных фото
            или провайдер отклонил параметры генерации.
        SQLAlchemyError: Не удалось прочитать данные или подтвердить запись
            в PostgreSQL.
    """
    if job.external_request_id is not None:
        return GenerationHandle(
            provider_name=job.provider_name,
            external_id=job.external_request_id,
        )

    if job.submission_started_at is not None:
        raise GenerationSubmissionUnknownError(
            "Начало отправки уже зафиксировано, но внешний ID отсутствует. "
            "Неизвестно, принял ли провайдер предыдущий запрос."
        )

    mode = job.generation_mode
    mode_name = mode.value if isinstance(mode, GenerationMode) else mode

    mode_config = catalog.get_mode_config(
        provider_name=job.provider_name,
        model_name=job.model_name,
        mode=mode_name,
    )

    images = await prepare_generation_images(
        session_factory,
        order_id=job.order_id,
        mode_config=mode_config,
        photo_storage=photo_storage,
        use_presigned_urls=provider.supports_presigned_urls,
        url_expires_minutes=settings.GENERATION_PHOTO_URL_EXPIRES,
    )

    request = build_generation_request(job, images=images)

    async with session_factory() as session:
        may_submit = await mark_submission_started(
            session,
            job_id=job.id,
            claim_token=claim_token,
        )

    if not may_submit:
        return None

    try:
        handle = await provider.start_generation(request)
    except GenerationSubmissionUnknownError:
        raise
    except GenerationTemporaryError as exc:
        raise SubmissionNotAcceptedError(
            "Провайдер временно недоступен и не принял запрос на генерацию."
        ) from exc

    async with session_factory() as session:
        saved = await save_external_request_id(
            session,
            job_id=job.id,
            claim_token=claim_token,
            external_request_id=handle.external_id,
        )

    if not saved:
        return None

    return handle

async def wait_for_generation(
    provider: GenerationProvider,
    handle: GenerationHandle,
    *,
    poll_interval: float,
    max_wait: float,
) -> None:
    """Ожидает успешного завершения задачи у внешнего провайдера.

    Первый запрос статуса выполняется сразу. Пока задача находится
    в очереди или в работе, функция делает паузу между запросами.
    Общий лимит ожидания включает время HTTP-запросов и пауз.

    Args:
        provider: Провайдер, у которого запущена генерация.
        handle: Идентификатор уже созданной задачи у этого провайдера.
        poll_interval: Пауза в секундах между проверками статуса.
        max_wait: Максимальное время ожидания в секундах в рамках
            текущей попытки воркера.

    Returns:
        None, когда провайдер подтвердил успешное завершение.
        После этого можно вызывать provider.download_result(handle).

    Raises:
        ValueError: Интервал опроса или лимит ожидания не положителен.
        GenerationProviderFailedError: Провайдер сообщил, что генерация
            завершилась ошибкой.
        GenerationTemporaryError: Истёк лимит ожидания либо провайдер
            сообщил о временной ошибке при запросе статуса.
        GenerationPermanentError: Получен неподдерживаемый статус либо
            провайдер сообщил о постоянной ошибке при запросе статуса.
    """
    if poll_interval <= 0:
        raise ValueError("poll_interval должен быть больше нуля")
    if max_wait <= 0:
        raise ValueError("max_wait должен быть больше нуля")

    loop = asyncio.get_running_loop()
    deadline = loop.time() + max_wait

    while True:
        remaining = deadline - loop.time()
        if remaining <= 0:
            break

        try:
            result = await asyncio.wait_for(
                provider.get_status(handle),
                timeout=remaining,
            )
        except asyncio.TimeoutError as exc:
            raise GenerationTemporaryError(
                "Не удалось дождаться ответа провайдера при проверке статуса."
            ) from exc

        if result.status == ProviderStatus.SUCCEEDED:
            return

        if result.status == ProviderStatus.FAILED:
            raise GenerationProviderFailedError(
                "Провайдер сообщил, что генерация завершилась ошибкой."
            )

        if result.status not in (ProviderStatus.QUEUED, ProviderStatus.PROCESSING):
            raise GenerationPermanentError(
                f"Провайдер вернул неподдерживаемый статус: {result.status!r}."
            )

        remaining = deadline - loop.time()
        if remaining > 0:
            await asyncio.sleep(min(poll_interval, remaining))

    raise GenerationTemporaryError(
        "Истёк лимит ожидания результата. "
        "Статус можно повторно проверить по сохранённому внешнему ID."
    )

async def save_generation_results(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    job: GenerationJob,
    claim_token: UUID,
    provider: GenerationProvider,
    handle: GenerationHandle,
    model_storage: StorageService,
) -> bool:
    """Скачивает результаты генерации, сохраняет файлы и завершает задачу.

    Вызывается после того, как провайдер подтвердил успешное завершение
    генерации. Каждый файл загружается в MinIO под отдельным ключом.
    Когда загружены все файлы, их метаданные записываются в PostgreSQL
    вместе с переводом задачи в SUCCESS.

    Args:
        session_factory: Фабрика сессий PostgreSQL.
        job: Задача, результаты которой нужно сохранить.
        claim_token: Токен текущей попытки выполнения.
        provider: Провайдер, у которого завершилась генерация.
        handle: Идентификатор завершённой генерации у провайдера.
        model_storage: Хранилище готовых моделей в MinIO.

    Returns:
        True, если результаты записаны в БД и задача завершена.
        False, если complete_job() не подтвердил владение задачей.
        В этом случае текущий исполнитель прекращает её обработку.

    Raises:
        GenerationPermanentError: Провайдер вернул пустой список файлов
            или файл без содержимого.
        GenerationTemporaryError: Провайдер сообщил о временной ошибке
            при скачивании результата.
        SQLAlchemyError: Не удалось записать результаты в PostgreSQL
            или подтвердить фиксацию транзакции.

    Ошибки загрузки в MinIO передаются вызывающему коду.
    """
    result = await provider.download_result(handle)

    if not result.files:
        raise GenerationPermanentError(
            "Провайдер завершил генерацию, но не вернул ни одного файла."
        )

    # Проверяем весь набор до первой загрузки в MinIO.
    for file in result.files:
        if not file.data:
            raise GenerationPermanentError(
                f"Провайдер вернул пустой файл: {file.filename}."
            )

    stored_files: list[StoredGenerationFile] = []

    for index, file in enumerate(result.files, start=1):
        storage_key = (
            f"models/orders/{job.order_id}/generations/{job.id}/"
            f"{claim_token}/file_{index}.{file.format}"
        )

        await asyncio.to_thread(
            model_storage.upload,
            object_key=storage_key,
            data=file.data,
            content_type=file.content_type,
        )

        stored_files.append(
            StoredGenerationFile(
                storage_key=storage_key,
                filename=file.filename,
                format=file.format,
                content_type=file.content_type,
                size=file.size,
            )
        )

    async with session_factory() as session:
        return await complete_job(
            session,
            job_id=job.id,
            claim_token=claim_token,
            files=stored_files,
        )

async def _run_heartbeat(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    job_id: int,
    claim_token: UUID,
    settings: GenerationSettings,
) -> None:
    """Продлевает владение задачей, пока выполняется генерация.

    Args:
        session_factory: Фабрика отдельных сессий для продления срока.
        job_id: Внутренний идентификатор задачи.
        claim_token: Токен текущей попытки.
        settings: Интервал heartbeat и срок владения задачей в секундах.

    Returns:
        Завершается, если БД больше не подтверждает владение задачей.
        При штатном завершении генерации вызывающая функция отменяет
        heartbeat.

    Raises:
        SQLAlchemyError: Не удалось проверить или продлить владение.
    """
    while True:
        await asyncio.sleep(settings.GENERATION_HEARTBEAT_INTERVAL)

        async with session_factory() as session:
            renewed = await renew_job_lease(
                session,
                job_id=job_id,
                claim_token=claim_token,
                lease_seconds=settings.GENERATION_LEASE_SECONDS,
            )

        if not renewed:
            return

async def _process_generation_job(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    job: GenerationJob,
    claim_token: UUID,
    provider: GenerationProvider,
    catalog: GenerationCatalog,
    settings: GenerationSettings,
    photo_storage: StorageService,
    model_storage: StorageService,
) -> None:
    """Выполняет одну попытку генерации для уже захваченной задачи.

    Args:
        session_factory: Фабрика сессий PostgreSQL.
        job: Задача, полученная через claim_next_job().
        claim_token: Токен этой попытки.
        provider: Провайдер, соответствующий job.provider_name.
        catalog: Каталог моделей и режимов.
        settings: Настройки опроса, задержки и количества попыток.
        photo_storage: Хранилище исходных фотографий.
        model_storage: Хранилище сгенерированных файлов.

    Returns:
        Завершается после сохранения результата, возврата задачи в очередь,
        фиксации ошибки или потери владения.

    Raises:
        Exception: Неожиданная ошибка инфраструктуры или программы.
            Задача с истёкшим сроком владения будет обработана восстановлением.
    """
    try:
        handle = await get_or_start_generation(
            session_factory,
            job=job,
            claim_token=claim_token,
            provider=provider,
            catalog=catalog,
            settings=settings,
            photo_storage=photo_storage,
        )
        if handle is None:
            return

        await wait_for_generation(
            provider,
            handle,
            poll_interval=settings.GENERATION_POLL_INTERVAL,
            max_wait=settings.GENERATION_MAX_POLL_WAIT,
        )

        await save_generation_results(
            session_factory,
            job=job,
            claim_token=claim_token,
            provider=provider,
            handle=handle,
            model_storage=model_storage,
        )
        return

    except GenerationSubmissionUnknownError as exc:
        error_code = exc.code
        error = (
            "Не удалось подтвердить создание задачи у провайдера. "
            "Автоматическая повторная отправка остановлена."
        )

    except GenerationProviderFailedError as exc:
        error_code = exc.code
        error = "Провайдер сообщил, что генерация завершилась ошибкой."

    except GenerationTemporaryError as exc:
        error_code = exc.code
        error = "Временная ошибка при обращении к провайдеру."

        if job.attempts < settings.GENERATION_MAX_ATTEMPTS:
            async with session_factory() as session:
                await requeue_job(
                    session,
                    job_id=job.id,
                    claim_token=claim_token,
                    error_code=error_code,
                    error=error,
                    retry_delay_seconds=settings.GENERATION_RETRY_DELAY,
                    max_attempts=settings.GENERATION_MAX_ATTEMPTS,
                    submission_rejected=isinstance(
                        exc, SubmissionNotAcceptedError
                    ),
                )
            return

        error = "Исчерпан лимит попыток после временной ошибки провайдера."

    except (
        ProviderNotFoundError,
        GenerationModelNotFoundError,
        GenerationModeNotSupportedError,
    ) as exc:
        error_code = exc.code
        error = "Выбранный провайдер, модель или режим отсутствует в каталоге."

    except GenerationPermanentError as exc:
        error_code = exc.code
        error = (
            "Не удалось выполнить генерацию с текущими входными данными "
            "или обработать полученный результат."
        )

    async with session_factory() as session:
        await fail_job(
            session,
            job_id=job.id,
            claim_token=claim_token,
            error_code=error_code,
            error=error,
            retryable=False,
        )


async def execute_generation_job(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    job: GenerationJob,
    provider: GenerationProvider,
    catalog: GenerationCatalog,
    settings: GenerationSettings,
    photo_storage: StorageService,
    model_storage: StorageService,
) -> None:
    """Запускает обработку захваченной задачи вместе с heartbeat.

    Args:
        session_factory: Фабрика сессий PostgreSQL. Обработка и heartbeat
            открывают собственные короткие сессии.
        job: Задача в PROCESSING с токеном, выданным claim_next_job().
        provider: Провайдер, выбранный по имени из задачи.
        catalog: Каталог моделей генерации.
        settings: Настройки выполнения задачи и heartbeat.
        photo_storage: Хранилище фотографий заказа.
        model_storage: Хранилище результатов генерации.

    Returns:
        Завершается, когда обработка закончена или владение потеряно.

    Raises:
        ValueError: У переданной задачи отсутствует токен владения.
        Exception: Ошибка обработки или heartbeat, которую нужно записать
            в технический журнал воркера.
    """
    claim_token = job.claim_token
    if claim_token is None:
        raise ValueError(f"У задачи {job.id} отсутствует claim_token")

    processing = asyncio.create_task(
        _process_generation_job(
            session_factory,
            job=job,
            claim_token=claim_token,
            provider=provider,
            catalog=catalog,
            settings=settings,
            photo_storage=photo_storage,
            model_storage=model_storage,
        ),
        name=f"generation-{job.id}",
    )

    heartbeat = asyncio.create_task(
        _run_heartbeat(
            session_factory,
            job_id=job.id,
            claim_token=claim_token,
            settings=settings,
        ),
        name=f"generation-heartbeat-{job.id}",
    )

    try:
        done, _ = await asyncio.wait(
            {processing, heartbeat},
            return_when=asyncio.FIRST_COMPLETED,
        )

        if processing in done:
            await processing
        else:
            # Если heartbeat упал, исключение получит планировщик.
            # Если он вернулся штатно, токен уже не даёт права на запись.
            await heartbeat
            logger.info("Обработка задачи %s остановлена по heartbeat", job.id)

    finally:
        for task in (processing, heartbeat):
            if not task.done():
                task.cancel()

        await asyncio.gather(processing, heartbeat, return_exceptions=True)
