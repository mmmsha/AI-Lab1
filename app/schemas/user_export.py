"""Fields included in a personal data download."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict

from app.models.ticket import TicketStatus
from app.schemas.tag import TagRead
from app.schemas.ticket import TicketBase
from app.schemas.user import UserRead


class TicketExport(TicketBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    requester_id: int
    status: TicketStatus
    created_at: datetime
    updated_at: datetime
    resolved_at: datetime | None
    sla_due_at: datetime | None
    tags: list[TagRead]


class CommentExport(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    ticket_id: int
    author_id: int
    body: str
    is_internal: bool
    created_at: datetime


class UserExport(BaseModel):
    profile: UserRead
    tickets: list[TicketExport]
    comments: list[CommentExport]
