"""기본 API 도메인에서 공유하는 요청·응답 기반 타입."""

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints


Name = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)
]  # 앞뒤 공백을 제거한 이름·지역 문자열


Money = Annotated[
    int, Field(strict=True, ge=0, le=10**15)
]  # 원 단위의 음수가 아닌 정수 금액


HousingType = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=50)
]  # 주택 유형 문자열


class ApiModel(BaseModel):
    model_config = ConfigDict(
        extra="forbid", from_attributes=True
    )  # 미지원 필드를 거부하고 ORM 속성 읽기 허용


class ApplicationError(ApiModel):
    code: str = Field(
        description="클라이언트가 구분할 오류 코드"
    )  # 클라이언트가 구분할 오류 코드
    message: str = Field(
        description="사용자에게 전달할 오류 설명"
    )  # 사용자에게 전달할 오류 설명
    details: list[dict] = Field(
        default_factory=list, description="오류 위치 등 추가 정보"
    )  # 오류 위치 등 추가 정보
