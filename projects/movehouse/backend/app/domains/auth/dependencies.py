from typing import Annotated

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.dependencies import SessionDependency
from app.domains.users.models import User
from app.domains.users.repository import UserRepository

from .repository import AuthRepository
from .service import AuthService, unauthorized


bearer = HTTPBearer(
    auto_error=False,
    description="POST /api/auth/login 응답의 access_token을 입력합니다. 토큰은 24시간 뒤 만료되며 로그아웃하면 폐기됩니다.",
)


Credentials = Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]


def get_auth_service(session: SessionDependency) -> AuthService:
    return AuthService(UserRepository(session), AuthRepository(session))


AuthDependency = Annotated[AuthService, Depends(get_auth_service)]


def current_user(credentials: Credentials, service: AuthDependency) -> User:
    if credentials is None:
        raise unauthorized()
    return service.authenticate(credentials.credentials)


def optional_user(credentials: Credentials, service: AuthDependency) -> User | None:
    return (
        None if credentials is None else service.authenticate(credentials.credentials)
    )


CurrentUser = Annotated[User, Depends(current_user)]


OptionalUser = Annotated[User | None, Depends(optional_user)]
