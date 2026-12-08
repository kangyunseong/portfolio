from uuid import UUID

from app.core.errors import ServiceError
from app.domains.users.models import User

from .models import Housing
from .repository import HousingRepository
from .schemas import (
    HousingCreate,
    HousingPage,
    HousingRead,
    HousingSearch,
    HousingUpdate,
)


def persistence_values(request: HousingCreate | HousingUpdate) -> dict:
    values = request.model_dump(exclude_unset=True)
    if values.get("source_url") is not None:
        values["source_url"] = str(values["source_url"])
    return values


class HousingService:
    def __init__(self, repository: HousingRepository):
        self.repository = repository

    def search(self, request: HousingSearch, owner: User | None = None) -> HousingPage:
        items, total = self.repository.search(
            **request.model_dump(),
            owner_id=owner.id if owner else None,
        )
        return HousingPage(
            items=[HousingRead.model_validate(item) for item in items],
            total=total,
            page=request.page,
            size=request.size,
        )

    def _existing(self, housing_id: UUID) -> Housing:
        housing = self.repository.get(housing_id)
        if housing is None:
            raise ServiceError(404, "housing_not_found", "Housing listing not found.")
        return housing

    def get(self, housing_id: UUID, user: User | None) -> Housing:
        housing = self._existing(housing_id)
        if not housing.is_published and (user is None or housing.owner_id != user.id):
            raise ServiceError(404, "housing_not_found", "Housing listing not found.")
        return housing

    def create(self, user: User, request: HousingCreate) -> Housing:
        return self.repository.create(user.id, persistence_values(request))

    def _owned(self, housing_id: UUID, user: User) -> Housing:
        housing = self._existing(housing_id)
        if housing.owner_id != user.id:
            raise ServiceError(
                403,
                "housing_forbidden",
                "Only the listing owner can change this listing.",
            )
        return housing

    def update(self, housing_id: UUID, user: User, request: HousingUpdate) -> Housing:
        return self.repository.update(
            self._owned(housing_id, user), persistence_values(request)
        )

    def delete(self, housing_id: UUID, user: User) -> None:
        from app.domains.content.files import file_path
        from app.domains.content.repository import ContentRepository

        housing = self._owned(housing_id, user)
        attachments = ContentRepository(self.repository.session).attachments(housing_id)
        self.repository.delete(housing)
        for attachment in attachments:
            file_path(attachment.id).unlink(missing_ok=True)
