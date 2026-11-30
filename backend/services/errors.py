from __future__ import annotations


class ServiceError(Exception):
    """서비스 계층 오류. status_code 는 HTTP 계층이 그대로 사용한다."""

    def __init__(self, code: str, message: str, status_code: int = 400, extra: dict | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.extra = extra or {}


class NotFound(ServiceError):
    def __init__(self, message: str = "대상을 찾을 수 없습니다.", code: str = "NOT_FOUND"):
        super().__init__(code, message, 404)


class Conflict(ServiceError):
    def __init__(self, code: str, message: str, extra: dict | None = None):
        super().__init__(code, message, 409, extra)
