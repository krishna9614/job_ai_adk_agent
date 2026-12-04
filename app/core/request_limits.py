"""Caps request body size before FastAPI parses it.

FastAPI reads multipart bodies (spooling files to disk) before route dependencies such as
``get_current_user`` run, so without this an anonymous caller could stream unbounded uploads.
"""

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.errors import FileTooLargeError

# Largest upload (5 MB resume) plus room for multipart headers and form fields.
MAX_REQUEST_BYTES = 6 * 1024 * 1024


class RequestTooLarge(Exception):
    pass


class BodySizeLimitMiddleware:
    def __init__(self, app: ASGIApp, max_bytes: int = MAX_REQUEST_BYTES):
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        length = dict(scope["headers"]).get(b"content-length")
        if length is not None and (not length.isdigit() or int(length) > self.max_bytes):
            await self._reject(scope, receive, send)
            return

        received = 0

        async def limited_receive() -> Message:
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > self.max_bytes:
                    raise RequestTooLarge
            return message

        await self.app(scope, limited_receive, send)

    async def _reject(self, scope: Scope, receive: Receive, send: Send) -> None:
        error = FileTooLargeError(f"Request body is larger than {self.max_bytes // (1024 * 1024)} MB.")
        response = JSONResponse({"detail": error.message, "code": error.code}, status_code=error.status_code)
        await response(scope, receive, send)
