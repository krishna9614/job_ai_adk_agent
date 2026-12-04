import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict


class SignedUrlRead(BaseModel):
    url: str
    expires_in: int


class ResumeRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    file_name: str
    mime_type: str
    file_size_bytes: int
    resume_title: str | None
    resume_version: int
    is_primary: bool
    parsing_status: str
    uploaded_at: datetime
    deleted_at: datetime | None
