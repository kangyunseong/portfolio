from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domains.users.models import User

from .models import AuthSession


class AuthRepository:
    def __init__(self, session: Session):
        self.session = session

    def create_session(
        self, token_hash: str, user_id: UUID, expires_at: datetime
    ) -> None:
        self.session.add(
            AuthSession(token_hash=token_hash, user_id=user_id, expires_at=expires_at)
        )
        self.session.commit()

    def authenticated_user(self, token_hash: str, now: datetime) -> User | None:
        return self.session.scalar(
            select(User)
            .join(AuthSession, AuthSession.user_id == User.id)
            .where(
                AuthSession.token_hash == token_hash,
                AuthSession.expires_at > now,
            )
        )

    def delete_session(self, token_hash: str) -> None:
        session = self.session.get(AuthSession, token_hash)
        if session is not None:
            self.session.delete(session)
            self.session.commit()
