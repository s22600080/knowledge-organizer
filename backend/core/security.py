"""로컬 세션 보안. FastAPI 에 의존하지 않는 순수 로직(테스트 가능)."""
from __future__ import annotations

import secrets
import time
from typing import Mapping

from backend.core.config import AppConfig
from backend.services.errors import ServiceError


class LocalSessionSecurity:
    def __init__(self, config: AppConfig):
        self.config = config
        self._token = secrets.token_urlsafe(32)
        self._issued = time.monotonic()

    @property
    def session_token(self) -> str:
        return self._token

    def _h(self, headers: Mapping[str, str], name: str) -> str:
        for k, v in headers.items():
            if k.lower() == name.lower():
                return (v or "").strip()
        return ""

    def check_host_origin(self, headers: Mapping[str, str], method: str) -> None:
        host = self._h(headers, "host")
        if host not in self.config.allowed_hosts:           # DNS rebinding 방어: Host 는 필수
            raise ServiceError("INVALID_HOST", "허용되지 않은 Host 헤더입니다.", 403)
        origin = self._h(headers, "origin")
        if origin and origin not in self.config.allowed_origins:
            raise ServiceError("INVALID_ORIGIN", "허용되지 않은 Origin 입니다.", 403)
        if method.upper() not in ("GET", "HEAD", "OPTIONS") and not origin:
            raise ServiceError("MISSING_ORIGIN", "쓰기 요청에는 Origin 헤더가 필요합니다.", 403)

    def verify_request(self, headers: Mapping[str, str], method: str) -> None:
        self.check_host_origin(headers, method)
        if time.monotonic() - self._issued > self.config.session_ttl_seconds:
            raise ServiceError("SESSION_EXPIRED", "세션이 만료되었습니다. 새로고침하세요.", 401)
        tok = self._h(headers, "x-session-token")
        if not tok or not secrets.compare_digest(tok, self._token):
            raise ServiceError("UNAUTHORIZED_SESSION", "유효한 로컬 세션 토큰이 필요합니다.", 401)

    def refresh(self, headers: Mapping[str, str]) -> str:
        """같은 출처의 페이지에서만 새 토큰을 받을 수 있다."""
        self.check_host_origin(headers, "GET")
        origin = self._h(headers, "origin")
        site = self._h(headers, "sec-fetch-site")
        if not (origin in self.config.allowed_origins or site == "same-origin"):
            raise ServiceError("INVALID_ORIGIN", "같은 출처의 요청만 세션을 갱신할 수 있습니다.", 403)
        self._token = secrets.token_urlsafe(32)
        self._issued = time.monotonic()
        return self._token
