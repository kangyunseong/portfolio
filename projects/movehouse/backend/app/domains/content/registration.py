"""등록 화면의 사실 입력. 미확인과 시연값을 그대로 보존한다."""

import json
from typing import Literal, Annotated
from pydantic import Field, StringConstraints, model_validator
from app.core.schemas import ApiModel
from app.activity.broker_api import BrokerListing

CmText = Annotated[str, StringConstraints(pattern=r"^(|[0-9]{1,4}(\.[0-9]{1,2})?)$")]


class CorridorMeasured(ApiModel):
    kind: Literal["cm"] = Field(description="실측 또는 등록자가 입력한 cm 값")
    width_cm: CmText = Field(description="복도 최소 폭 cm; 빈 값은 미확인")


class CorridorUnknown(ApiModel):
    kind: Literal["unknown"] = Field(description="폭 미측정")
    reference: Literal["single_person", "arms_span", "unsure", ""] = Field(
        default="", description="대략적인 생활 표현. cm로 자동 환산하지 않음"
    )


class RegistrationDetails(ApiModel):
    elevator: Literal["yes", "no", ""] = Field(
        default="", description="등록자 승강기 유무 응답; 빈 값은 미확인"
    )
    corridor_width: CorridorMeasured | CorridorUnknown | None = Field(
        default=None,
        description="복도 폭 cm 또는 미측정 생활 표현; 미확인을 수치로 바꾸지 않음",
    )
    entrance_door_width_cm: CmText = Field(
        default="", description="세대 출입문 폭 cm; 빈 값은 미확인"
    )
    threshold_presence: bool | None = Field(
        default=None, description="현관 문턱 유무; null은 미확인"
    )
    threshold_height_cm: CmText = Field(
        default="", description="현관 문턱 높이 cm; 빈 값은 미확인"
    )
    entrance_ramp_presence: bool | None = Field(
        default=None, description="입구 경사로 유무; null은 미확인"
    )
    entrance_steps_presence: bool | None = Field(
        default=None, description="입구 계단 유무; null은 미확인"
    )
    additional_ai: dict | None = Field(
        default=None,
        description="기존 추가 설명 분석 결과 스냅샷. 실측 사실로 승격하지 않음",
    )
    broker_snapshot: BrokerListing | None = Field(
        default=None, description="이전 LH 시연 이관용 원본. synthetic_demo 표시 보존"
    )

    @model_validator(mode="after")
    def bounded_metadata(self):
        if len(json.dumps(self.model_dump(), ensure_ascii=False)) > 100000:
            raise ValueError("등록 정보가 너무 큽니다.")
        return self
