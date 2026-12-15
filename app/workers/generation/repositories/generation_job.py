from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import cast

from sqlalchemy import CursorResult, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models.generation_job import (
    GenerationJob,
    GenerationJobStatus,
)


from collections.abc import Collection
from datetime import timedelta
from uuid import UUID, uuid4

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models.generation_job import (
    GenerationJob,
    GenerationJobStatus,
)
from app.database.models.order_model import OrderModel


@dataclass(frozen=True)
class StoredGenerationFile:
    """Сведения о файле генерации, уже загруженном в MinIO.

    Attributes:
        storage_key: Полный ключ объекта в MinIO.
        filename: Имя файла, которое будет показано администратору.
        format: Формат файла, например "glb".
        content_type: MIME-тип, например "model/gltf-binary".
        size: Размер загруженного файла в байтах.
    """

    storage_key: str
    filename: str
    format: str
    content_type: str
    size: int


async def claim_next_job(
    session: AsyncSession,
    *,
    available_providers: Collection[str],
    lease_seconds: int,
) -> GenerationJob | None:
    """Забирает из очереди одну задачу для выполнения воркером.

    Выбирает самую старую готовую задачу среди провайдеров, у которых
    есть свободное место. Блокирует строку на время короткой транзакции,
    переводит задачу в PROCESSING и назначает токен текущей попытки.

    Args:
        session: Отдельная сессия воркера без начатой транзакции.
            Функция сама открывает и завершает транзакцию.
            Для чтения возвращённой задачи после commit фабрика сессий
            должна использовать expire_on_commit=False.
        available_providers: Имена провайдеров, для которых планировщик
            сейчас может запустить задачу, например ["genapi"].
        lease_seconds: На сколько секунд воркер получает задачу.
            Во время длительной генерации воркер будет продлевать
            этот срок отдельным методом.

    Returns:
        Задача в статусе PROCESSING с заполненными claim_token и
        lease_expires_at. Возвращает None, если подходящих задач нет,
        свободных провайдеров нет или строки уже забирает другой исполнитель.

    Raises:
        ValueError: Время владения задачей меньше или равно нулю.
    """
    if lease_seconds <= 0:
        raise ValueError("lease_seconds должен быть больше нуля")

    if not available_providers:
        return None

    async with session.begin():
        # В модели используются timestamp без часового пояса.
        now = (await session.execute(select(func.localtimestamp()))).scalar_one()

        statement = (
            select(GenerationJob)
            .where(
                GenerationJob.status == GenerationJobStatus.PENDING.value,
                GenerationJob.provider_name.in_(available_providers),
                or_(
                    GenerationJob.next_attempt_at.is_(None),
                    GenerationJob.next_attempt_at <= now,
                ),
            )
            .order_by(GenerationJob.created_at, GenerationJob.id)
            .limit(1)
            .with_for_update(skip_locked=True)
        )

        job = await session.scalar(statement)
        if job is None:
            return None

        job.status = GenerationJobStatus.PROCESSING.value
        job.claim_token = uuid4()
        job.lease_expires_at = now + timedelta(seconds=lease_seconds)
        job.attempts += 1
        job.next_attempt_at = None

        if job.started_at is None:
            job.started_at = now

    return job


async def renew_job_lease(
    session: AsyncSession,
    *,
    job_id: int,
    claim_token: UUID,
    lease_seconds: int,
) -> bool:
    """Продлевает срок владения задачей для текущей попытки выполнения.

    Обновляет задачу, только если она находится в PROCESSING, токен
    совпадает и предыдущий срок владения ещё не истёк. Проверка условий
    и изменение срока выполняются одним запросом PostgreSQL.

    Args:
        session: Отдельная сессия воркера без начатой транзакции.
            Функция сама открывает и завершает короткую транзакцию.
        job_id: Внутренний идентификатор задачи генерации.
        claim_token: Токен, полученный при захвате задачи.
        lease_seconds: Новый срок владения в секундах, отсчитываемый
            от текущего времени базы данных.

    Returns:
        True, если срок успешно продлён. False, если задача отсутствует,
        вышла из PROCESSING, принадлежит другой попытке или срок истёк.

    Raises:
        ValueError: Срок владения меньше или равен нулю.
        SQLAlchemyError: Не удалось выполнить запрос или зафиксировать
            транзакцию.
    """
    if lease_seconds <= 0:
        raise ValueError("lease_seconds должен быть больше нуля")

    now = func.localtimestamp()

    statement = (
        update(GenerationJob)
        .where(
            GenerationJob.id == job_id,
            GenerationJob.status == GenerationJobStatus.PROCESSING.value,
            GenerationJob.claim_token == claim_token,
            GenerationJob.lease_expires_at > now,
        )
        .values(
            lease_expires_at=now + timedelta(seconds=lease_seconds),
        )
        .returning(GenerationJob.id)
        .execution_options(synchronize_session=False)
    )

    async with session.begin():
        result = await session.execute(statement)
        renewed_job_id = result.scalar_one_or_none()

    return renewed_job_id is not None

async def mark_submission_started(
    session: AsyncSession,
    *,
    job_id: int,
    claim_token: UUID,
) -> bool:
    """Фиксирует начало первой отправки запроса провайдеру.

    Вызывается после подготовки фотографий и параметров, непосредственно
    перед start_generation(). Время отправки фиксируется отдельной
    транзакцией, чтобы отметка сохранилась при перезапуске воркера.

    Args:
        session: Отдельная сессия воркера без начатой транзакции.
        job_id: Внутренний идентификатор задачи генерации.
        claim_token: Токен попытки, которая собирается отправить запрос.

    Returns:
        True, если эта попытка установила отметку и может отправить запрос.
        False, если задача отсутствует, попытка потеряла владение, отправка
        уже отмечена или у задачи уже есть идентификатор провайдера.

    Raises:
        SQLAlchemyError: Не удалось выполнить запрос или подтвердить
            фиксацию транзакции. В этом случае отправку начинать нельзя.
    """
    now = func.localtimestamp()

    statement = (
        update(GenerationJob)
        .where(
            GenerationJob.id == job_id,
            GenerationJob.status == GenerationJobStatus.PROCESSING.value,
            GenerationJob.claim_token == claim_token,
            GenerationJob.lease_expires_at > now,
            GenerationJob.external_request_id.is_(None),
            GenerationJob.submission_started_at.is_(None),
        )
        .values(submission_started_at=now)
        .returning(GenerationJob.id)
        .execution_options(synchronize_session=False)
    )

    async with session.begin():
        result = await session.execute(statement)
        marked_job_id = result.scalar_one_or_none()

    return marked_job_id is not None


async def save_external_request_id(
    session: AsyncSession,
    *,
    job_id: int,
    claim_token: UUID,
    external_request_id: str,
) -> bool:
    """Сохраняет идентификатор задачи, созданной у провайдера.

    Повторное сохранение того же идентификатора допустимо, пока попытка
    владеет задачей. Это позволяет повторить запись в БД, если после
    получения ответа GenAPI возникла ошибка соединения с PostgreSQL.
    Уже сохранённый другой идентификатор перезаписать нельзя.

    Args:
        session: Отдельная сессия воркера без начатой транзакции.
        job_id: Внутренний идентификатор задачи генерации.
        claim_token: Токен попытки, отправившей запрос.
        external_request_id: Идентификатор из GenerationHandle.external_id,
            который вернул провайдер.

    Returns:
        True, если идентификатор сохранён или уже имел то же значение.
        False, если задача отсутствует, попытка потеряла владение,
        начало отправки не зафиксировано или сохранён другой идентификатор.

    Raises:
        ValueError: Передан пустой идентификатор провайдера.
        SQLAlchemyError: Не удалось выполнить запрос или подтвердить
            фиксацию транзакции.
    """
    if not external_request_id.strip():
        raise ValueError("external_request_id не должен быть пустым")

    now = func.localtimestamp()

    statement = (
        update(GenerationJob)
        .where(
            GenerationJob.id == job_id,
            GenerationJob.status == GenerationJobStatus.PROCESSING.value,
            GenerationJob.claim_token == claim_token,
            GenerationJob.lease_expires_at > now,
            GenerationJob.submission_started_at.is_not(None),
            or_(
                GenerationJob.external_request_id.is_(None),
                GenerationJob.external_request_id == external_request_id,
            ),
        )
        .values(external_request_id=external_request_id)
        .returning(GenerationJob.id)
        .execution_options(synchronize_session=False)
    )

    async with session.begin():
        result = await session.execute(statement)
        saved_job_id = result.scalar_one_or_none()

    return saved_job_id is not None


async def requeue_job(
    session: AsyncSession,
    *,
    job_id: int,
    claim_token: UUID,
    error_code: str,
    error: str,
    retry_delay_seconds: int,
    max_attempts: int,
    submission_rejected: bool = False,
) -> bool:
    """Возвращает задачу в очередь и назначает время следующей попытки.

    Если внешний ID уже сохранён, следующая попытка продолжит работу
    с той же генерацией у провайдера. Если отправка была начата, но ID
    отсутствует, возврат разрешён только при подтверждении, что провайдер
    не принял запрос.

    Args:
        session: Отдельная сессия воркера без начатой транзакции.
        job_id: Внутренний идентификатор задачи.
        claim_token: Токен текущей попытки.
        error_code: Код причины повторной попытки.
        error: Описание причины, которое можно показать администратору.
        retry_delay_seconds: Через сколько секунд задача снова станет
            доступна для захвата.
        max_attempts: Максимальное количество начатых попыток, включая
            текущую. Счётчик увеличивает claim_next_job().
        submission_rejected: True, только если достоверно известно,
            что текущий запрос на создание генерации не был принят.
            В этом случае разрешается сбросить отметку начала отправки.

    Returns:
        True, если задача переведена в PENDING. False, если условия
        возврата не выполнены: например, попытка потеряла владение,
        исчерпан лимит попыток или исход отправки неизвестен.

    Raises:
        ValueError: Задана отрицательная задержка или лимит попыток меньше 1.
        SQLAlchemyError: Не удалось выполнить запрос или подтвердить запись.
    """
    if retry_delay_seconds < 0:
        raise ValueError("retry_delay_seconds не может быть отрицательным")
    if max_attempts < 1:
        raise ValueError("max_attempts должен быть не меньше 1")

    now = func.localtimestamp()

    statement = update(GenerationJob).where(
        GenerationJob.id == job_id,
        GenerationJob.status == GenerationJobStatus.PROCESSING.value,
        GenerationJob.claim_token == claim_token,
        GenerationJob.lease_expires_at > now,
        GenerationJob.attempts < max_attempts,
    )

    if submission_rejected:
        # Повторяем отправку только при отсутствии внешнего ID.
        statement = statement.where(
            GenerationJob.external_request_id.is_(None),
        ).values(submission_started_at=None)
    else:
        # Либо отправка ещё не начиналась, либо уже есть ID для продолжения.
        statement = statement.where(
            or_(
                GenerationJob.submission_started_at.is_(None),
                GenerationJob.external_request_id.is_not(None),
            ),
        )

    statement = (
        statement.values(
            status=GenerationJobStatus.PENDING.value,
            next_attempt_at=now + timedelta(seconds=retry_delay_seconds),
            error_code=error_code,
            error=error,
            retryable=False,
            claim_token=None,
            lease_expires_at=None,
        )
        .returning(GenerationJob.id)
        .execution_options(synchronize_session=False)
    )

    async with session.begin():
        result = await session.execute(statement)
        requeued_job_id = result.scalar_one_or_none()

    return requeued_job_id is not None

async def fail_job(
    session: AsyncSession,
    *,
    job_id: int,
    claim_token: UUID,
    error_code: str,
    error: str,
    retryable: bool = False,
) -> bool:
    """Завершает текущую попытку и переводит задачу в FAILED.

    Сохраняет причину ошибки для Admin API, время завершения и признак
    допустимости ручного повтора. Сведения об отправке провайдеру
    остаются в записи для последующего разбора.

    Args:
        session: Отдельная сессия воркера без начатой транзакции.
        job_id: Внутренний идентификатор задачи.
        claim_token: Токен текущей попытки.
        error_code: Машиночитаемый код ошибки.
        error: Понятное администратору сообщение без ключей API,
            подписанных ссылок и других секретов.
        retryable: Разрешено ли администратору создать новую задачу
            повторного запуска. При неизвестном исходе отправки — False.

    Returns:
        True, если задача переведена в FAILED. False, если задача
        отсутствует, уже вышла из PROCESSING или попытка потеряла владение.

    Raises:
        SQLAlchemyError: Не удалось выполнить запрос или подтвердить запись.
    """
    now = func.localtimestamp()

    statement = (
        update(GenerationJob)
        .where(
            GenerationJob.id == job_id,
            GenerationJob.status == GenerationJobStatus.PROCESSING.value,
            GenerationJob.claim_token == claim_token,
            GenerationJob.lease_expires_at > now,
        )
        .values(
            status=GenerationJobStatus.FAILED.value,
            error_code=error_code,
            error=error,
            retryable=retryable,
            finished_at=now,
            next_attempt_at=None,
            claim_token=None,
            lease_expires_at=None,
        )
        .returning(GenerationJob.id)
        .execution_options(synchronize_session=False)
    )

    async with session.begin():
        result = await session.execute(statement)
        failed_job_id = result.scalar_one_or_none()

    return failed_job_id is not None

async def complete_job(
    session: AsyncSession,
    *,
    job_id: int,
    claim_token: UUID,
    files: list[StoredGenerationFile],
) -> bool:
    """Сохраняет все результаты генерации и завершает задачу.

    Проверяет право текущей попытки на завершение задачи. Если проверка
    пройдена, записывает по одному OrderModel для каждого файла и переводит
    задачу в SUCCESS. Все изменения фиксируются одной транзакцией.

    Args:
        session: Отдельная сессия воркера без начатой транзакции.
        job_id: Внутренний идентификатор задачи генерации.
        claim_token: Токен попытки, которая загрузила файлы в MinIO.
        files: Сведения обо всех файлах результата. К моменту вызова
            каждый файл должен быть успешно загружен в MinIO.

    Returns:
        True, если результаты и успешный статус зафиксированы в БД.
        False, если задача отсутствует, уже вышла из PROCESSING,
        принадлежит другой попытке или срок владения истёк.

    Raises:
        ValueError: Передан пустой список файлов.
        SQLAlchemyError: Не удалось записать результаты или подтвердить
            фиксацию транзакции.
    """
    if not files:
        raise ValueError("Нельзя завершить генерацию без файлов результата")

    now = func.localtimestamp()

    statement = (
        update(GenerationJob)
        .where(
            GenerationJob.id == job_id,
            GenerationJob.status == GenerationJobStatus.PROCESSING.value,
            GenerationJob.claim_token == claim_token,
            GenerationJob.lease_expires_at > now,
        )
        .values(
            status=GenerationJobStatus.SUCCESS.value,
            finished_at=now,
            error=None,
            error_code=None,
            retryable=False,
            next_attempt_at=None,
            claim_token=None,
            lease_expires_at=None,
        )
        .returning(GenerationJob.order_id)
        .execution_options(synchronize_session=False)
    )

    async with session.begin():
        result = await session.execute(statement)
        order_id = result.scalar_one_or_none()

        if order_id is None:
            return False

        for file in files:
            session.add(
                OrderModel(
                    order_id=order_id,
                    generation_job_id=job_id,
                    storage_key=file.storage_key,
                    filename=file.filename,
                    format=file.format,
                    content_type=file.content_type,
                    size=file.size,
                )
            )

    return True

async def recover_expired_jobs(
    session: AsyncSession,
    *,
    max_attempts: int,
    batch_size: int = 50,
) -> int:
    """Обрабатывает задачи, у которых истёк срок владения воркера.

    Выбирает одну партию задач в статусе PROCESSING. Если выполнение
    можно безопасно продолжить, возвращает задачу в очередь. Если
    исход отправки неизвестен или исчерпан лимит попыток, завершает
    задачу с ошибкой.

    Args:
        session: Отдельная сессия воркера без начатой транзакции.
        max_attempts: Максимальное количество начатых попыток выполнения.
            Попытки учитываются при захвате задачи в claim_next_job().
        batch_size: Максимальное количество задач, обрабатываемых
            за одну транзакцию.

    Returns:
        Количество обработанных задач, включая возвращённые в очередь
        и переведённые в FAILED. Возвращает 0, если подходящих задач нет.

    Raises:
        ValueError: Лимит попыток или размер партии меньше единицы.
        SQLAlchemyError: Не удалось прочитать задачи или сохранить изменения.
    """
    if max_attempts < 1:
        raise ValueError("max_attempts должен быть не меньше 1")
    if batch_size < 1:
        raise ValueError("batch_size должен быть не меньше 1")

    async with session.begin():
        now = (await session.execute(select(func.localtimestamp()))).scalar_one()

        statement = (
            select(GenerationJob)
            .where(
                GenerationJob.status == GenerationJobStatus.PROCESSING.value,
                GenerationJob.lease_expires_at <= now,
            )
            .order_by(GenerationJob.lease_expires_at, GenerationJob.id)
            .limit(batch_size)
            .with_for_update(skip_locked=True)
        )

        jobs = (await session.scalars(statement)).all()

        for job in jobs:
            # Старый воркер больше не владеет задачей.
            job.claim_token = None
            job.lease_expires_at = None
            job.next_attempt_at = None
            job.retryable = False

            if (
                job.external_request_id is None
                and job.submission_started_at is not None
            ):
                job.status = GenerationJobStatus.FAILED.value
                job.finished_at = now
                job.error_code = "SUBMISSION_UNKNOWN"
                job.error = (
                    "Воркер потерял связь после начала отправки. "
                    "Неизвестно, принял ли провайдер запрос. "
                    "Автоматическая повторная отправка остановлена."
                )

            elif job.attempts >= max_attempts:
                job.status = GenerationJobStatus.FAILED.value
                job.finished_at = now
                job.error_code = "ATTEMPTS_EXHAUSTED"
                job.error = (
                    "Истёк срок владения задачей, "
                    "и лимит попыток выполнения исчерпан."
                )

            else:
                job.status = GenerationJobStatus.PENDING.value
                job.next_attempt_at = now
                job.error_code = "LEASE_EXPIRED"
                job.error = (
                    "Истёк срок владения задачей. "
                    "Задача возвращена в очередь для продолжения."
                )

        processed_count = len(jobs)

    return processed_count
