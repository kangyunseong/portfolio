"""PostgreSQL 주택 매물 모델."""

from datetime import datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Numeric,
    String,
    Text,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class Housing(Base):
    __tablename__ = "housing"  # 주택 매물 테이블
    __table_args__ = (  # 가격·면적·상태 값의 DB 무결성 제약
        CheckConstraint(
            "deposit_won IS NULL OR deposit_won >= 0",
            name="housing_deposit_nonnegative",
        ),
        CheckConstraint(
            "monthly_rent_won IS NULL OR monthly_rent_won >= 0",
            name="housing_rent_nonnegative",
        ),
        CheckConstraint(
            "area_sqm IS NULL OR area_sqm > 0", name="housing_area_positive"
        ),
        CheckConstraint(
            "listing_status IN ('unknown', 'open', 'closed')",
            name="housing_listing_status",
        ),
        CheckConstraint(
            "source_type IN ('real_listing', 'verified_case', 'demo_sample')",
            name="housing_source_type",
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)  # 매물 식별자
    owner_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id"), index=True
    )  # 매물 등록자 FK
    title: Mapped[str] = mapped_column(String(200))  # 매물 제목
    address: Mapped[str] = mapped_column(String(500))  # 매물 주소
    region: Mapped[str] = mapped_column(String(100), index=True)  # 검색에 사용할 지역명
    housing_type: Mapped[str] = mapped_column(
        String(50), index=True
    )  # 주택 유형 문자열
    deposit_won: Mapped[int | None] = mapped_column(
        BigInteger
    )  # 보증금(원); 미확인은 null
    monthly_rent_won: Mapped[int | None] = mapped_column(
        BigInteger
    )  # 월세(원); 미확인은 null
    area_sqm: Mapped[Decimal | None] = mapped_column(
        Numeric(10, 2)
    )  # 면적(m²); 소수 둘째 자리, 미확인은 null
    listing_status: Mapped[str] = mapped_column(
        String(20), default="unknown"
    )  # 모집 상태; 기본 미확인
    source_type: Mapped[str] = mapped_column(
        String(30)
    )  # 자료 유형; 실측 여부·접근성 판정과 별개
    source_name: Mapped[str] = mapped_column(String(200))  # 자료 출처 이름
    source_url: Mapped[str | None] = mapped_column(Text)  # 자료 출처 URL; 없으면 null
    source_checked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )  # 자료 확인 시각; 미확인은 null
    is_published: Mapped[bool] = mapped_column(
        Boolean, default=False, index=True
    )  # 공개 여부; 기본 비공개 초안
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )  # 매물 생성 시각
    # 마지막 수정 시각
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
