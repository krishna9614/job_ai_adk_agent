"""Object-storage abstraction. Supabase Storage is reached with the service-role key, server-side only."""

import logging
from typing import Protocol

import httpx
from storage3.exceptions import StorageApiError
from supabase import Client, create_client
from supabase.lib.client_options import SyncClientOptions

from app.core.errors import (
    ConflictError,
    FileTooLargeError,
    NotFoundError,
    StorageUnavailableError,
    UnsupportedFileTypeError,
)

logger = logging.getLogger(__name__)


class StorageProvider(Protocol):
    def upload(self, bucket: str, path: str, data: bytes, content_type: str) -> None:
        """Store a new object; never overwrites an existing one."""
        ...

    def remove(self, bucket: str, paths: list[str]) -> None:
        """Delete objects; objects that are already gone are ignored."""
        ...

    def signed_url(self, bucket: str, path: str, expires_in: int, download: str | None = None) -> str:
        """A short-lived link to a private object; ``download`` makes it download with that file name."""
        ...


def _unavailable() -> StorageUnavailableError:
    return StorageUnavailableError("File storage is unavailable. Please try again in a moment.")


class SupabaseStorageProvider:
    def __init__(self, url: str, service_role_key: str):
        self._client: Client = create_client(
            url,
            service_role_key,
            options=SyncClientOptions(auto_refresh_token=False, persist_session=False),
        )

    def upload(self, bucket: str, path: str, data: bytes, content_type: str) -> None:
        self._call(
            "upload",
            lambda: self._client.storage.from_(bucket).upload(
                path, data, {"content-type": content_type, "upsert": "false", "cache-control": "3600"}
            ),
        )

    def remove(self, bucket: str, paths: list[str]) -> None:
        self._call("remove", lambda: self._client.storage.from_(bucket).remove(paths))

    def signed_url(self, bucket: str, path: str, expires_in: int, download: str | None = None) -> str:
        options = {"download": download} if download else None
        signed = self._call(
            "sign", lambda: self._client.storage.from_(bucket).create_signed_url(path, expires_in, options)
        )
        # storage3 returns {"signedURL": ..., "signedUrl": ...}.
        return signed["signedURL"] if isinstance(signed, dict) else str(signed)

    @staticmethod
    def _call(action: str, fn):
        try:
            return fn()
        except StorageApiError as exc:
            status = int(exc.status) if str(exc.status).isdigit() else None
            logger.warning("storage %s failed: status=%s code=%s", action, exc.status, exc.code)
            # The bucket's own limits are a second line of defence behind our checks.
            if status == 404:
                raise NotFoundError("File not found") from exc
            if status == 409:
                raise ConflictError("A file already exists at this path") from exc
            if status == 413:
                raise FileTooLargeError("The file is larger than storage allows") from exc
            if status == 415 or exc.code == "invalid_mime_type":
                raise UnsupportedFileTypeError("Storage does not accept this file type") from exc
            raise _unavailable() from exc
        except httpx.HTTPError as exc:
            logger.warning("storage %s failed: %s", action, type(exc).__name__)
            raise _unavailable() from exc
