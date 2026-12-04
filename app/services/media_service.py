"""Profile photo and resume files. Ownership always comes from the authenticated ``User``; storage
paths are generated here (``{user_id}/...``) and never taken from the client."""

import hashlib
import logging
import uuid
from typing import BinaryIO

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import AppError, ConflictError, NotFoundError
from app.core.files import MB, clean_file_name, detect_image, detect_pdf, read_limited
from app.models import Resume, User, UserProfile
from app.services.storage_provider import StorageProvider

logger = logging.getLogger(__name__)

PHOTO_MAX_BYTES = 2 * MB
RESUME_MAX_BYTES = 5 * MB
PHOTO_URL_TTL = 300
RESUME_URL_TTL = 60


class _FileService:
    def __init__(self, db: Session, storage: StorageProvider, bucket: str):
        self.db = db
        self.storage = storage
        self.bucket = bucket

    def _commit_or_discard(self, new_path: str) -> None:
        """Commit; if the database rejects the change, delete the object just uploaded."""
        try:
            self.db.commit()
        except SQLAlchemyError as exc:
            self.db.rollback()
            self._remove_quietly([new_path])
            if isinstance(exc, IntegrityError):
                raise ConflictError("Your files changed in another request. Please try again.") from exc
            raise

    def _remove_quietly(self, paths: list[str]) -> None:
        try:
            self.storage.remove(self.bucket, paths)
        except AppError:
            logger.warning("could not remove %d orphaned object(s) from %s", len(paths), self.bucket)


class ProfilePhotoService(_FileService):
    def __init__(self, db: Session, storage: StorageProvider, settings: Settings):
        super().__init__(db, storage, settings.profile_photos_bucket)

    def _profile(self, user: User) -> UserProfile:
        profile = self.db.get(UserProfile, user.id)
        if profile is None:
            raise NotFoundError("Profile not found. Complete Basic Info before adding a photo.")
        return profile

    def upload(self, user: User, stream: BinaryIO) -> UserProfile:
        profile = self._profile(user)
        data = read_limited(stream, PHOTO_MAX_BYTES, "Profile photos")
        kind = detect_image(data)
        path = f"{user.id}/photo-{uuid.uuid4().hex}.{kind.extension}"
        self.storage.upload(self.bucket, path, data, kind.mime_type)
        old_path = profile.profile_photo_path
        profile.profile_photo_path = path
        self._commit_or_discard(path)
        if old_path:
            self._remove_quietly([old_path])
        self.db.refresh(profile)
        return profile

    def signed_url(self, user: User) -> str:
        path = self._profile(user).profile_photo_path
        if not path:
            raise NotFoundError("No profile photo")
        return self.storage.signed_url(self.bucket, path, PHOTO_URL_TTL)

    def remove(self, user: User) -> None:
        profile = self._profile(user)
        old_path = profile.profile_photo_path
        if not old_path:
            return
        # Storage first: if it fails the profile still points at the file, so the user can retry.
        self.storage.remove(self.bucket, [old_path])
        profile.profile_photo_path = None
        self.db.commit()


class ResumeService(_FileService):
    def __init__(self, db: Session, storage: StorageProvider, settings: Settings):
        super().__init__(db, storage, settings.resumes_bucket)

    def list(self, user: User, include_history: bool) -> list[Resume]:
        stmt = select(Resume).where(Resume.user_id == user.id)
        if not include_history:
            stmt = stmt.where(Resume.deleted_at.is_(None), Resume.is_primary)
        stmt = stmt.order_by(Resume.deleted_at.is_not(None), Resume.resume_version.desc(), Resume.uploaded_at.desc())
        return list(self.db.scalars(stmt))

    def upload(self, user: User, stream: BinaryIO, file_name: str | None, title: str | None) -> Resume:
        if self._active(user) is not None:
            raise ConflictError("You already have a resume. Replace it instead.")
        return self._add_version(user, stream, file_name, title, previous=None)

    def replace(
        self, user: User, resume_id: uuid.UUID, stream: BinaryIO, file_name: str | None, title: str | None
    ) -> Resume:
        current = self._owned(user, resume_id, lock=True)
        if current.deleted_at is not None or not current.is_primary:
            raise ConflictError("Only your current resume can be replaced")
        return self._add_version(user, stream, file_name, title, previous=current)

    def download_url(self, user: User, resume_id: uuid.UUID) -> str:
        resume = self._owned(user, resume_id)
        return self.storage.signed_url(
            resume.storage_bucket, resume.storage_path, RESUME_URL_TTL, download=resume.file_name
        )

    def delete(self, user: User, resume_id: uuid.UUID) -> None:
        """Permanently delete one resume version: its row, then its file, in one unit."""
        resume = self._owned(user, resume_id, lock=True)
        bucket, path = resume.storage_bucket, resume.storage_path
        self.db.delete(resume)
        self.db.flush()
        try:
            self.storage.remove(bucket, [path])
        except AppError:
            self.db.rollback()
            raise
        self.db.commit()

    def _add_version(
        self, user: User, stream: BinaryIO, file_name: str | None, title: str | None, previous: Resume | None
    ) -> Resume:
        data = read_limited(stream, RESUME_MAX_BYTES, "Resumes")
        kind = detect_pdf(data)
        digest = hashlib.sha256(data).hexdigest()
        if previous is not None and previous.file_sha256 == digest:
            raise ConflictError("This file is already your current resume")

        resume_id = uuid.uuid4()
        path = f"{user.id}/{resume_id}.{kind.extension}"
        last_version = self.db.scalar(
            select(func.max(Resume.resume_version)).where(Resume.user_id == user.id)
        )
        self.storage.upload(self.bucket, path, data, kind.mime_type)

        if previous is not None:
            # The old version and its file stay as history.
            previous.is_primary = False
            previous.deleted_at = func.now()
            self.db.flush()
        resume = Resume(
            id=resume_id,
            user_id=user.id,
            file_name=clean_file_name(file_name, kind),
            mime_type=kind.mime_type,
            file_size_bytes=len(data),
            storage_bucket=self.bucket,
            storage_path=path,
            file_sha256=digest,
            resume_title=title if title is not None else (previous.resume_title if previous else None),
            resume_version=(last_version or 0) + 1,
            is_primary=True,
        )
        self.db.add(resume)
        self._commit_or_discard(path)
        self.db.refresh(resume)
        return resume

    def _active(self, user: User) -> Resume | None:
        return self.db.scalar(
            select(Resume).where(Resume.user_id == user.id, Resume.deleted_at.is_(None), Resume.is_primary)
        )

    def _owned(self, user: User, resume_id: uuid.UUID, lock: bool = False) -> Resume:
        stmt = select(Resume).where(Resume.id == resume_id, Resume.user_id == user.id)
        resume = self.db.scalar(stmt.with_for_update() if lock else stmt)
        if resume is None:
            raise NotFoundError("Resume not found")
        return resume
