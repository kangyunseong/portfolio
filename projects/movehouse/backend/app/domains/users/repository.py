from datetime import datetime

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .models import User


class DuplicateEmail(Exception):
    pass


class UserRepository:
    def __init__(self, session: Session):
        self.session = session

    def by_email(self, email: str) -> User | None:
        return self.session.scalar(select(User).where(User.email == email))

    def create(
        self,
        *,
        email: str,
        name: str,
        password_hash: str,
        consented_at: datetime,
        mobility_preferences: dict | None = None,
    ) -> User:
        user = User(
            email=email,
            name=name,
            password_hash=password_hash,
            consented_at=consented_at,
            mobility_preferences=mobility_preferences,
        )
        self.session.add(user)
        try:
            self.session.commit()
        except IntegrityError as error:
            self.session.rollback()
            if getattr(error.orig, "sqlstate", None) == "23505":
                raise DuplicateEmail from error
            raise
        self.session.refresh(user)
        return user

    def update(self, user: User, **values) -> User:
        for name, value in values.items():
            setattr(user, name, value)
        self.session.commit()
        self.session.refresh(user)
        return user
