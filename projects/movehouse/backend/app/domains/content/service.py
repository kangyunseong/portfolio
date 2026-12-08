from uuid import UUID, uuid4
from fastapi import Request
from app.core.errors import ServiceError
from app.domains.housing.repository import HousingRepository
from app.domains.housing.service import HousingService
from app.domains.users.models import User
from .files import file_path, store_upload
from .models import HousingAttachment, HousingContent, HousingSpatial
from .repository import ContentRepository
from .schemas import (
    ContentRead,
    ContentWrite,
    HousingContentData,
    SpatialData,
    SpatialRead,
    SpatialWrite,
)


class ContentService:
    def __init__(self, repository: ContentRepository):
        self.repository = repository
        self.housing = HousingService(HousingRepository(repository.session))

    def readable(self, housing_id: UUID, user: User | None):
        return self.housing.get(housing_id, user)

    def writable(self, housing_id: UUID, user: User):
        housing = self.repository.lock_housing(housing_id)
        if housing is None:
            raise ServiceError(404, "housing_not_found", "매물을 찾을 수 없습니다.")
        if housing.owner_id != user.id:
            raise ServiceError(
                403, "housing_forbidden", "매물 소유자만 자료를 수정할 수 있습니다."
            )
        return housing

    def content(self, housing_id: UUID, user: User | None):
        housing = self.readable(housing_id, user)
        row = self.repository.document(HousingContent, housing_id)
        if row is None:
            raise ServiceError(404, "content_not_found", "저장한 부가자료가 없습니다.")
        data = HousingContentData.model_validate(row.data)
        if user is None or housing.owner_id != user.id:
            data = data.model_copy(update={"detail_address": None})
        return ContentRead(
            housing_id=housing_id,
            revision=row.revision,
            data=data,
            updated_at=row.updated_at,
        )

    def save_content(self, housing_id: UUID, user: User, request: ContentWrite):
        housing = self.writable(housing_id, user)
        row = self.repository.document(HousingContent, housing_id)
        self.check_revision(row, request.expected_revision)
        if (
            request.data.nearby_location
            and request.data.nearby_location.address.strip() != housing.address.strip()
        ):
            raise ServiceError(
                422,
                "nearby_address_mismatch",
                "현재 매물 기본주소와 일치하는 주변 자료만 저장할 수 있습니다.",
            )
        for file_id, kind in [(i, "photo") for i in request.data.photo_ids] + (
            [(request.data.floorplan_file_id, "floorplan")]
            if request.data.floorplan_file_id
            else []
        ):
            item = self.repository.attachment(housing_id, file_id)
            if item is None or item.kind != kind:
                raise ServiceError(
                    422,
                    "attachment_reference_invalid",
                    "파일은 같은 매물에 올린 올바른 분류의 첨부여야 합니다.",
                )
        self.repository.save(
            HousingContent, housing_id, request.data.model_dump(mode="json"), row
        )
        return self.content(housing_id, user)

    @staticmethod
    def check_revision(row, expected: int):
        if (row.revision if row else 0) != expected:
            raise ServiceError(
                409,
                "revision_conflict",
                "다른 수정본이 저장되었습니다. 최신 자료를 다시 조회해주세요.",
            )

    def spatial(self, housing_id: UUID, user: User | None):
        self.readable(housing_id, user)
        row = self.repository.document(HousingSpatial, housing_id)
        if row is None:
            raise ServiceError(404, "spatial_not_found", "구조화한 도면이 없습니다.")
        return SpatialRead(
            housing_id=housing_id,
            revision=row.revision,
            data=SpatialData.model_validate(row.data),
            updated_at=row.updated_at,
        )

    def save_spatial(self, housing_id: UUID, user: User, request: SpatialWrite):
        self.writable(housing_id, user)
        row = self.repository.document(HousingSpatial, housing_id)
        self.check_revision(row, request.expected_revision)
        if row:
            previous = SpatialData.model_validate(row.data)
            for field in ("floorplan", "layout"):
                old, new = getattr(previous, field), getattr(request.data, field)
                if (
                    old.id == new.id
                    and old.model_dump(exclude={"revision"})
                    != new.model_dump(exclude={"revision"})
                    and new.revision <= old.revision
                ):
                    raise ServiceError(
                        409,
                        "spatial_revision_required",
                        "도면·가구 변경 시 해당 객체 revision을 증가시켜야 합니다.",
                    )
                if old.id == new.id and new.revision < old.revision:
                    raise ServiceError(
                        409,
                        "spatial_revision_required",
                        "객체 revision을 이전 값으로 낮출 수 없습니다.",
                    )
        return self.repository.save(
            HousingSpatial, housing_id, request.data.model_dump(mode="json"), row
        )

    def attachments(self, housing_id: UUID, user: User | None):
        self.readable(housing_id, user)
        return self.repository.attachments(housing_id)

    def attachment(self, housing_id: UUID, file_id: UUID, user: User | None):
        self.readable(housing_id, user)
        item = self.repository.attachment(housing_id, file_id)
        if item is None or not file_path(file_id).is_file():
            raise ServiceError(
                404, "attachment_not_found", "첨부 파일을 찾을 수 없습니다."
            )
        return item

    async def upload(
        self, housing_id: UUID, user: User, request: Request, kind: str, filename: str
    ):
        self.writable(housing_id, user)
        file_id = uuid4()
        try:
            size, content_type, digest = await store_upload(request, file_id, kind)
            return self.repository.add_attachment(
                HousingAttachment(
                    id=file_id,
                    housing_id=housing_id,
                    kind=kind,
                    filename=filename,
                    content_type=content_type,
                    size_bytes=size,
                    sha256=digest,
                )
            )
        except BaseException:
            self.repository.session.rollback()
            file_path(file_id).unlink(missing_ok=True)
            raise

    def delete_attachment(self, housing_id: UUID, file_id: UUID, user: User):
        self.writable(housing_id, user)
        item = self.repository.attachment(housing_id, file_id)
        if item is None:
            raise ServiceError(
                404, "attachment_not_found", "첨부 파일을 찾을 수 없습니다."
            )
        content = self.repository.document(HousingContent, housing_id)
        if content and (
            str(file_id) in content.data.get("photo_ids", [])
            or str(file_id) == content.data.get("floorplan_file_id")
        ):
            raise ServiceError(
                409,
                "attachment_in_use",
                "부가자료에서 파일 참조를 제거한 뒤 삭제해주세요.",
            )
        self.repository.delete_attachment(item)
        file_path(file_id).unlink(missing_ok=True)
