import asyncio
import signal
from contextlib import AsyncExitStack

from sqlalchemy import URL
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.database.database import create_database
from app.integrations.storage.client import (
    create_minio_client,
    create_minio_public_client,
)
from app.services.generation.factory import GenerationFactory
from app.services.storage import StorageService
from app.utils.logger import setup_logger
from app.workers.generation.config import WorkerConfig
from app.workers.generation.scheduler import GenerationScheduler


logger = setup_logger("worker")


async def main() -> None:
    """Запускает воркер генерации и освобождает ресурсы при остановке.

    Загружает настройки воркера, создаёт фабрику сессий PostgreSQL,
    подключает хранилища фотографий и моделей. Затем собирает каталог
    и реестр провайдеров и запускает параллельную обработку очереди.

    Returns:
        Завершается после остановки планировщика и закрытия подключений.

    Raises:
        ValueError: Настройки подключения или провайдера некорректны.
        Exception: Не удалось подготовить хранилище, собрать провайдеры
            или запустить планировщик. Уже созданные ресурсы PostgreSQL
            и реестра провайдеров освобождаются при выходе.
    """
    config = WorkerConfig()
    factory = GenerationFactory(config)
    catalog = factory.build_catalog()
    provider_limits = factory.build_provider_limits()

    if not provider_limits:
        raise ValueError("Для воркера не включён ни один провайдер генерации")


    async with AsyncExitStack() as resources:
        engine, session_factory = create_database()
        resources.push_async_callback(engine.dispose)

        minio_client = create_minio_client()
        minio_public_client = create_minio_public_client()

        photo_storage = StorageService(
            client=minio_client,
            public_client=minio_public_client,
            bucket=config.MINIO_BUCKET_PHOTOS,
        )
        model_storage = StorageService(
            client=minio_client,
            public_client=minio_public_client,
            bucket=config.MINIO_BUCKET_MODELS,
        )

        await asyncio.to_thread(photo_storage.ensure_bucket)
        await asyncio.to_thread(model_storage.ensure_bucket)

        registry = await factory.build_registry(catalog)
        resources.push_async_callback(registry.close)

        scheduler = GenerationScheduler(
            session_factory=session_factory,
            registry=registry,
            catalog=catalog,
            settings=config,
            provider_limits=provider_limits,
            photo_storage=photo_storage,
            model_storage=model_storage,
        )

        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                loop.add_signal_handler(sig, scheduler.stop)
            except NotImplementedError:
                # На Windows Ctrl+C обработает asyncio.run().
                break
            resources.callback(loop.remove_signal_handler, sig)

        logger.info(
            "Воркер генерации запущен. Общий лимит: %s. "
            "Лимиты провайдеров: %s",
            config.GENERATION_MAX_CONCURRENT_JOBS,
            provider_limits,
        )

        try:
            await scheduler.run()
        finally:
            logger.info("Планировщик остановлен, закрываем подключения")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("Воркер остановлен пользователем")