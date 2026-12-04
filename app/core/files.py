"""Upload checks: size is enforced while reading and the type comes from the file's own bytes."""

from dataclasses import dataclass
from typing import BinaryIO

from app.core.errors import FileTooLargeError, UnsupportedFileTypeError, ValidationFailedError

MB = 1024 * 1024
_CHUNK = 64 * 1024


@dataclass(frozen=True)
class FileKind:
    mime_type: str
    extension: str


JPEG = FileKind("image/jpeg", "jpg")
PNG = FileKind("image/png", "png")
WEBP = FileKind("image/webp", "webp")
PDF = FileKind("application/pdf", "pdf")


def read_limited(stream: BinaryIO, max_bytes: int, label: str) -> bytes:
    """Read the whole upload, failing as soon as it exceeds ``max_bytes``."""
    data = bytearray()
    while chunk := stream.read(_CHUNK):
        data += chunk
        if len(data) > max_bytes:
            raise FileTooLargeError(f"{label} must be {max_bytes // MB} MB or smaller")
    if not data:
        raise ValidationFailedError("The file is empty")
    return bytes(data)


def detect_image(data: bytes) -> FileKind:
    if data.startswith(b"\xff\xd8\xff"):
        return JPEG
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return PNG
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return WEBP
    raise UnsupportedFileTypeError("Upload a JPEG, PNG or WebP image")


def detect_pdf(data: bytes) -> FileKind:
    # PDF readers accept a header within the first 1 KB and an %%EOF marker near the end.
    if b"%PDF-" in data[:1024] and b"%%EOF" in data[-2048:]:
        return PDF
    raise UnsupportedFileTypeError("Upload a PDF file")


def clean_file_name(name: str | None, kind: FileKind) -> str:
    """The user's file name without any path or control characters, for display and downloads."""
    base = (name or "").replace("\\", "/").rsplit("/", 1)[-1]
    base = "".join(ch for ch in base if ch.isprintable()).strip()
    if not base:
        base = f"resume.{kind.extension}"
    return base[-255:]
