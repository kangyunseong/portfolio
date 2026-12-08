from datetime import datetime
from uuid import UUID, uuid4
from sqlalchemy import CheckConstraint, DateTime, ForeignKey, String, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column
from app.core.database import Base


class Bookmark(Base):
    __tablename__ = "housing_bookmarks"  # 계정별 북마크
    owner_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )  # 사용자 FK
    housing_id: Mapped[UUID] = mapped_column(
        ForeignKey("housing.id", ondelete="CASCADE"), primary_key=True
    )  # 매물 FK
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )  # 저장 시각


class SavedLayout(Base):
    __tablename__ = "saved_layouts"  # 사용자·매물별 현재 저장 배치
    __table_args__ = (
        CheckConstraint(
            "revision > 0 AND spatial_revision > 0",
            name="saved_layout_revision_positive",
        ),
    )
    owner_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )  # 사용자 FK
    housing_id: Mapped[UUID] = mapped_column(
        ForeignKey("housing.id", ondelete="CASCADE"), primary_key=True
    )  # 매물 FK
    revision: Mapped[int] = mapped_column(default=1)  # 사용자 저장 버전
    spatial_revision: Mapped[int] = mapped_column()  # 기준 도면 문서 버전
    data: Mapped[dict] = mapped_column(JSONB)  # 기존 Layout 모델의 전체 배치
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )  # 수정 시각


class AnalysisRun(Base):
    __tablename__ = "analysis_runs"  # 서버에서 계산한 개인 분석·최적화 기록
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)  # 실행 ID
    owner_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )  # 사용자 FK
    housing_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("housing.id", ondelete="SET NULL"), index=True
    )  # 매물 삭제 후에도 당시 스냅샷 보존
    source_hash: Mapped[str] = mapped_column(
        String(64)
    )  # 계산에 사용한 원본 전체의 내용 해시
    source: Mapped[dict] = mapped_column(
        JSONB
    )  # 계산 당시 매물·도면·개인 조건·배치 스냅샷
    analysis: Mapped[dict] = mapped_column(JSONB)  # 기존 AnalysisResult 원문
    optimization: Mapped[dict | None] = mapped_column(
        JSONB
    )  # OptimizationResult 원문; 미실행은 null
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )  # 계산 완료 시각


class Report(Base):
    __tablename__ = "housing_reports"  # 계정별 불변 보고서 스냅샷과 별도 체크 기록
    __table_args__ = (CheckConstraint("revision > 0", name="report_revision_positive"),)
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)  # 보고서 ID
    owner_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )  # 사용자 FK
    housing_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("housing.id", ondelete="SET NULL"), index=True
    )  # 매물 삭제 후에도 당시 보고서 보존
    source_hash: Mapped[str] = mapped_column(String(64))  # 보고서 근거 원본 해시
    data: Mapped[dict] = mapped_column(
        JSONB
    )  # 생성 당시 자료·실내 결과·미검증 구간 스냅샷
    checks: Mapped[dict] = mapped_column(
        JSONB, default=dict
    )  # 확인 항목별 사용자 체크; 원본 결과와 별개
    revision: Mapped[int] = mapped_column(default=1)  # 체크 기록 동시 수정 방지 버전
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )  # 생성 시각
