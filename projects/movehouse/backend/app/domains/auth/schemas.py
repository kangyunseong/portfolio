"""가입·로그인 요청과 세션 토큰 응답."""

from datetime import datetime
from typing import Literal

from pydantic import EmailStr, Field, SecretStr, field_validator

from app.core.schemas import ApiModel, Name
from app.domains.users.schemas import SignupMobilityPreferences


class Signup(ApiModel):
    mobility_preferences: SignupMobilityPreferences | None = Field(
        default=None,
        description="선택 이동 조건; 계정 생성과 함께 저장. 생략하면 미저장. 분석용 UserProfile로 자동 변환하지 않음",
    )  # 가입 시 선택 이동 조건
    email: EmailStr = Field(
        description="계정 이메일; 검증 후 소문자로 정규화"
    )  # 계정 이메일; 검증 후 소문자로 정규화
    name: Name = Field(
        description="계정에 표시할 사용자 이름"
    )  # 계정에 표시할 사용자 이름
    # 가입 비밀번호; 응답에는 노출하지 않음
    password: SecretStr = Field(
        min_length=8,
        max_length=128,
        description="가입 비밀번호; 응답에는 노출하지 않음",
    )
    terms_accepted: Literal[True] = Field(
        description="서비스 이용약관 동의 여부; true 필수"
    )  # 서비스 이용약관 동의 여부; true 필수
    privacy_accepted: Literal[True] = Field(
        description="개인정보 처리 동의 여부; true 필수"
    )  # 개인정보 처리 동의 여부; true 필수

    @field_validator("email")
    @classmethod
    def normalized_email(cls, email):
        return str(email).casefold()


class Login(ApiModel):
    email: EmailStr = Field(
        description="로그인 이메일; 검증 후 소문자로 정규화"
    )  # 로그인 이메일; 검증 후 소문자로 정규화
    password: SecretStr = Field(
        min_length=1, max_length=128, description="검증할 로그인 비밀번호"
    )  # 검증할 로그인 비밀번호

    @field_validator("email")
    @classmethod
    def normalized_email(cls, email):
        return str(email).casefold()


class TokenRead(ApiModel):
    access_token: str = Field(
        description="로그인 시 한 번 반환하는 원문 세션 토큰"
    )  # 로그인 시 한 번 반환하는 원문 세션 토큰
    # Authorization 헤더의 인증 방식
    token_type: Literal["bearer"] = Field(
        default="bearer",
        description="Authorization 헤더의 인증 방식",
    )
    expires_at: datetime = Field(
        description="토큰 만료 시각; 시간대 포함"
    )  # 토큰 만료 시각; 시간대 포함
