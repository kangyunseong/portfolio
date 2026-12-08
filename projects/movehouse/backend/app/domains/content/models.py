"""매물별 자료와 첨부 메타데이터. 실제 파일은 서버 전용 디스크에 보관한다."""

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import BigInteger, CheckConstraint, DateTime, ForeignKey, String, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column
from app.core.database import Base


class HousingContent(Base):
    __tablename__ = "housing_content"  # 매물 부가자료
    __table_args__ = (
        CheckConstraint("revision > 0", name="content_revision_positive"),
    )
    housing_id: Mapped[UUID] = mapped_column(
        ForeignKey("housing.id", ondelete="CASCADE"), primary_key=True
    )  # 매물 FK
    revision: Mapped[int] = mapped_column(default=1)  # 부가자료 수정 버전
    data: Mapped[dict] = mapped_column(JSONB)  # 설명·위치·첨부 참조·접근성 근거
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )  # 수정 시각


class HousingSpatial(Base):
    __tablename__ = "housing_spatial"  # 매물별 고정 도면·초기 배치
    __table_args__ = (
        CheckConstraint("revision > 0", name="spatial_revision_positive"),
    )
    housing_id: Mapped[UUID] = mapped_column(
        ForeignKey("housing.id", ondelete="CASCADE"), primary_key=True
    )  # 매물 FK
    revision: Mapped[int] = mapped_column(default=1)  # 도면 문서 저장 버전
    data: Mapped[dict] = mapped_column(
        JSONB
    )  # 기존 cm 규격의 도면·초기 배치·실제/가상 구분
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )  # 수정 시각


class HousingAttachment(Base):
    __tablename__ = "housing_attachments"  # 서버 디스크 첨부 메타데이터
    __table_args__ = (
        CheckConstraint("size_bytes > 0", name="attachment_size_positive"),
    )
    id: Mapped[UUID] = mapped_column(
        primary_key=True, default=uuid4
    )  # 파일 식별자; 디스크 이름도 이 UUID만 사용
    housing_id: Mapped[UUID] = mapped_column(
        ForeignKey("housing.id", ondelete="CASCADE"), index=True
    )  # 소속 매물 FK
    kind: Mapped[str] = mapped_column(String(20))  # photo 또는 floorplan
    filename: Mapped[str] = mapped_column(
        String(255)
    )  # 표시용 원래 파일명; 경로로 사용하지 않음
    content_type: Mapped[str] = mapped_column(String(100))  # 검증한 MIME 형식
    size_bytes: Mapped[int] = mapped_column(BigInteger)  # 실제 파일 크기
    sha256: Mapped[str] = mapped_column(String(64))  # 파일 내용 해시
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )  # 업로드 시각
