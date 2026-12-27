from __future__ import annotations

import hmac

from fastapi import Request

from .errors import ApiError


def require_service_token(request: Request) -> None:
    settings = request.app.state.settings
    header = request.headers.get("authorization", "")
    prefix = "Bearer "
    token = header[len(prefix):] if header.startswith(prefix) else ""
    expected = settings.api_key
    if not token or not expected or not hmac.compare_digest(token, expected):
        raise ApiError(401, "SERVICE_AUTH_REQUIRED", "Service authentication is required.")
