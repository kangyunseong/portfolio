"""본인 계정·주거 조건·이동 규격 요청 및 응답."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import Field, field_validator, model_validator

from app.core.schemas import ApiModel, HousingType, Money, Name
from app.schemas import DataKind, Provenance, RoomType, UserProfile
from app.schemas.common import iter_provenance


class UserRead(ApiModel):
    id: UUID = Field(description="사용자 계정 식별자")  # 사용자 계정 식별자
    email: str = Field(description="정규화된 계정 이메일")  # 정규화된 계정 이메일
    name: str = Field(description="사용자 표시 이름")  # 사용자 표시 이름
    created_at: datetime = Field(
        description="계정 생성 시각; 시간대 포함"
    )  # 계정 생성 시각; 시간대 포함
    mobility_preferences: "SignupMobilityPreferences | None" = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description="가입·프로필 화면에서 저장한 선택 이동 조건; 미저장 시 응답에서 생략. 분석용 실측 규격과 별개",
    )  # 선택 이동 조건; 미저장 시 기존 응답 형태 유지


class SignupMobilityPreferences(ApiModel):
    aid_type: Literal["wheelchair", "walking_aid", "none"] = Field(
        description="이동기기: wheelchair=휠체어, walking_aid=보행보조기, none=사용 안 함"
    )  # 이동기기 종류
    walking_aid_subtype: Literal["walker", "crutches", "cane", "other"] | None = Field(
        default=None, description="보행보조기 세부 종류; walking_aid일 때만 필수"
    )  # 보행보조기 세부 종류
    width_cm: float | None = Field(
        default=None,
        gt=0,
        le=1000,
        allow_inf_nan=False,
        description="휠체어 전체 폭(cm); 미확인은 null",
    )  # 전체 폭; 미확인은 null
    length_cm: float | None = Field(
        default=None,
        gt=0,
        le=1000,
        allow_inf_nan=False,
        description="발판 포함 휠체어 전체 길이(cm); 미확인은 null",
    )  # 전체 길이
    height_cm: float | None = Field(
        default=None,
        gt=0,
        le=1000,
        allow_inf_nan=False,
        description="휠체어 높이(cm); 미확인은 null. 기존 실내 분석에는 자동 사용하지 않음",
    )  # 기기 높이
    width_cm_source: Literal["reference", "user_provided", "unknown"] = Field(
        default="unknown",
        description="폭의 입력 근거: 참고 규격·사용자 입력·미확인. 실측 인증을 뜻하지 않음",
    )  # 폭 입력 근거
    length_cm_source: Literal["reference", "user_provided", "unknown"] = Field(
        default="unknown", description="길이의 입력 근거: 참고 규격·사용자 입력·미확인"
    )  # 길이 입력 근거
    height_cm_source: Literal["reference", "user_provided", "unknown"] = Field(
        default="unknown", description="높이의 입력 근거: 참고 규격·사용자 입력·미확인"
    )  # 높이 입력 근거

    @model_validator(mode="after")
    def consistent_values(self):
        if (self.aid_type == "walking_aid") != (self.walking_aid_subtype is not None):
            raise ValueError("walking_aid_subtype is required only for walking_aid")
        for field in ("width_cm", "length_cm", "height_cm"):
            value, source = getattr(self, field), getattr(self, field + "_source")
            if (value is None) != (source == "unknown"):
                raise ValueError(f"{field} and its source must agree")
            if self.aid_type != "wheelchair" and value is not None:
                raise ValueError("wheelchair dimensions require aid_type wheelchair")
        return self


UserRead.model_rebuild()


class UserUpdate(ApiModel):
    name: Name = Field(description="변경할 사용자 표시 이름")  # 변경할 사용자 표시 이름


class HousingPreferences(ApiModel):
    required_accessibility_conditions: list[
        Literal[
            "subway_step_free",
            "building_step_free",
            "floor_reachable",
            "common_area_access",
            "entrance_access",
        ]
    ] = Field(
        default_factory=list,
        max_length=5,
        exclude_if=lambda value: not value,
        description="사용자가 선택한 필수 조건: subway_step_free=지하철 무단차, building_step_free=건물 무단차, floor_reachable=해당 층 이동, common_area_access=공용부 통행, entrance_access=현관 접근. 선택 사실만 저장하며 충족 판정 아님. 비어 있으면 기존 응답 호환을 위해 생략",
    )  # 선택 필수 조건; 판정 기준과 분리
    regions: list[Name] = Field(
        min_length=1, max_length=20, description="희망 지역 목록; 중복 불가"
    )  # 희망 지역 목록; 중복 불가
    deposit_max_won: Money | None = Field(
        default=None, description="보증금 상한(원); null이면 미설정"
    )  # 보증금 상한(원); null이면 미설정
    # 월세 상한(원); null이면 미설정
    monthly_rent_max_won: Money | None = Field(
        default=None,
        description="월세 상한(원); null이면 미설정",
    )
    # 희망 주택 유형 목록
    housing_types: list[HousingType] = Field(
        default_factory=list,
        max_length=20,
        description="희망 주택 유형 목록",
    )
    # 필요한 생활 공간 유형; 기존 공간 enum 사용
    required_rooms: list[RoomType] = Field(
        default_factory=list,
        description="필요한 생활 공간 유형; 기존 공간 enum 사용",
    )

    @field_validator(
        "regions",
        "housing_types",
        "required_rooms",
        "required_accessibility_conditions",
    )
    @classmethod
    def no_duplicates(cls, values):
        if len(set(values)) != len(values):
            raise ValueError("duplicate values are not allowed")
        return values


class MobilityProfile(ApiModel):
    data_kind: DataKind = Field(
        description="실제(real) 또는 가상(synthetic) 데이터 구분"
    )  # 실제(real) 또는 가상(synthetic) 데이터 구분
    user_profile: UserProfile = Field(
        description="기존 cm 규격의 휠체어 치수·출처·필수 공간 정보"
    )  # 기존 cm 규격의 휠체어 치수·출처·필수 공간 정보

    @model_validator(mode="after")
    def consistent_provenance(self):
        sources = set(iter_provenance(self.user_profile))
        if self.data_kind == DataKind.real and Provenance.synthetic in sources:
            raise ValueError("real data cannot contain synthetic values")
        if self.data_kind == DataKind.synthetic and Provenance.measured in sources:
            raise ValueError("synthetic data cannot contain measured values")
        return self
