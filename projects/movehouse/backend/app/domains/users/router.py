from fastapi import APIRouter

from app.core.openapi import error_responses
from app.domains.auth.dependencies import CurrentUser

from .dependencies import UserDependency
from .schemas import (
    HousingPreferences,
    SignupMobilityPreferences,
    MobilityProfile,
    UserRead,
    UserUpdate,
)

router = APIRouter()


@router.get(
    "/users/me/mobility-preferences",
    response_model=SignupMobilityPreferences,
    tags=["users"],
    summary="내 선택 이동 조건 조회",
    response_description="가입 또는 프로필 화면에서 저장한 본인의 선택 이동 조건과 입력 근거.",
    responses=error_responses(401, 404, 503),
)
def get_mobility_preferences(user: CurrentUser, service: UserDependency):
    """Bearer 인증으로 본인의 가입 화면 이동 조건을 조회합니다.

    보조기기 종류와 선택 치수·입력 근거를 반환합니다. 기존 분석용 이동 규격과 별도로 보관하며
    참고 규격이나 사용자 입력을 실측값으로 변환하지 않습니다. 미저장은 404, 인증 실패는 401입니다.
    """
    return service.mobility_preferences(user)


@router.put(
    "/users/me/mobility-preferences",
    response_model=SignupMobilityPreferences,
    tags=["users"],
    summary="내 선택 이동 조건 저장",
    response_description="전체 교체하여 저장한 본인의 선택 이동 조건.",
    responses=error_responses(401, 422, 503),
)
def put_mobility_preferences(
    request: SignupMobilityPreferences, user: CurrentUser, service: UserDependency
):
    """Bearer 인증으로 본인의 선택 이동 조건을 생성하거나 전체 교체합니다.

    휠체어 치수는 양수 cm 또는 null이며 치수별 입력 근거를 함께 전달합니다.
    보행보조기일 때만 세부 종류를 받습니다. 기존 UserProfile·분석 결과는 변경하지 않습니다.
    인증 실패는 401, 기기 종류·치수·근거가 모순되면 422를 반환합니다.
    """
    return service.save_mobility_preferences(user, request)


@router.get(
    "/users/me",
    response_model=UserRead,
    tags=["users"],
    summary="내 계정 조회",
    response_description="인증한 계정의 ID·이메일·이름·생성 시각과 저장한 선택 이동 조건.",
    responses=error_responses(401, 503),
)
def me(user: CurrentUser):
    """Bearer 토큰으로 인증한 본인 계정을 조회합니다.

    사용자 ID를 별도로 입력하지 않으며 다른 사용자의 계정은 조회할 수 없습니다.
    비밀번호·해시는 응답하지 않습니다. 토큰이 없거나 유효하지 않으면 401을 반환합니다.
    선택 이동 조건을 저장한 계정에는 mobility_preferences를 함께 반환하며, 미저장 시 해당 필드는 생략합니다.
    """
    return user


@router.patch(
    "/users/me",
    response_model=UserRead,
    tags=["users"],
    summary="내 이름 수정",
    response_description="이름을 수정한 본인 계정 정보와 기존 선택 이동 조건.",
    responses=error_responses(401, 422, 503),
)
def update_me(request: UserUpdate, user: CurrentUser, service: UserDependency):
    """Bearer 인증 후 본인의 표시 이름을 수정합니다.

    이름은 앞뒤 공백을 제거한 1~100자 문자열입니다. 이메일·비밀번호·사용자 ID는 이 API로 바꿀 수 없습니다.
    빈 이름이나 지원하지 않는 필드는 422를 반환합니다.
    기존 선택 이동 조건이 있으면 함께 반환하며, 이동 조건 수정은 별도 mobility-preferences API를 사용합니다.
    """
    return service.update(user, request)


@router.get(
    "/users/me/housing-preferences",
    response_model=HousingPreferences,
    tags=["users"],
    summary="내 주거 조건 조회",
    response_description="본인이 저장한 희망 지역·예산·주택형·필수 공간 조건.",
    responses=error_responses(401, 404, 503),
)
def preferences(user: CurrentUser, service: UserDependency):
    """Bearer 인증 후 본인이 저장한 주거 조건을 조회합니다.

    아직 조건을 저장하지 않았으면 빈 조건을 생성하지 않고 404를 반환합니다.
    반환한 조건은 주택 검색의 입력이며 접근성 충족 판정이 아닙니다.
    선택 필수 조건이 있으면 required_accessibility_conditions로 반환하며, 실제 판정·추천 정렬은 별도 검증 모듈 연동 후 제공합니다.
    """
    return service.preferences(user)


@router.put(
    "/users/me/housing-preferences",
    response_model=HousingPreferences,
    tags=["users"],
    summary="내 주거 조건 저장",
    response_description="전체 교체하여 저장한 본인 주거 조건.",
    responses=error_responses(401, 422, 503),
)
def save_preferences(
    request: HousingPreferences, user: CurrentUser, service: UserDependency
):
    """Bearer 인증 후 주거 조건을 생성하거나 기존 조건 전체를 교체합니다.

    희망 지역은 중복 없이 1~20개를 입력합니다. 보증금·월세 상한은 원 단위 정수이며 null이면 미설정입니다.
    생략한 선택 필드는 기본값으로 교체됩니다. 조건 변경만으로 기존 분석 결과가 다시 검증되지는 않습니다.
    범위 오류·중복 값·지원하지 않는 필드는 422를 반환합니다.
    required_accessibility_conditions는 지하철·건물·해당 층·공용부·현관의 선택 사실만 저장합니다.
    이 API는 선택한 조건의 충족 여부를 판정하거나 추천 목록을 재정렬하지 않습니다.
    """
    return service.save_preferences(user, request)


@router.get(
    "/users/me/mobility",
    response_model=MobilityProfile,
    tags=["users"],
    summary="내 이동 규격 조회",
    response_description="실제/가상 구분과 기존 UserProfile 규격으로 저장한 본인 이동 조건.",
    responses=error_responses(401, 404, 503),
)
def mobility(user: CurrentUser, service: UserDependency):
    """Bearer 인증 후 본인의 휠체어 규격·치수 출처·필수 공간 정보를 조회합니다.

    치수 단위는 cm이며 미확인 값은 null로 유지합니다. 아직 저장하지 않았으면 404를 반환합니다.
    이 응답은 사용자 입력 정보이며 매물의 접근성 분석 결과가 아닙니다.
    """
    return service.mobility(user)


@router.put(
    "/users/me/mobility",
    response_model=MobilityProfile,
    tags=["users"],
    summary="내 이동 규격 저장",
    response_description="본인 계정 ID에 연결하여 전체 교체한 이동 규격과 치수 출처.",
    responses=error_responses(401, 422, 503),
)
def save_mobility(request: MobilityProfile, user: CurrentUser, service: UserDependency):
    """Bearer 인증 후 data_kind와 기존 UserProfile 구조로 이동 규격을 생성하거나 전체 교체합니다.

    휠체어 폭·전체 길이는 양수 cm 값과 출처가 필요합니다. 미확인 회전 지름 등은 null로 입력합니다.
    real 데이터에 synthetic 출처를 넣거나 synthetic 데이터에 measured 출처를 넣으면 422입니다.
    user_profile.id는 요청값과 관계없이 본인 계정 UUID로 저장하며, 분석 결과를 자동 갱신하지 않습니다.
    """
    return service.save_mobility(user, request)
