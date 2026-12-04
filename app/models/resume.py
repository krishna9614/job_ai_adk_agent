import uuid
from datetime import datetime

from sqlalchemy import BigInteger, Boolean, CHAR, ForeignKey, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import TIMESTAMP, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class Resume(Base):
    """Maps ``jobai.resumes`` (parsing columns are left to a future parser).

    History: the active resume has ``deleted_at`` null and ``is_primary`` true; replacing it
    soft-deletes the old row (keeping its file) and inserts the next ``resume_version``.
    """

    __tablename__ = "resumes"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(100), nullable=False)
    file_size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    storage_bucket: Mapped[str] = mapped_column(String(100), nullable=False)
    storage_path: Mapped[str] = mapped_column(Text, nullable=False)
    file_sha256: Mapped[str | None] = mapped_column(CHAR(64))
    resume_title: Mapped[str | None] = mapped_column(String(150))
    resume_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    is_primary: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    parsing_status: Mapped[str] = mapped_column(String(30), nullable=False, server_default="pending")
    uploaded_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    deleted_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True))
