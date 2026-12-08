from fastapi import APIRouter

from app.core.openapi import error_responses
from app.domains.users.schemas import UserRead

from .dependencies import AuthDependency, Credentials
from .schemas import Login, Signup, TokenRead
from .service import unauthorized

router = APIRouter()


@router.post(
    "/auth/signup",
    status_code=201,
    response_model=UserRead,
    tags=["auth"],
    summary="회원가입",
    response_description="생성한 계정 정보와 입력한 선택 이동 조건. 비밀번호와 해시는 포함하지 않습니다.",
    responses=error_responses(409, 422, 503),
)
def signup(request: Signup, service: AuthDependency):
    """이메일·이름·비밀번호와 필수 동의를 받아 계정을 생성합니다. 인증은 필요하지 않습니다.

    이메일은 소문자로 정규화하며, 같은 이메일이 있으면 409를 반환합니다.
    비밀번호는 8~128자이며 서비스 이용약관과 개인정보 처리 동의는 모두 true여야 합니다.
    mobility_preferences를 입력하면 계정 생성과 같은 트랜잭션으로 저장합니다.
    생략하면 기존 계정 생성 응답 형태를 유지합니다. 선택 이동 조건은 분석용 실측 프로필과 별개입니다.
    가입 후 `/api/auth/login`으로 로그인해야 본인 정보·매물 관리 API를 사용할 수 있습니다.
    """
    return service.signup(request)


@router.post(
    "/auth/login",
    response_model=TokenRead,
    tags=["auth"],
    summary="로그인",
    response_description="Bearer 인증에 사용할 access_token, 토큰 유형과 만료 시각.",
    responses=error_responses(401, 422, 503),
)
def login(request: Login, service: AuthDependency):
    """이메일과 비밀번호를 확인하고 24시간 동안 유효한 세션 토큰을 발급합니다.

    사전 인증은 필요하지 않습니다. 이후 요청에는 `Authorization: Bearer <access_token>`을 전달합니다.
    Swagger에서는 상단 Authorize에 access_token만 입력합니다.
    계정이 없거나 비밀번호가 일치하지 않으면 같은 401 응답을 반환합니다.
    """
    return service.login(request)


@router.post(
    "/auth/logout",
    status_code=204,
    tags=["auth"],
    summary="로그아웃",
    response_description="현재 로그인 세션 폐기 완료. 응답 본문은 없습니다.",
    responses=error_responses(401, 503),
)
def logout(credentials: Credentials, service: AuthDependency):
    """Bearer 토큰으로 인증한 현재 세션을 폐기합니다.

    다른 기기나 별도 로그인으로 발급한 세션은 유지됩니다.
    토큰이 없거나 이미 만료·폐기된 경우 401을 반환합니다. 성공하면 본문 없이 204를 반환합니다.
    """
    if credentials is None:
        raise unauthorized()
    service.logout(credentials.credentials)
