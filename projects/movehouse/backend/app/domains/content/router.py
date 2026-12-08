from typing import Annotated, Literal
from uuid import UUID
from fastapi import APIRouter, Path, Query, Request
from fastapi.responses import FileResponse
from app.core.errors import ServiceError
from app.core.openapi import error_responses
from app.domains.auth.dependencies import CurrentUser, OptionalUser
from .dependencies import ContentDependency
from .files import file_path
from .schemas import (
    AttachmentRead,
    ContentRead,
    ContentWrite,
    SpatialRead,
    SpatialWrite,
)

router = APIRouter(tags=["content"], responses=error_responses(422))
HousingId = Annotated[UUID, Path(description="자료를 조회·저장할 매물 UUID")]
FileId = Annotated[UUID, Path(description="이 매물에 업로드한 첨부 파일 UUID")]


@router.get(
    "/housing/{housing_id}/content",
    response_model=ContentRead,
    summary="매물 부가자료 조회",
    response_description="첨부 참조·추가 설명·구간별 근거와 자료 버전. 상세주소는 소유자에게만 반환.",
    responses=error_responses(401, 404, 503),
)
def content(housing_id: HousingId, user: OptionalUser, service: ContentDependency):
    """공개 매물의 부가자료를 조회하거나 Bearer 인증으로 본인 초안을 조회합니다.

    추가 설명·승강기 존재·WGS84 위치·첨부 순서·구간별 확보 자료를 반환합니다.
    비소유자에게 세부 동·호수를 공개하지 않습니다. 자료 저장은 접근성 판정이 아닙니다.
    매물·자료가 없거나 비공개이면 404, 전달한 인증이 유효하지 않으면 401입니다.
    """
    return service.content(housing_id, user)


@router.put(
    "/housing/{housing_id}/content",
    response_model=ContentRead,
    summary="내 매물 부가자료 저장",
    response_description="전체 교체한 매물 자료와 증가한 수정 버전.",
    responses=error_responses(401, 403, 404, 409, 422, 503),
)
def put_content(
    housing_id: HousingId,
    request: ContentWrite,
    user: CurrentUser,
    service: ContentDependency,
):
    """Bearer 인증한 매물 소유자가 부가자료 전체를 저장합니다.

    최초 expected_revision은 0이고 이후에는 조회한 revision을 전달합니다. 같은 매물의 첨부 ID만
    연결할 수 있으며 자료·치수의 근거와 미확인 값을 보존합니다. 개인별 판정은 계산하지 않습니다.
    타인 매물은 403, 버전 충돌은 409, 잘못된 파일 참조·근거는 422입니다.
    """
    return service.save_content(housing_id, user, request)


@router.get(
    "/housing/{housing_id}/spatial",
    response_model=SpatialRead,
    summary="매물 구조화 도면 조회",
    response_description="기존 cm 규격의 도면·초기 배치와 저장 버전.",
    responses=error_responses(401, 404, 503),
)
def spatial(housing_id: HousingId, user: OptionalUser, service: ContentDependency):
    """공개 매물 또는 Bearer 인증한 본인 초안의 구조화 도면을 조회합니다.

    사진/PDF 파일과 별개인 고정 도면·초기 가구 배치·실제/가상 구분을 반환합니다.
    사용자 프로필은 포함하지 않으며 도면이나 접근할 매물이 없으면 404입니다.
    """
    return service.spatial(housing_id, user)


@router.put(
    "/housing/{housing_id}/spatial",
    response_model=SpatialRead,
    summary="내 매물 구조화 도면 저장",
    response_description="저장한 고정 도면·초기 배치와 새 문서 버전.",
    responses=error_responses(401, 403, 404, 409, 422, 503),
)
def put_spatial(
    housing_id: HousingId,
    request: SpatialWrite,
    user: CurrentUser,
    service: ContentDependency,
):
    """Bearer 인증한 매물 소유자가 수동 검수 또는 AI/Vision 결과 도면을 저장합니다.

    기존 좌상단 원점·cm 좌표·실제/가상 출처 규칙을 유지합니다. 최초 문서 버전은 0을 보내며
    이후 수정은 문서 버전과 변경한 도면/배치의 revision을 모두 확인합니다.
    버전 충돌은 409, 도면·배치 ID/출처/범위 모순은 422입니다. AI를 호출하지 않습니다.
    """
    return service.save_spatial(housing_id, user, request)


@router.get(
    "/housing/{housing_id}/attachments",
    response_model=list[AttachmentRead],
    summary="매물 첨부 목록 조회",
    response_description="매물 첨부 파일의 ID·분류·이름·형식·크기·해시 목록.",
    responses=error_responses(401, 404, 503),
)
def attachments(housing_id: HousingId, user: OptionalUser, service: ContentDependency):
    """공개 매물 또는 Bearer 인증한 본인 초안의 첨부 메타데이터를 조회합니다.

    서버 디스크 경로는 반환하지 않습니다. 파일이 없으면 빈 목록이며
    비공개 타인 매물 또는 없는 매물은 404입니다. 파일 업로드 자체는 AI 분석 완료가 아닙니다.
    """
    return service.attachments(housing_id, user)


@router.post(
    "/housing/{housing_id}/attachments",
    status_code=201,
    response_model=AttachmentRead,
    summary="내 매물 파일 업로드",
    response_description="서버 디스크에 저장한 첨부 메타데이터. 반환 ID로 부가자료에 연결합니다.",
    responses=error_responses(401, 403, 404, 413, 415, 422, 503),
    openapi_extra={
        "requestBody": {
            "required": True,
            "description": "파일 원문 바이트. multipart가 아닌 단일 바이너리이며 10MiB 이하입니다.",
            "content": {
                mime: {
                    "schema": {
                        "type": "string",
                        "format": "binary",
                        "description": "선택 MIME 형식과 일치하는 파일 원문",
                    }
                }
                for mime in ("image/jpeg", "image/png", "image/webp", "application/pdf")
            },
        }
    },
)
async def upload(
    housing_id: HousingId,
    request: Request,
    user: CurrentUser,
    service: ContentDependency,
    kind: Annotated[
        Literal["photo", "floorplan"],
        Query(description="photo=실내 사진, floorplan=평면도. PDF는 floorplan만 허용"),
    ],
    filename: Annotated[
        str,
        Query(
            min_length=1,
            max_length=255,
            pattern=r"^[^/\\\x00-\x1f\x7f]+$",
            description="표시용 원래 파일명; 경로 구분자·제어문자 금지. 서버 저장 이름으로는 사용하지 않음",
        ),
    ],
):
    """Bearer 인증한 매물 소유자가 사진 또는 평면도 원문을 업로드합니다.

    Content-Type은 JPEG·PNG·WebP 이미지 또는 평면도 PDF로 지정합니다. 파일은 최대 10MiB이며
    MIME별 시작/끝 서명을 검사합니다. 바이너리 내용을 스트리밍으로 제한하여 서버 전용 디스크에 보관합니다.
    원래 파일명으로 경로를 만들지 않습니다. 타인 매물은 403, 크기 초과는 413,
    미지원 형식은 415, 빈 파일·서명 불일치는 422, 저장소 장애는 503입니다.
    """
    try:
        return await service.upload(housing_id, user, request, kind, filename)
    except OSError:
        raise ServiceError(
            503, "storage_unavailable", "파일 저장소를 사용할 수 없습니다."
        ) from None


@router.get(
    "/housing/{housing_id}/attachments/{file_id}",
    summary="매물 첨부 다운로드",
    response_class=FileResponse,
    response_description="권한 확인 후 읽은 파일 원문; PDF는 다운로드로 제공하며 응답을 캐시하지 않습니다.",
    responses=error_responses(401, 404, 503),
)
def download(
    housing_id: HousingId,
    file_id: FileId,
    user: OptionalUser,
    service: ContentDependency,
):
    """공개 매물 첨부 또는 Bearer 인증한 본인 초안의 첨부를 조회합니다.

    매물 공개 권한을 매 요청 확인합니다. 파일 UUID는 해당 매물 소속이어야 하며
    파일 경로나 다른 매물의 파일을 직접 지정할 수 없습니다. 파일·매물 미존재 또는 비공개는 404입니다.
    """
    item = service.attachment(housing_id, file_id, user)
    return FileResponse(
        file_path(file_id),
        media_type=item.content_type,
        filename=item.filename,
        content_disposition_type="inline" if item.kind == "photo" else "attachment",
        headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
    )


@router.delete(
    "/housing/{housing_id}/attachments/{file_id}",
    status_code=204,
    summary="내 매물 첨부 삭제",
    response_description="첨부 메타데이터와 디스크 파일 삭제 완료. 응답 본문 없음.",
    responses=error_responses(401, 403, 404, 409, 503),
)
def delete_attachment(
    housing_id: HousingId,
    file_id: FileId,
    user: CurrentUser,
    service: ContentDependency,
):
    """Bearer 인증한 매물 소유자가 첨부 파일을 삭제합니다.

    부가자료가 참조 중인 파일은 409이며 먼저 해당 자료를 수정해야 합니다.
    소유권이 없으면 403, 첨부가 없으면 404입니다. 저장된 보고서에는 당시 메타데이터만 보존됩니다.
    """
    service.delete_attachment(housing_id, file_id, user)
