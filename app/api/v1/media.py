import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile, status
from pydantic import StringConstraints
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_storage_provider
from app.core.config import get_settings
from app.db.session import get_db
from app.models import User
from app.schemas.media import ResumeRead, SignedUrlRead
from app.schemas.profile import ProfileRead
from app.services.media_service import (
    PHOTO_URL_TTL,
    RESUME_URL_TTL,
    ProfilePhotoService,
    ResumeService,
)
from app.services.storage_provider import StorageProvider

router = APIRouter(prefix="/users/me", tags=["files"])

Title = Annotated[str | None, Form(), StringConstraints(strip_whitespace=True, min_length=1, max_length=150)]


def get_photo_service(
    db: Session = Depends(get_db), storage: StorageProvider = Depends(get_storage_provider)
) -> ProfilePhotoService:
    return ProfilePhotoService(db, storage, get_settings())


def get_resume_service(
    db: Session = Depends(get_db), storage: StorageProvider = Depends(get_storage_provider)
) -> ResumeService:
    return ResumeService(db, storage, get_settings())


@router.put("/profile/photo", response_model=ProfileRead)
def upload_profile_photo(
    file: UploadFile = File(..., description="JPEG, PNG or WebP, up to 2 MB"),
    user: User = Depends(get_current_user),
    service: ProfilePhotoService = Depends(get_photo_service),
):
    """Uploads or replaces the profile photo; the previous file is deleted."""
    return service.upload(user, file.file)


@router.get("/profile/photo", response_model=SignedUrlRead)
def read_profile_photo(
    user: User = Depends(get_current_user), service: ProfilePhotoService = Depends(get_photo_service)
) -> SignedUrlRead:
    return SignedUrlRead(url=service.signed_url(user), expires_in=PHOTO_URL_TTL)


@router.delete("/profile/photo", status_code=status.HTTP_204_NO_CONTENT)
def delete_profile_photo(
    user: User = Depends(get_current_user), service: ProfilePhotoService = Depends(get_photo_service)
) -> None:
    service.remove(user)


@router.get("/resumes", response_model=list[ResumeRead])
def list_resumes(
    include_history: bool = Query(False, description="Also return replaced versions"),
    user: User = Depends(get_current_user),
    service: ResumeService = Depends(get_resume_service),
):
    """The active primary resume; with ``include_history=true``, earlier versions too (newest first)."""
    return service.list(user, include_history)


@router.post("/resumes", response_model=ResumeRead, status_code=status.HTTP_201_CREATED)
def upload_resume(
    file: UploadFile = File(..., description="PDF, up to 5 MB"),
    title: Title = None,
    user: User = Depends(get_current_user),
    service: ResumeService = Depends(get_resume_service),
):
    """Uploads the first resume. Use ``PUT /resumes/{id}`` to replace an existing one."""
    return service.upload(user, file.file, file.filename, title)


@router.put("/resumes/{resume_id}", response_model=ResumeRead)
def replace_resume(
    resume_id: uuid.UUID,
    file: UploadFile = File(..., description="PDF, up to 5 MB"),
    title: Title = None,
    user: User = Depends(get_current_user),
    service: ResumeService = Depends(get_resume_service),
):
    """Adds the next version as primary; the replaced version and its file are kept as history."""
    return service.replace(user, resume_id, file.file, file.filename, title)


@router.get("/resumes/{resume_id}/download", response_model=SignedUrlRead)
def download_resume(
    resume_id: uuid.UUID,
    user: User = Depends(get_current_user),
    service: ResumeService = Depends(get_resume_service),
) -> SignedUrlRead:
    return SignedUrlRead(url=service.download_url(user, resume_id), expires_in=RESUME_URL_TTL)


@router.delete("/resumes/{resume_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_resume(
    resume_id: uuid.UUID,
    user: User = Depends(get_current_user),
    service: ResumeService = Depends(get_resume_service),
) -> None:
    """Permanently deletes this version's record and file."""
    service.delete(user, resume_id)
