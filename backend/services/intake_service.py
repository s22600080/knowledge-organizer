"""원본 입력(TXT/붙여넣기) 저장과 Job 생성."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from backend.core.hashing import sha256_text
from backend.db.db import connect, tx, utc_now
from backend.services.errors import Conflict, NotFound, ServiceError


def decode_bytes(data: bytes) -> tuple[str, str]:
    """TXT 바이트 → (텍스트, 감지 인코딩). utf-8(BOM 포함) 우선, 실패 시 cp949(한국어 Windows 메모장)."""
    if not data:
        raise ServiceError("EMPTY_FILE", "빈 파일입니다.")
    if b"\x00" in data:
        raise ServiceError("BINARY_FILE", "텍스트 파일이 아닌 것으로 보입니다(NUL 바이트).")
    for enc, label in (("utf-8-sig", "utf-8"), ("cp949", "cp949")):
        try:
            return data.decode(enc), label
        except UnicodeDecodeError:
            continue
    raise ServiceError("ENCODING_ERROR", "UTF-8 또는 CP949 로 해석할 수 없습니다.")


def normalize_text(raw: str) -> str:
    return raw.replace("\r\n", "\n").replace("\r", "\n").strip()


class IntakeService:
    def __init__(self, db_path, *, max_chars: int, max_bytes: int, monthly_token_limit: int = 0):
        self.db_path = db_path
        self.max_chars = max_chars
        self.max_bytes = max_bytes
        self.monthly_token_limit = monthly_token_limit

    def save_source(self, vault_id: str, input_type: str, filename: str | None, raw_text: str,
                    encoding: str = "utf-8") -> dict:
        if input_type not in ("TXT", "PASTE"):
            raise ServiceError("BAD_INPUT_TYPE", "input_type 은 TXT 또는 PASTE 여야 합니다.")
        normalized = normalize_text(raw_text)
        if not normalized:
            raise ServiceError("EMPTY_TEXT", "공백만 있는 본문은 입력할 수 없습니다.")
        if len(normalized) > self.max_chars:
            raise ServiceError("TEXT_TOO_LONG", f"본문이 {self.max_chars:,}자를 넘습니다. 나눠서 입력하세요.", 413)
        if len(raw_text.encode("utf-8")) > self.max_bytes:
            raise ServiceError("TEXT_TOO_LARGE", "입력 크기 제한을 넘었습니다.", 413)
        content_hash = sha256_text(normalized)
        conn = connect(self.db_path)
        try:
            with tx(conn):
                if not conn.execute("SELECT 1 FROM vaults WHERE vault_id=?", (vault_id,)).fetchone():
                    raise NotFound("대상 Vault 를 찾을 수 없습니다.", "VAULT_NOT_FOUND")
                ex = conn.execute("SELECT source_id, created_at FROM sources WHERE vault_id=? AND content_hash=? "
                                  "ORDER BY created_at DESC LIMIT 1", (vault_id, content_hash)).fetchone()
                if ex:
                    jobs = [r["job_id"] for r in conn.execute("SELECT job_id FROM jobs WHERE source_id=?", (ex["source_id"],))]
                    return {"source_id": ex["source_id"], "content_hash": content_hash, "is_duplicate": True,
                            "existing_job_ids": jobs, "created_at": ex["created_at"]}
                sid = str(uuid.uuid4())
                now = utc_now()
                conn.execute(
                    "INSERT INTO sources (source_id,vault_id,input_type,filename,raw_text,normalized_text,content_hash,encoding,status,created_at) "
                    "VALUES (?,?,?,?,?,?,?,?,'STORED',?)",
                    (sid, vault_id, input_type, filename, raw_text, normalized, content_hash, encoding, now))
                return {"source_id": sid, "content_hash": content_hash, "is_duplicate": False,
                        "existing_job_ids": [], "created_at": now}
        finally:
            conn.close()

    def tokens_used_this_month(self, conn=None) -> int:
        own = conn is None
        conn = conn or connect(self.db_path)
        try:
            start = datetime.now(timezone.utc).strftime("%Y-%m-01")
            r = conn.execute("SELECT COALESCE(SUM(input_tokens+output_tokens),0) FROM ai_usage WHERE created_at >= ?", (start,)).fetchone()
            return int(r[0])
        finally:
            if own:
                conn.close()

    def create_job(self, source_id: str, vault_id: str, title_hint: str | None = None,
                   target_folder_id: str | None = None, *, enforce_budget: bool = True) -> dict:
        conn = connect(self.db_path)
        try:
            with tx(conn):
                src = conn.execute("SELECT source_id FROM sources WHERE source_id=? AND vault_id=?", (source_id, vault_id)).fetchone()
                if not src:
                    raise NotFound("원본 자료를 찾을 수 없습니다.", "SOURCE_NOT_FOUND")
                v = conn.execute("SELECT status FROM vaults WHERE vault_id=?", (vault_id,)).fetchone()
                if not v or v["status"] != "CONNECTED":
                    raise Conflict("VAULT_NOT_CONNECTED", "Vault 가 연결되어 있지 않습니다.")
                if target_folder_id:
                    f = conn.execute("SELECT is_deleted FROM folders WHERE folder_id=? AND vault_id=?", (target_folder_id, vault_id)).fetchone()
                    if not f or f["is_deleted"]:
                        raise NotFound("선택한 폴더가 없습니다. 다시 스캔하세요.", "FOLDER_NOT_FOUND")
                if enforce_budget and self.monthly_token_limit > 0:
                    used = self.tokens_used_this_month(conn)
                    if used >= self.monthly_token_limit:
                        raise ServiceError("BUDGET_EXCEEDED", f"월 사용 한도({self.monthly_token_limit:,} 토큰)에 도달했습니다.", 429)
                jid = str(uuid.uuid4())
                now = utc_now()
                conn.execute("INSERT INTO jobs (job_id,source_id,vault_id,status,current_stage,progress,title_hint,target_folder_id,created_at,updated_at) "
                             "VALUES (?,?,?,'UPLOADED','Queued',0,?,?,?,?)",
                             (jid, source_id, vault_id, (title_hint or None), target_folder_id, now, now))
                return {"job_id": jid, "status": "UPLOADED", "progress": 0}
        finally:
            conn.close()
