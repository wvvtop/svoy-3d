from fastapi import APIRouter
from . import create, get

model_router = APIRouter(tags=["Генерация 3D-моделей"])

model_router.include_router(create.router)
model_router.include_router(get.router)
