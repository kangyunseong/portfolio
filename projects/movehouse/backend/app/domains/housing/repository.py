from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .models import Housing


class HousingRepository:
    def __init__(self, session: Session):
        self.session = session

    def get(self, housing_id: UUID) -> Housing | None:
        return self.session.get(Housing, housing_id)

    def create(self, owner_id: UUID, values: dict) -> Housing:
        housing = Housing(owner_id=owner_id, **values)
        self.session.add(housing)
        self.session.commit()
        self.session.refresh(housing)
        return housing

    def update(self, housing: Housing, values: dict) -> Housing:
        for name, value in values.items():
            setattr(housing, name, value)
        self.session.commit()
        self.session.refresh(housing)
        return housing

    def delete(self, housing: Housing) -> None:
        self.session.delete(housing)
        self.session.commit()

    def search(
        self, *, page: int, size: int, owner_id: UUID | None = None, **filters
    ) -> tuple[list[Housing], int]:
        conditions = (
            [Housing.is_published.is_(True)]
            if owner_id is None
            else [Housing.owner_id == owner_id]
        )
        for name in ("region", "housing_type", "listing_status", "source_type"):
            if filters.get(name) is not None:
                conditions.append(getattr(Housing, name) == filters[name])
        for field in ("deposit", "monthly_rent"):
            maximum = filters.get(f"{field}_max_won")
            if maximum is not None:
                # SQL excludes unknown (NULL) prices instead of treating them as free.
                conditions.append(getattr(Housing, f"{field}_won") <= maximum)
        total = self.session.scalar(
            select(func.count()).select_from(Housing).where(*conditions)
        )
        items = self.session.scalars(
            select(Housing)
            .where(*conditions)
            .order_by(Housing.created_at.desc(), Housing.id.desc())
            .offset((page - 1) * size)
            .limit(size)
        ).all()
        return list(items), total
