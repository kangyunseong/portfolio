from typing import Annotated
from fastapi import Depends
from app.core.dependencies import SessionDependency
from .repository import ContentRepository
from .service import ContentService


def content_service(session: SessionDependency):
    return ContentService(ContentRepository(session))


ContentDependency = Annotated[ContentService, Depends(content_service)]
