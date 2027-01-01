"""Keeps other websites open in the user's browser from reaching this local API, which has no login."""

from __future__ import annotations

from collections.abc import Collection

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from app.core.config import Settings

READ_ONLY_METHODS = {"GET", "HEAD", "OPTIONS"}
REFUSED_ORIGIN_MESSAGE = (
    "Lucy refused this change because it came from a web page it does not recognize. "
    "Open Lucy at http://localhost:3000, or at an address printed by npm run dev:lan, and try again."
)


class OriginCheckMiddleware:
    """Refuses state-changing requests sent by pages outside the allowed origins.

    CORS alone is not enough: it hides the reply from another site, but a POST that needs no preflight still runs.
    """

    def __init__(self, app: ASGIApp, allowed_origins: Collection[str]) -> None:
        self.app = app
        self.allowed_origins = set(allowed_origins)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and not self._is_allowed(Request(scope)):
            await JSONResponse({"detail": REFUSED_ORIGIN_MESSAGE}, status_code=403)(scope, receive, send)
            return
        await self.app(scope, receive, send)

    def _is_allowed(self, request: Request) -> bool:
        if request.method in READ_ONLY_METHODS:
            return True
        origin = request.headers.get("origin")
        if origin is not None:
            # The API's own pages, such as /docs, are same-origin. The host was already checked.
            own_origin = f"{request.url.scheme}://{request.headers.get('host', '')}"
            return origin in self.allowed_origins or origin == own_origin
        # Browsers send Origin with these methods, so a request with neither header is from a command-line tool.
        return request.headers.get("sec-fetch-site", "none") in {"same-origin", "none"}


def add_request_guards(app: FastAPI, settings: Settings) -> None:
    """Adds the host, origin, and CORS checks."""
    # The last one added runs first. CORS is outermost so the web app can read why a request was refused.
    app.add_middleware(OriginCheckMiddleware, allowed_origins=settings.cors_origins)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=settings.allowed_hosts)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
