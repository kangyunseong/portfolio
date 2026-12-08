from typing import Annotated

from fastapi import Depends

from app.core.dependencies import SessionDependency

from .repository import HousingRepository
from .service import HousingService


def get_housing_service(session: SessionDependency) -> HousingService:
    return HousingService(HousingRepository(session))


HousingDependency = Annotated[HousingService, Depends(get_housing_service)]
