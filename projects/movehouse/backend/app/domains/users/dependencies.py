from typing import Annotated

from fastapi import Depends

from app.core.dependencies import SessionDependency

from .repository import UserRepository
from .service import UserService


def get_user_service(session: SessionDependency) -> UserService:
    return UserService(UserRepository(session))


UserDependency = Annotated[UserService, Depends(get_user_service)]
