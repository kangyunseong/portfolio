from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Path, Query, Response

from app.core.openapi import error_responses
from app.domains.auth.dependencies import CurrentUser, OptionalUser

from .dependencies import HousingDependency
from .schemas import (
    HousingCreate,
    HousingPage,
    HousingRead,
    HousingSearch,
    HousingUpdate,
)

router = APIRouter()
Search = Annotated[HousingSearch, Query()]
HousingId = Annotated[
    UUID,
    Path(
        description="조회·수정·삭제할 매물의 UUID 식별자. 등록 응답의 id를 사용합니다."
    ),
]


@router.get(
    "/users/me/housing",
    response_model=HousingPage,
    tags=["housing"],
    summary="내 등록 매물 목록 조회",
    response_description="검색 조건에 맞는 본인 공개 매물·비공개 초안과 전체 건수·페이지 정보.",
    responses=error_responses(401, 422, 503),
)
def my_housing(filters: Search, user: CurrentUser, service: HousingDependency):
    """Bearer 인증 후 본인이 등록한 매물을 검색합니다. 공개 매물과 비공개 초안을 모두 포함합니다.

    지역·가격 상한·주택형·모집 상태·자료 유형으로 필터링합니다. 가격 상한 조건에서 null 가격은 제외합니다.
    생성 시각 내림차순(동률은 UUID 내림차순)이며 page는 1부터, size는 기본 20·최대 100입니다.
    다른 사용자의 비공개 매물은 포함하지 않습니다. 잘못된 검색 조건은 422를 반환합니다.
    """
    return service.search(filters, owner=user)


@router.get(
    "/housing",
    response_model=HousingPage,
    tags=["housing"],
    summary="공개 매물 검색",
    response_description="조건에 맞는 공개 매물 목록과 필터 적용 후 전체 건수·페이지 정보.",
    responses=error_responses(422, 503),
)
def search_housing(filters: Search, service: HousingDependency):
    """인증 없이 공개된 매물을 검색합니다. 비공개 초안은 목록과 전체 건수에서 제외합니다.

    지역·주택형은 일치 검색하고 가격은 원 단위 상한 이하로 검색합니다. 가격이 null이면 상한 조건에서 제외합니다.
    모집 상태를 생략하면 종료·미확인 매물도 상태 그대로 반환합니다. 모집 중만 보려면 listing_status=open을 사용합니다.
    생성 시각 내림차순(동률은 UUID 내림차순)이며 page는 1부터, size는 기본 20·최대 100입니다.
    선택 필수 이동 조건에 따른 접근성 추천·우선순위 정렬은 수행하지 않습니다.
    """
    return service.search(filters)


@router.post(
    "/housing",
    status_code=201,
    response_model=HousingRead,
    tags=["housing"],
    summary="매물 등록",
    response_description="저장한 매물 상세. Location 헤더에 해당 매물의 조회 경로를 반환합니다.",
    responses=error_responses(401, 422, 503),
)
def create_housing(
    request: HousingCreate,
    response: Response,
    user: CurrentUser,
    service: HousingDependency,
):
    """Bearer 인증 후 본인 소유의 매물을 등록합니다.

    제목·주소·지역·주택형·자료 유형·출처 이름은 필수입니다. 가격은 원, 면적은 m²이며 미확인 값은 null입니다.
    is_published를 생략하면 비공개 초안으로 저장됩니다. 매물 등록·공개나 자료 유형만으로 접근성을 확정하지 않습니다.
    owner_id는 인증한 사용자로 지정합니다. 저장한 id 또는 Location 헤더로 상세를 다시 조회할 수 있습니다.
    """
    housing = service.create(user, request)
    response.headers["Location"] = f"/api/housing/{housing.id}"
    return housing


@router.get(
    "/housing/{housing_id}",
    response_model=HousingRead,
    tags=["housing"],
    summary="매물 상세 조회",
    response_description="접근 가능한 매물의 기본 정보·가격·출처·공개 상태·생성/수정 시각.",
    responses=error_responses(401, 404, 422, 503),
    openapi_extra={"security": [{}]},
)
def get_housing(housing_id: HousingId, user: OptionalUser, service: HousingDependency):
    """공개 매물은 인증 없이 조회하고, 비공개 초안은 소유자가 Bearer 인증한 경우에만 조회합니다.

    매물이 없거나 타인의 비공개 초안이면 404를 반환합니다.
    선택적으로 전달한 Bearer 토큰이 만료·폐기되었으면 401입니다. 매물 ID 형식이 잘못되면 422입니다.
    미확인 가격·면적·출처 확인 시각은 null로 유지하며, 매물의 접근성을 분석하거나 보증하지 않습니다.
    """
    return service.get(housing_id, user)


@router.patch(
    "/housing/{housing_id}",
    response_model=HousingRead,
    tags=["housing"],
    summary="매물 부분 수정",
    response_description="전달한 필드를 반영한 본인 매물 상세.",
    responses=error_responses(401, 403, 404, 422, 503),
)
def update_housing(
    housing_id: HousingId,
    request: HousingUpdate,
    user: CurrentUser,
    service: HousingDependency,
):
    """Bearer 인증 후 소유자만 매물을 부분 수정합니다. 전달하지 않은 필드는 유지합니다.

    가격·면적·출처 URL·자료 확인 시각은 명시적 null로 비울 수 있습니다. 제목 등 필수 필드에는 null을 넣을 수 없습니다.
    is_published로 공개·비공개 상태를 변경할 수 있으며 owner_id는 바꿀 수 없습니다.
    타인 매물 수정은 403, 없는 매물은 404, 빈 요청이나 잘못된 필드는 422를 반환합니다.
    """
    return service.update(housing_id, user, request)


@router.delete(
    "/housing/{housing_id}",
    status_code=204,
    tags=["housing"],
    summary="매물 삭제",
    response_description="매물 삭제 완료. 응답 본문은 없습니다.",
    responses=error_responses(401, 403, 404, 422, 503),
)
def delete_housing(
    housing_id: HousingId, user: CurrentUser, service: HousingDependency
):
    """Bearer 인증 후 소유자만 매물을 DB에서 삭제합니다. 성공하면 본문 없이 204를 반환합니다.

    타인 매물 삭제는 403, 없거나 이미 삭제한 매물은 404를 반환합니다.
    삭제한 매물은 목록·상세에서 조회되지 않으며 삭제 취소 API는 제공하지 않습니다.
    """
    service.delete(housing_id, user)
