"""매물별 AI 도면 작업과 결과를 PostgreSQL에 영구 보관한다."""

from datetime import datetime
from uuid import UUID, uuid4
from sqlalchemy import DateTime, ForeignKey, String, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column
from app.core.database import Base


class HousingActivityAnalysis(Base):
    __tablename__ = "housing_activity_analyses"
    __table_args__ = (
        UniqueConstraint("housing_id", "request_id", name="activity_request_unique"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)  # 분석 ID
    housing_id: Mapped[UUID] = mapped_column(
        ForeignKey("housing.id", ondelete="CASCADE"), index=True
    )  # 소속 매물
    request_id: Mapped[UUID] = mapped_column()  # 중복 요청 방지
    source_file_id: Mapped[UUID] = mapped_column()  # 당시 첨부 ID
    source_sha256: Mapped[str] = mapped_column(String(64))  # 원본 버전
    data: Mapped[dict] = mapped_column(JSONB)  # 공간·상태·모델·출처
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )  # 시작 시각
