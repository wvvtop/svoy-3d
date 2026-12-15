import asyncio
import logging

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.services.generation.catalog import GenerationCatalog
from app.services.generation.config import GenerationSettings
from app.services.generation.registry import ProviderRegistry
from app.services.storage import StorageService
from app.workers.generation.repositories.generation_job import (
    claim_next_job,
    recover_expired_jobs,
)
from app.workers.generation.services.model_generation import (
    execute_generation_job,
)


logger = logging.getLogger(__name__)


class GenerationScheduler:
    """Планирует параллельное выполнение задач генерации в одном процессе.

    Для каждого провайдера учитывает количество выполняющихся задач.
    При освобождении места берёт следующую подходящую задачу из очереди.
    Периодически восстанавливает задачи с истёкшим сроком владения.
    """

    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        registry: ProviderRegistry,
        catalog: GenerationCatalog,
        settings: GenerationSettings,
        provider_limits: dict[str, int],
        photo_storage: StorageService,
        model_storage: StorageService,
    ) -> None:
        """Сохраняет зависимости и настройки планировщика.

        Args:
            session_factory: Фабрика сессий PostgreSQL. Каждая операция
                захвата или восстановления получает отдельную сессию.
            registry: Реестр созданных экземпляров провайдеров.
            catalog: Каталог моделей и поддерживаемых режимов.
            settings: Общий лимит задач, интервалы опроса и восстановления,
                время ожидания при остановке и настройки генерации.
            provider_limits: Максимальное количество одновременно
                выполняющихся задач для каждого провайдера.
            photo_storage: Хранилище исходных фотографий заказов.
            model_storage: Хранилище файлов результата.
        """
        self._session_factory = session_factory
        self._registry = registry
        self._catalog = catalog
        self._settings = settings
        self._provider_limits = dict(provider_limits)
        self._photo_storage = photo_storage
        self._model_storage = model_storage

        # Ключ — локальная задача asyncio, значение — имя провайдера.
        self._running: dict[asyncio.Task[None], str] = {}

        # Будим планировщик при освобождении места или запросе остановки.
        self._wake_up = asyncio.Event()
        self._stopping = False

    def stop(self) -> None:
        """Запрашивает остановку планировщика.

        После запроса новые захваты не начинаются. Уже запущенные задачи
        получают время на завершение согласно GENERATION_SHUTDOWN_TIMEOUT.
        """
        self._stopping = True
        self._wake_up.set()

    async def run(self) -> None:
        """Обрабатывает очередь до вызова stop() или отмены корутины.

        При запуске сразу проверяет просроченные задачи. Затем заполняет
        свободные места и ждёт завершения работы либо очередной проверки
        PostgreSQL. Временный сбой БД задерживает следующий опрос.
        """
        loop = asyncio.get_running_loop()
        next_recovery_at = loop.time()

        try:
            while not self._stopping:
                self._wake_up.clear()
                self._collect_finished()

                try:
                    if loop.time() >= next_recovery_at:
                        await self._recover_jobs()
                        next_recovery_at = (
                            loop.time()
                            + self._settings.GENERATION_RECOVERY_INTERVAL
                        )

                    await self._fill_free_slots()

                except SQLAlchemyError:
                    logger.exception(
                        "Ошибка PostgreSQL при обработке очереди генерации"
                    )
                    # Не повторяем неудачный запрос в непрерывном цикле.
                    await self._wait_for_wakeup(
                        self._settings.GENERATION_QUEUE_POLL_INTERVAL
                    )
                    continue

                # Опрос очереди и восстановление имеют независимые интервалы.
                wait_seconds = min(
                    self._settings.GENERATION_QUEUE_POLL_INTERVAL,
                    max(0.0, next_recovery_at - loop.time()),
                )
                await self._wait_for_wakeup(wait_seconds)

        finally:
            self._stopping = True
            await self._finish_running_jobs()

    def _available_providers(self) -> list[str]:
        """Возвращает имена провайдеров, у которых есть свободное место."""
        busy: dict[str, int] = {}

        for provider_name in self._running.values():
            busy[provider_name] = busy.get(provider_name, 0) + 1

        return [
            name
            for name, limit in self._provider_limits.items()
            if busy.get(name, 0) < limit
        ]

    async def _fill_free_slots(self) -> None:
        """Забирает задачи из БД до заполнения мест или исчерпания очереди.

        Перед каждым захватом пересчитывает доступных провайдеров.
        Как только задача захвачена, сразу регистрирует её в _running,
        чтобы следующий захват учитывал занятое место.
        """
        global_limit = self._settings.GENERATION_MAX_CONCURRENT_JOBS

        while not self._stopping and len(self._running) < global_limit:
            available = self._available_providers()
            if not available:
                return

            async with self._session_factory() as session:
                job = await claim_next_job(
                    session,
                    available_providers=available,
                    lease_seconds=self._settings.GENERATION_LEASE_SECONDS,
                )

            if job is None:
                return

            # Если stop() пришёл во время запроса к БД, этот захват уже
            # состоялся. Запускаем задачу и учитываем её при остановке.
            provider = self._registry.get(job.provider_name)

            task = asyncio.create_task(
                execute_generation_job(
                    self._session_factory,
                    job=job,
                    provider=provider,
                    catalog=self._catalog,
                    settings=self._settings,
                    photo_storage=self._photo_storage,
                    model_storage=self._model_storage,
                ),
                name=f"generation-job-{job.id}",
            )
            self._running[task] = job.provider_name
            task.add_done_callback(self._on_job_done)

    def _on_job_done(self, task: asyncio.Task[None]) -> None:
        """Будит планировщик после окончания локальной задачи.

        Args:
            task: Завершившаяся задача. Её результат обрабатывается
                в основном цикле планировщика.
        """
        self._wake_up.set()

    def _collect_finished(self) -> None:
        """Освобождает занятые места и записывает неожиданные ошибки в лог."""
        for task in list(self._running):
            if not task.done():
                continue

            provider_name = self._running.pop(task)

            if task.cancelled():
                logger.info("Остановлена задача %s", task.get_name())
                continue

            try:
                task.result()
            except Exception:
                logger.exception(
                    "Ошибка выполнения %s у провайдера %s",
                    task.get_name(),
                    provider_name,
                )

    async def _recover_jobs(self) -> None:
        """Обрабатывает одну партию задач с истёкшим сроком владения."""
        async with self._session_factory() as session:
            recovered = await recover_expired_jobs(
                session,
                max_attempts=self._settings.GENERATION_MAX_ATTEMPTS,
            )

        if recovered:
            logger.info("Обработано просроченных задач: %s", recovered)

    async def _wait_for_wakeup(self, timeout: float) -> None:
        """Ждёт освобождения места, запроса остановки или истечения таймера.

        Args:
            timeout: Максимальная продолжительность ожидания в секундах.
        """
        if self._stopping or timeout <= 0:
            return

        try:
            await asyncio.wait_for(self._wake_up.wait(), timeout=timeout)
        except asyncio.TimeoutError:
            pass

    async def _finish_running_jobs(self) -> None:
        """Даёт активным задачам время завершиться и отменяет оставшиеся."""
        if not self._running:
            return

        tasks = list(self._running)
        try:
            await asyncio.wait(
                tasks,
                timeout=self._settings.GENERATION_SHUTDOWN_TIMEOUT,
            )
        finally:
            for task in tasks:
                if not task.done():
                    task.cancel()

            await asyncio.gather(*tasks, return_exceptions=True)
            self._collect_finished()