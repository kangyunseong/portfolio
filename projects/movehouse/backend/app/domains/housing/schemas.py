"""매물 등록·수정·검색 요청과 목록·상세 응답."""

from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AwareDatetime, Field, HttpUrl, StringConstraints, model_validator

from app.core.schemas import ApiModel, HousingType, Money, Name


ListingStatus = Literal["unknown", "open", "closed"]  # 모집 상태: 미확인·모집 중·종료


SourceType = Literal[
    "real_listing", "verified_case", "demo_sample"
]  # 자료 유형: 실제 공고·검증 사례·가상 시연


class HousingCreate(ApiModel):
    # 매물 제목
    title: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)
    ] = Field(
        description="매물 제목",
    )
    # 매물 주소
    address: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)
    ] = Field(
        description="매물 주소",
    )
    region: Name = Field(description="검색에 사용할 지역명")  # 검색에 사용할 지역명
    housing_type: HousingType = Field(
        description="주택 유형; 예: studio"
    )  # 주택 유형; 예: studio
    deposit_won: Money | None = Field(
        default=None, description="보증금(원); null이면 미확인"
    )  # 보증금(원); null이면 미확인
    monthly_rent_won: Money | None = Field(
        default=None, description="월세(원); null이면 미확인"
    )  # 월세(원); null이면 미확인
    # 면적(m²); null이면 미확인
    area_sqm: Decimal | None = Field(
        default=None,
        gt=0,
        max_digits=10,
        decimal_places=2,
        allow_inf_nan=False,
        description="면적(m²); null이면 미확인",
    )
    # 모집 상태; 미확인 상태로 시작
    listing_status: ListingStatus = Field(
        default="unknown",
        description="모집 상태; 미확인 상태로 시작 (unknown: 미확인, open: 모집 중, closed: 종료)",
    )
    # 자료 유형; 실측 여부·접근성 판정과는 별개
    source_type: SourceType = Field(
        description="자료 유형; 실측 여부·접근성 판정과는 별개 (real_listing: 실제 공고, verified_case: 검증 사례, demo_sample: 가상 시연)",
    )
    # 자료 출처 이름
    source_name: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)
    ] = Field(
        description="자료 출처 이름",
    )
    # 자료 출처 HTTP/S URL; 없으면 null
    source_url: HttpUrl | None = Field(
        default=None,
        description="자료 출처 HTTP/S URL; 없으면 null",
    )
    # 자료 확인 시각; 시간대 포함, 미확인은 null
    source_checked_at: AwareDatetime | None = Field(
        default=None,
        description="자료 확인 시각; 시간대 포함, 미확인은 null",
    )
    is_published: bool = Field(
        default=False, description="공개 여부; 기본값은 비공개 초안"
    )  # 공개 여부; 기본값은 비공개 초안


class HousingUpdate(ApiModel):
    # 변경할 매물 제목; 명시적 null 불가
    title: (
        Annotated[
            str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)
        ]
        | None
    ) = Field(
        default=None,
        description="변경할 매물 제목; 명시적 null 불가",
    )
    # 변경할 주소; 명시적 null 불가
    address: (
        Annotated[
            str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)
        ]
        | None
    ) = Field(
        default=None,
        description="변경할 주소; 명시적 null 불가",
    )
    region: Name | None = Field(
        default=None, description="변경할 지역명; 명시적 null 불가"
    )  # 변경할 지역명; 명시적 null 불가
    # 변경할 주택 유형; 명시적 null 불가
    housing_type: HousingType | None = Field(
        default=None,
        description="변경할 주택 유형; 명시적 null 불가",
    )
    # 변경할 보증금(원); null로 미확인 처리 가능
    deposit_won: Money | None = Field(
        default=None,
        description="변경할 보증금(원); null로 미확인 처리 가능",
    )
    # 변경할 월세(원); null로 미확인 처리 가능
    monthly_rent_won: Money | None = Field(
        default=None,
        description="변경할 월세(원); null로 미확인 처리 가능",
    )
    # 변경할 면적(m²); null로 비우기 가능
    area_sqm: Decimal | None = Field(
        default=None,
        gt=0,
        max_digits=10,
        decimal_places=2,
        allow_inf_nan=False,
        description="변경할 면적(m²); null로 비우기 가능",
    )
    # 변경할 모집 상태; 명시적 null 불가
    listing_status: ListingStatus | None = Field(
        default=None,
        description="변경할 모집 상태; 명시적 null 불가 (unknown: 미확인, open: 모집 중, closed: 종료)",
    )
    # 변경할 자료 유형; 명시적 null 불가
    source_type: SourceType | None = Field(
        default=None,
        description="변경할 자료 유형; 명시적 null 불가 (real_listing: 실제 공고, verified_case: 검증 사례, demo_sample: 가상 시연)",
    )
    # 변경할 출처 이름; 명시적 null 불가
    source_name: (
        Annotated[
            str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)
        ]
        | None
    ) = Field(
        default=None,
        description="변경할 출처 이름; 명시적 null 불가",
    )
    # 변경할 출처 URL; null로 비우기 가능
    source_url: HttpUrl | None = Field(
        default=None,
        description="변경할 출처 URL; null로 비우기 가능",
    )
    # 변경할 자료 확인 시각; null로 비우기 가능
    source_checked_at: AwareDatetime | None = Field(
        default=None,
        description="변경할 자료 확인 시각; null로 비우기 가능",
    )
    is_published: bool | None = Field(
        default=None, description="변경할 공개 여부; 명시적 null 불가"
    )  # 변경할 공개 여부; 명시적 null 불가

    @model_validator(mode="after")
    def valid_patch(self):
        if not self.model_fields_set:
            raise ValueError("at least one field is required")
        nullable = {
            "deposit_won",
            "monthly_rent_won",
            "area_sqm",
            "source_url",
            "source_checked_at",
        }
        for name in self.model_fields_set - nullable:
            if getattr(self, name) is None:
                raise ValueError(f"{name} cannot be null")
        return self


class HousingRead(HousingCreate):
    id: UUID = Field(description="매물 식별자")  # 매물 식별자
    owner_id: UUID = Field(
        description="매물을 등록한 사용자 식별자"
    )  # 매물을 등록한 사용자 식별자
    created_at: datetime = Field(
        description="매물 생성 시각; 시간대 포함"
    )  # 매물 생성 시각; 시간대 포함
    updated_at: datetime = Field(
        description="마지막 수정 시각; 시간대 포함"
    )  # 마지막 수정 시각; 시간대 포함


class HousingPage(ApiModel):
    items: list[HousingRead] = Field(
        description="현재 페이지의 매물 목록"
    )  # 현재 페이지의 매물 목록
    total: int = Field(
        description="동일 검색 조건을 만족하는 전체 매물 수"
    )  # 동일 검색 조건을 만족하는 전체 매물 수
    page: int = Field(
        description="현재 페이지 번호; 1부터 시작"
    )  # 현재 페이지 번호; 1부터 시작
    size: int = Field(description="페이지당 최대 매물 수")  # 페이지당 최대 매물 수


class HousingSearch(ApiModel):
    region: Name | None = Field(
        default=None, description="일치 검색할 지역명; 미지정 시 지역 제한 없음"
    )  # 일치 검색할 지역명; 미지정 시 지역 제한 없음
    deposit_max_won: int | None = Field(
        default=None, ge=0, le=10**15, description="보증금 검색 상한(원)"
    )  # 보증금 검색 상한(원)
    monthly_rent_max_won: int | None = Field(
        default=None, ge=0, le=10**15, description="월세 검색 상한(원)"
    )  # 월세 검색 상한(원)
    housing_type: HousingType | None = Field(
        default=None, description="일치 검색할 주택 유형"
    )  # 일치 검색할 주택 유형
    # 검색할 모집 상태
    listing_status: ListingStatus | None = Field(
        default=None,
        description="검색할 모집 상태 (unknown: 미확인, open: 모집 중, closed: 종료)",
    )
    # 검색할 자료 유형
    source_type: SourceType | None = Field(
        default=None,
        description="검색할 자료 유형 (real_listing: 실제 공고, verified_case: 검증 사례, demo_sample: 가상 시연)",
    )
    page: int = Field(
        default=1, ge=1, le=100000, description="요청 페이지 번호; 1부터 시작"
    )  # 요청 페이지 번호; 1부터 시작
    size: int = Field(
        default=20, ge=1, le=100, description="페이지당 매물 수; 최대 100개"
    )  # 페이지당 매물 수; 최대 100개
