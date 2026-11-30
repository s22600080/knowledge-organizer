"""Idempotency-Key 처리. 같은 키+같은 요청이면 저장된 응답을 재생, 다른 요청이면 거부."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from backend.core.hashing import sha256_text
from backend.db.db import connect, tx, utc_now
from backend.services.errors import Conflict, ServiceError

STALE_SECONDS = 120


class IdempotencyStore:
    def __init__(self, db_path):
        self.db_path = db_path

    @staticmethod
    def request_hash(scope: str, payload: dict) -> str:
        return sha256_text(scope + json.dumps(payload, sort_keys=True, ensure_ascii=False))

    def begin(self, key: str, scope: str, req_hash: str):
        """(None, True) = 새 요청 진행 / (응답dict, False) = 재생."""
        if not key or len(key) > 200:
            raise ServiceError("MISSING_IDEMPOTENCY_KEY", "Idempotency-Key 헤더가 필요합니다.", 400)
        conn = connect(self.db_path)
        try:
            with tx(conn):
                row = conn.execute("SELECT * FROM idempotency_keys WHERE key=?", (key,)).fetchone()
                if row is None:
                    conn.execute("INSERT INTO idempotency_keys (key,scope,request_hash,created_at) VALUES (?,?,?,?)", (key, scope, req_hash, utc_now()))
                    return None, True
                if row["request_hash"] != req_hash or row["scope"] != scope:
                    raise Conflict("IDEMPOTENCY_KEY_REUSED", "같은 Idempotency-Key 로 다른 요청이 들어왔습니다.")
                if row["response_json"]:
                    return json.loads(row["response_json"]), False
                age = datetime.now(timezone.utc) - datetime.fromisoformat(row["created_at"])
                if age > timedelta(seconds=STALE_SECONDS):
                    conn.execute("UPDATE idempotency_keys SET created_at=? WHERE key=?", (utc_now(), key))
                    return None, True
                raise Conflict("REQUEST_IN_PROGRESS", "같은 요청이 처리 중입니다.")
        finally:
            conn.close()

    def complete(self, key: str, response: dict) -> None:
        conn = connect(self.db_path)
        try:
            with tx(conn):
                conn.execute("UPDATE idempotency_keys SET response_json=? WHERE key=?", (json.dumps(response, ensure_ascii=False), key))
        finally:
            conn.close()

    def abort(self, key: str) -> None:
        """실패한 요청의 키는 지워 같은 키로 재시도할 수 있게 한다(성공 응답만 재생 대상)."""
        conn = connect(self.db_path)
        try:
            with tx(conn):
                conn.execute("DELETE FROM idempotency_keys WHERE key=? AND response_json IS NULL", (key,))
        finally:
            conn.close()
