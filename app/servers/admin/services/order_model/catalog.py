"""Каталог моделей генерации, доступных в Admin API."""

from app.servers.admin.config import config
from app.services.generation.factory import GenerationFactory


catalog = GenerationFactory(config).build_catalog()