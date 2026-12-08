import hashlib
import secrets
from datetime import datetime, timedelta, timezone

from pwdlib import PasswordHash

from app.core.errors import ServiceError
from app.domains.users.models import User
from app.domains.users.repository import DuplicateEmail, UserRepository

from .repository import AuthRepository
from .schemas import Login, Signup, TokenRead

PASSWORD_HASH = PasswordHash.recommended()
DUMMY_HASH = PASSWORD_HASH.hash(secrets.token_urlsafe(32))
SESSION_LIFETIME = timedelta(hours=24)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def unauthorized() -> ServiceError:
    return ServiceError(
        401, "authentication_required", "A valid bearer token is required."
    )


class AuthService:
    def __init__(self, users: UserRepository, sessions: AuthRepository):
        self.users = users
        self.sessions = sessions

    def signup(self, request: Signup) -> User:
        try:
            return self.users.create(
                email=str(request.email),
                name=request.name,
                password_hash=PASSWORD_HASH.hash(request.password.get_secret_value()),
                consented_at=datetime.now(timezone.utc),
                mobility_preferences=request.mobility_preferences.model_dump(
                    mode="json"
                )
                if request.mobility_preferences
                else None,
            )
        except DuplicateEmail as error:
            raise ServiceError(
                409, "email_already_registered", "This email is already registered."
            ) from error

    def login(self, request: Login) -> TokenRead:
        user = self.users.by_email(str(request.email))
        matches = PASSWORD_HASH.verify(
            request.password.get_secret_value(),
            user.password_hash if user else DUMMY_HASH,
        )
        if user is None or not matches:
            raise ServiceError(
                401, "invalid_credentials", "Email or password is incorrect."
            )
        token = secrets.token_urlsafe(32)
        expires_at = datetime.now(timezone.utc) + SESSION_LIFETIME
        self.sessions.create_session(token_hash(token), user.id, expires_at)
        return TokenRead(access_token=token, expires_at=expires_at)

    def authenticate(self, token: str) -> User:
        # Generated tokens are always 43 URL-safe characters. Bound invalid header work.
        if len(token) != 43:
            raise unauthorized()
        user = self.sessions.authenticated_user(
            token_hash(token), datetime.now(timezone.utc)
        )
        if user is None:
            raise unauthorized()
        return user

    def logout(self, token: str) -> None:
        self.authenticate(token)
        self.sessions.delete_session(token_hash(token))
