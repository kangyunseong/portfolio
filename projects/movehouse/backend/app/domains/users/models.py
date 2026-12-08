"""PostgreSQL 사용자 계정 모델."""

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import DateTime, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class User(Base):
    __tablename__ = "users"  # 사용자 계정 테이블

    id: Mapped[UUID] = mapped_column(
        primary_key=True, default=uuid4
    )  # 사용자 계정 식별자
    email: Mapped[str] = mapped_column(
        String(320), unique=True
    )  # 소문자로 정규화한 고유 이메일
    name: Mapped[str] = mapped_column(String(100))  # 사용자 표시 이름
    password_hash: Mapped[str] = mapped_column(
        Text
    )  # Argon2id 비밀번호 해시; 원문 저장 금지
    consented_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True)
    )  # 가입 필수 동의 접수 시각
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )  # 계정 생성 시각
    housing_preferences: Mapped[dict | None] = mapped_column(
        JSONB
    )  # 주거 조건 JSON; 미저장 시 null
    mobility: Mapped[dict | None] = mapped_column(
        JSONB
    )  # 이동 규격·치수 출처 JSON; 미저장 시 null
    mobility_preferences: Mapped[dict | None] = mapped_column(
        JSONB
    )  # 가입 화면의 선택 이동 조건; 분석 규격과 별개
