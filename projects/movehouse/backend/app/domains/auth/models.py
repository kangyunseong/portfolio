"""PostgreSQL 로그인 세션 모델."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import DateTime, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class AuthSession(Base):
    __tablename__ = "auth_sessions"  # 로그인 세션 테이블

    token_hash: Mapped[str] = mapped_column(
        String(64), primary_key=True
    )  # 세션 토큰의 SHA-256 해시; 원문 저장 금지
    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )  # 로그인한 사용자 FK
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), index=True
    )  # 세션 만료 시각; 시간대 포함
