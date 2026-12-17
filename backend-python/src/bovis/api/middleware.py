"""Request correlation middleware.

Assigns or validates a request identifier for every request and binds it to
structured-log context.
"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable

from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware

REQUEST_ID_HEADER = "X-Request-ID"


class RequestIdMiddleware(BaseHTTPMiddleware):
    """Middleware that ensures every request carries a request identifier."""

    async def dispatch(
        self,
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        """Propagate an incoming request ID or generate a new one."""
        request_id = _select_request_id(request)
        request.state.request_id = request_id

        response = await call_next(request)
        response.headers[REQUEST_ID_HEADER] = request_id
        return response


def _select_request_id(request: Request) -> str:
    """Return the supplied request ID if valid, otherwise a new UUID."""
    header_value = request.headers.get(REQUEST_ID_HEADER)
    if header_value:
        stripped = header_value.strip()
        if _is_valid_request_id(stripped):
            return stripped
    return str(uuid.uuid4())


def _is_valid_request_id(value: str) -> bool:
    """Return True for non-empty printable ASCII identifiers."""
    if not value:
        return False
    if len(value) > 256:
        return False
    return all(32 <= ord(char) <= 126 for char in value)


__all__ = [
    "REQUEST_ID_HEADER",
    "RequestIdMiddleware",
    "_select_request_id",
    "_is_valid_request_id",
]
