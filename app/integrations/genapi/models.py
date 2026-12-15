from dataclasses import dataclass

from app.schemas.enums.order import PhotoPosition
from app.services.generation.schemas import (
    GenerationModelConfig,
    GenerationModeConfig,
)


@dataclass(frozen=True)
class GenAPIModelConfig(GenerationModelConfig):
    """
    Описание модели генерации провайдера GenAPI.

    Расширяет общее описание модели параметрами,
    необходимыми для взаимодействия с GenAPI.

    Attributes:
        network: Идентификатор сети в GenAPI.
        api_model: Идентификатор модели,
            передаваемый в запросе к GenAPI.
    """

    network: str
    api_model: str



GENAPI_MODELS: tuple[GenAPIModelConfig, ...] = (
    GenAPIModelConfig(
        name="hunyuan-3d",
        title="Hunyuan 3D",
        provider_name="genapi",
        network="hunyuan-3d-multi-view",
        api_model="multi-view",
        modes=(
            GenerationModeConfig(
                name="multi_view",
                required_positions=(
                    PhotoPosition.FRONT,
                    PhotoPosition.BACK,
                    PhotoPosition.LEFT,
                ),
                textured_mesh_default=False,
            ),
        ),
    ),
)