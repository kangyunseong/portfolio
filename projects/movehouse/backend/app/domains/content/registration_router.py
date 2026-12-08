"""Atomic browser registration; attachment bytes are uploaded before this transaction."""

from fastapi import APIRouter
from pydantic import Field
from app.core.schemas import ApiModel
from app.domains.auth.dependencies import CurrentUser
from app.domains.housing.schemas import HousingUpdate
from .dependencies import ContentDependency
from .router import HousingId
from .schemas import ContentWrite, ContentRead
from app.core.openapi import error_responses

router = APIRouter(
    tags=["content"], responses=error_responses(401, 403, 404, 409, 413, 415, 422, 503)
)


class RegistrationWrite(ContentWrite):
    housing: HousingUpdate = Field(
        description="함께 저장할 기본 매물 정보. 첨부 업로드 후 같은 트랜잭션에서 공개"
    )


@router.put(
    "/housing/{housing_id}/registration",
    response_description="처리된 매물 자료와 상태",
    response_model=ContentRead,
    summary="매물 등록 정보 통합 저장",
    description="소유자 인증이 필요합니다. 기본 정보·공개 여부와 부가정보를 같은 트랜잭션에서 저장합니다. 첨부는 먼저 업로드하며 저장 버전 충돌409, 타인403, 잘못된 첨부422입니다.",
)
def save_registration(
    housing_id: HousingId,
    body: RegistrationWrite,
    user: CurrentUser,
    service: ContentDependency,
):
    housing = service.writable(housing_id, user)
    for key, value in body.housing.model_dump(
        exclude_unset=True, mode="python"
    ).items():
        setattr(housing, key, value)
    return service.save_content(
        housing_id,
        user,
        ContentWrite(expected_revision=body.expected_revision, data=body.data),
    )
