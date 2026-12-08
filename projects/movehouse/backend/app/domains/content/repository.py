from uuid import UUID
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.domains.housing.models import Housing
from .models import HousingAttachment, HousingContent, HousingSpatial


class ContentRepository:
    def __init__(self, session: Session):
        self.session = session

    def lock_housing(self, housing_id: UUID):
        return self.session.scalar(
            select(Housing)
            .where(Housing.id == housing_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )

    def document(self, model, housing_id: UUID):
        return self.session.scalar(
            select(model)
            .where(model.housing_id == housing_id)
            .execution_options(populate_existing=True)
        )

    def save(self, model, housing_id: UUID, data: dict, current):
        if current is None:
            current = model(housing_id=housing_id, revision=1, data=data)
            self.session.add(current)
        else:
            current.data, current.revision = data, current.revision + 1
        self.session.commit()
        self.session.refresh(current)
        return current

    def attachments(self, housing_id: UUID):
        return list(
            self.session.scalars(
                select(HousingAttachment)
                .where(HousingAttachment.housing_id == housing_id)
                .order_by(HousingAttachment.created_at, HousingAttachment.id)
            )
        )

    def attachment(self, housing_id: UUID, file_id: UUID):
        return self.session.scalar(
            select(HousingAttachment).where(
                HousingAttachment.id == file_id,
                HousingAttachment.housing_id == housing_id,
            )
        )

    def add_attachment(self, item):
        self.session.add(item)
        self.session.commit()
        self.session.refresh(item)
        return item

    def delete_attachment(self, item):
        self.session.delete(item)
        self.session.commit()
