"""기본 API의 Swagger 태그와 HTTP 오류 설명."""

from .schemas import ApplicationError

API_TAGS = [
    {
        "name": "additional-info",
        "description": "등록자 추가정보 AI 정리와 기본정보 입력 도움. 입력 도움은 폼을 변경하지 않으며 실측·접근성 판정과 구분합니다.",
    },
    {
        "name": "auth",
        "description": "회원가입과 로그인·로그아웃. 로그인 토큰으로 본인 정보와 매물을 관리합니다.",
    },
    {
        "name": "users",
        "description": "인증한 사용자의 계정 정보, 주거 조건과 휠체어 이동 규격을 조회·저장합니다.",
    },
    {
        "name": "housing",
        "description": "공개 매물을 검색하고 본인이 등록한 매물과 비공개 초안을 관리합니다.",
    },
    {
        "name": "maps",
        "description": "매물 주소와 선택한 역 사이 도보 거리·시간·경로 조회. 휠체어 접근성 판정과 별개입니다.",
    },
    {
        "name": "content",
        "description": "매물 첨부·부가자료·구조화 도면을 저장하고 공개 권한과 수정 버전을 확인합니다.",
    },
    {
        "name": "workspace",
        "description": "본인의 북마크·배치·실내 분석 기록·보고서 스냅샷을 관리합니다.",
    },
]

ERROR_DESCRIPTIONS = {
    401: "인증 실패: 토큰이 없거나 만료·폐기되었거나 로그인 정보가 일치하지 않습니다.",
    403: "권한 없음: 해당 매물을 등록한 사용자만 수정·삭제할 수 있습니다.",
    404: "조회 대상 없음: 저장된 조건·매물이 없거나 비공개 매물에 접근할 수 없습니다.",
    409: "중복·수정 충돌: 같은 이메일이 이미 있거나 저장 버전이 다르거나 사용 중인 자료를 삭제하려고 했습니다.",
    413: "파일 크기 초과: 허용한 업로드 한도를 초과했습니다.",
    415: "미지원 형식: 허용한 MIME 형식의 파일 원문을 전달해야 합니다.",
    422: "입력 오류: 필수값·자료형·범위·출처 규칙이 맞지 않거나 지원하지 않는 필드를 전달했습니다.",
    503: "저장소 사용 불가: PostgreSQL 또는 파일 저장소의 설정·연결·저장 처리에 실패했습니다.",
}


def error_responses(*status_codes: int) -> dict:
    return {
        code: {"model": ApplicationError, "description": ERROR_DESCRIPTIONS[code]}
        for code in status_codes
    }
