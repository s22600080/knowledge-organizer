"""분석 결과·리비전·승인 결정. 상태 변경은 전부 states.transition() 을 거친다."""
from __future__ import annotations

import json
import os
import unicodedata
import uuid
from pathlib import Path

from backend.core.hashing import sha256_text
from backend.core.markdown_validator import validate_markdown_draft
from backend.core.path_guard import (PathValidationError, make_path_key, normalize_relative_path,
                                     resolve_inside_vault)
from backend.core.states import IllegalTransition, recompute_job, transition
from backend.db.db import connect, tx, utc_now
from backend.services.errors import Conflict, NotFound, ServiceError


def path_occupied(parent_abs: Path, name: str) -> bool:
    """대소문자·유니코드 정규화 차이까지 같은 이름으로 보고 점유 여부를 확인한다."""
    key = unicodedata.normalize("NFC", name).casefold()
    try:
        for entry in os.listdir(parent_abs):
            if unicodedata.normalize("NFC", entry).casefold() == key:
                return True
    except FileNotFoundError:
        return False
    return False


def safety_check(vault_root: Path, rel_path: str, blocked_top_dirs=()) -> list[dict]:
    """승인 화면에 보여주고, 승인 API 에서도 서버가 다시 실행하는 안전 검사 목록."""
    checks: list[dict] = []

    def add(name, ok, detail=""):
        checks.append({"name": name, "ok": bool(ok), "detail": detail})

    try:
        rel = normalize_relative_path(rel_path)
        add("PATH_VALID", True)
    except PathValidationError as exc:
        add("PATH_VALID", False, f"{exc.code}: {exc.message}")
        return checks
    from backend.core.path_guard import is_blocked_path
    add("PATH_NOT_BLOCKED", not is_blocked_path(rel, blocked_top_dirs), "보호된 폴더입니다." if is_blocked_path(rel, blocked_top_dirs) else "")
    add("VAULT_EXISTS", vault_root.is_dir())
    try:
        target = resolve_inside_vault(vault_root, rel)
        add("INSIDE_VAULT_NO_SYMLINK", True)
    except PathValidationError as exc:
        add("INSIDE_VAULT_NO_SYMLINK", False, f"{exc.code}: {exc.message}")
        return checks
    parent = target.parent
    add("PARENT_FOLDER_EXISTS", parent.is_dir(), "" if parent.is_dir() else "1-A 는 새 폴더를 만들지 않습니다. 기존 폴더를 선택하세요.")
    add("PARENT_WRITABLE", parent.is_dir() and os.access(parent, os.W_OK | os.X_OK))
    add("TARGET_FREE", parent.is_dir() and not path_occupied(parent, target.name),
        "" if not (parent.is_dir() and path_occupied(parent, target.name)) else "같은 이름의 파일/폴더가 이미 있습니다.")
    return checks


class ResultService:
    def __init__(self, db_path, *, blocked_top_dirs=()):
        self.db_path = db_path
        self.blocked_top_dirs = tuple(blocked_top_dirs)

    # ---------- 조회
    def get_result(self, result_id: str) -> dict:
        conn = connect(self.db_path)
        try:
            r = conn.execute(
                """SELECT r.*, rev.revision_no, rev.author_type, rev.proposed_path, rev.markdown_content,
                          rev.content_hash, rev.parent_revision_id, j.vault_id, j.source_id
                   FROM analysis_results r
                   LEFT JOIN result_revisions rev ON rev.revision_id = r.current_revision_id
                   LEFT JOIN jobs j ON j.job_id = r.job_id
                   WHERE r.result_id = ?""", (result_id,)).fetchone()
            if not r:
                raise NotFound("결과를 찾을 수 없습니다.")
            d = dict(r)
            for k in ("validation_errors", "validation_warnings", "similar_docs"):
                d[k] = json.loads(d[k] or "[]")
            return d
        finally:
            conn.close()

    def list_revisions(self, result_id: str) -> list[dict]:
        conn = connect(self.db_path)
        try:
            return [dict(r) for r in conn.execute(
                "SELECT revision_id, revision_no, parent_revision_id, author_type, proposed_path, content_hash, created_at "
                "FROM result_revisions WHERE result_id=? ORDER BY revision_no", (result_id,))]
        finally:
            conn.close()

    # ---------- AI 결과 등록 (파이프라인이 호출)
    def register_ai_result(self, job_id: str, *, markdown: str, path: str, similar_docs: list,
                           recommended_folder_path: str | None, confidence: str | None,
                           extra_warnings: list[str] | None = None) -> str:
        outcome = validate_markdown_draft(path, markdown, blocked_top_dirs=self.blocked_top_dirs,
                                          warnings=(["SIMILAR_DOCS: 유사 문서 후보가 있습니다. 기존 문서는 변경되지 않습니다."] if similar_docs else []) + list(extra_warnings or []))
        rid, rev_id = str(uuid.uuid4()), str(uuid.uuid4())
        now = utc_now()
        conn = connect(self.db_path)
        try:
            with tx(conn):
                conn.execute(
                    "INSERT INTO analysis_results (result_id,job_id,status,target_path,validation_status,validation_errors,"
                    "validation_warnings,similar_docs,recommended_folder_path,confidence,created_at,updated_at) "
                    "VALUES (?,?,'GENERATED',?,?,?,?,?,?,?,?,?)",
                    (rid, job_id, outcome.normalized_path, outcome.status, json.dumps(outcome.errors, ensure_ascii=False),
                     json.dumps(outcome.warnings, ensure_ascii=False), json.dumps(similar_docs, ensure_ascii=False),
                     recommended_folder_path, confidence, now, now))
                conn.execute(
                    "INSERT INTO result_revisions (revision_id,result_id,revision_no,parent_revision_id,author_type,proposed_path,"
                    "markdown_content,content_hash,created_at) VALUES (?,?,1,NULL,'AI',?,?,?,?)",
                    (rev_id, rid, outcome.normalized_path, markdown, sha256_text(markdown), now))
                conn.execute("UPDATE analysis_results SET current_revision_id=? WHERE result_id=?", (rev_id, rid))
                if outcome.status != "FAILED":
                    transition(conn, rid, "REVIEW_REQUIRED", reason="AI 초안 검증 통과")
                recompute_job(conn, job_id)
            return rid
        finally:
            conn.close()

    # ---------- 사용자 리비전
    def add_user_revision(self, result_id: str, base_revision_id: str, proposed_path: str, markdown: str) -> dict:
        if not markdown or not markdown.strip():
            raise ServiceError("EMPTY_CONTENT", "본문이 비어 있습니다.")
        outcome = validate_markdown_draft(proposed_path, markdown, blocked_top_dirs=self.blocked_top_dirs)
        new_hash = sha256_text(markdown)
        conn = connect(self.db_path)
        try:
            with tx(conn):
                res = conn.execute("SELECT job_id, status, current_revision_id FROM analysis_results WHERE result_id=?", (result_id,)).fetchone()
                if not res:
                    raise NotFound("결과를 찾을 수 없습니다.")
                if res["current_revision_id"] != base_revision_id:
                    raise Conflict("REVISION_CONFLICT", "기준 리비전이 최신 상태와 다릅니다. 새로고침하세요.")
                if res["status"] in ("SAVING", "SAVED", "REJECTED", "NEEDS_RECOVERY"):
                    raise Conflict("RESULT_LOCKED", f"{res['status']} 상태의 결과는 편집할 수 없습니다.")
                cur_rev = conn.execute("SELECT proposed_path, content_hash FROM result_revisions WHERE revision_id=?", (base_revision_id,)).fetchone()
                if cur_rev["content_hash"] == new_hash and cur_rev["proposed_path"] == outcome.normalized_path:
                    raise Conflict("NO_CHANGE", "변경된 내용이 없습니다.")
                next_no = conn.execute("SELECT COALESCE(MAX(revision_no),0)+1 FROM result_revisions WHERE result_id=?", (result_id,)).fetchone()[0]
                rev_id = str(uuid.uuid4())
                conn.execute(
                    "INSERT INTO result_revisions (revision_id,result_id,revision_no,parent_revision_id,author_type,proposed_path,markdown_content,content_hash,created_at) "
                    "VALUES (?,?,?,?,'USER',?,?,?,?)",
                    (rev_id, result_id, next_no, base_revision_id, outcome.normalized_path, markdown, new_hash, utc_now()))
                extra = {"current_revision_id": rev_id, "target_path": outcome.normalized_path,
                         "validation_status": outcome.status,
                         "validation_errors": json.dumps(outcome.errors, ensure_ascii=False),
                         "validation_warnings": json.dumps(outcome.warnings, ensure_ascii=False)}
                transition(conn, result_id, "EDITED", reason=f"사용자 리비전 {next_no}", extra_set=extra)
                final = "EDITED"
                if outcome.status != "FAILED":
                    transition(conn, result_id, "REVIEW_REQUIRED", reason="수정 리비전 검증 통과")
                    final = "REVIEW_REQUIRED"
                recompute_job(conn, res["job_id"])
            return {"result_id": result_id, "revision_id": rev_id, "revision_no": next_no,
                    "proposed_path": outcome.normalized_path, "content_hash": new_hash, "status": final,
                    "validation_status": outcome.status, "validation_errors": outcome.errors,
                    "validation_warnings": outcome.warnings}
        except IllegalTransition as exc:
            raise Conflict("ILLEGAL_TRANSITION", str(exc)) from exc
        finally:
            conn.close()

    # ---------- 결정
    def _vault_root(self, conn, job_id: str) -> tuple[Path, str]:
        v = conn.execute("SELECT v.root_path, v.status FROM jobs j JOIN vaults v ON v.vault_id=j.vault_id WHERE j.job_id=?", (job_id,)).fetchone()
        if not v:
            raise NotFound("Vault 정보를 찾을 수 없습니다.")
        return Path(v["root_path"]), v["status"]

    def approve(self, result_id: str, revision_id: str, approved_path: str, client_content_hash: str | None = None) -> dict:
        conn = connect(self.db_path)
        try:
            with tx(conn):
                res = conn.execute("SELECT * FROM analysis_results WHERE result_id=?", (result_id,)).fetchone()
                if not res:
                    raise NotFound("결과를 찾을 수 없습니다.")
                if res["current_revision_id"] != revision_id:
                    raise Conflict("REVISION_MISMATCH", "현재 활성 리비전이 아닙니다.")
                if res["status"] != "REVIEW_REQUIRED":
                    raise Conflict("NOT_APPROVABLE", f"{res['status']} 상태에서는 승인할 수 없습니다.")
                rev = conn.execute("SELECT * FROM result_revisions WHERE revision_id=? AND result_id=?", (revision_id, result_id)).fetchone()
                if not rev:
                    raise NotFound("리비전을 찾을 수 없습니다.", "REVISION_NOT_FOUND")
                server_hash = sha256_text(rev["markdown_content"])
                if server_hash != rev["content_hash"]:
                    raise ServiceError("REVISION_INTEGRITY_ERROR", "저장된 리비전 해시가 일치하지 않습니다.", 500)
                if client_content_hash and client_content_hash != server_hash:
                    raise Conflict("HASH_MISMATCH", "편집기 본문이 서버 리비전과 다릅니다. 먼저 새 리비전을 저장하세요.")
                # 서버가 직접 재검증 (클라이언트가 보낸 검증 상태를 신뢰하지 않음)
                outcome = validate_markdown_draft(rev["proposed_path"], rev["markdown_content"], blocked_top_dirs=self.blocked_top_dirs)
                if outcome.status == "FAILED":
                    raise ServiceError("VALIDATION_FAILED", "검증을 통과하지 못한 리비전은 승인할 수 없습니다: " + "; ".join(outcome.errors))
                try:
                    approved_norm = normalize_relative_path(approved_path)
                except PathValidationError as exc:
                    raise ServiceError(exc.code, exc.message) from exc
                if make_path_key(approved_norm) != make_path_key(rev["proposed_path"]):
                    raise Conflict("PATH_CHANGED", "승인 경로가 리비전 경로와 다릅니다. 경로를 바꾸려면 새 리비전을 저장하세요.")
                root, vstatus = self._vault_root(conn, res["job_id"])
                if vstatus != "CONNECTED":
                    raise Conflict("VAULT_NOT_CONNECTED", "Vault 가 연결되어 있지 않아 승인할 수 없습니다.")
                checks = safety_check(root, rev["proposed_path"], self.blocked_top_dirs)
                hard = [c for c in checks if not c["ok"] and c["name"] not in ("TARGET_FREE",)]
                if hard:
                    raise ServiceError("SAFETY_CHECK_FAILED", "; ".join(f"{c['name']}: {c['detail']}" for c in hard))
                aid = str(uuid.uuid4())
                conn.execute("INSERT INTO approval_records (approval_id,result_id,revision_id,action,approved_path,approved_content_hash,created_at) "
                             "VALUES (?,?,?,'APPROVE',?,?,?)", (aid, result_id, revision_id, rev["proposed_path"], server_hash, utc_now()))
                transition(conn, result_id, "APPROVED", expected_from="REVIEW_REQUIRED", reason="사용자 승인")
                recompute_job(conn, res["job_id"])
            return {"result_id": result_id, "approval_id": aid, "status": "APPROVED", "approved_content_hash": server_hash}
        except IllegalTransition as exc:
            raise Conflict("ILLEGAL_TRANSITION", str(exc)) from exc
        finally:
            conn.close()

    def _decide(self, result_id: str, revision_id: str, action: str, to_status: str, allowed_from: tuple, note: str | None):
        conn = connect(self.db_path)
        try:
            with tx(conn):
                res = conn.execute("SELECT job_id, status, current_revision_id FROM analysis_results WHERE result_id=?", (result_id,)).fetchone()
                if not res:
                    raise NotFound("결과를 찾을 수 없습니다.")
                if res["current_revision_id"] != revision_id:
                    raise Conflict("REVISION_MISMATCH", "현재 활성 리비전이 아닙니다.")
                if res["status"] not in allowed_from:
                    raise Conflict("ILLEGAL_TRANSITION", f"{res['status']} 상태에서는 {action} 할 수 없습니다.")
                rev = conn.execute("SELECT content_hash FROM result_revisions WHERE revision_id=?", (revision_id,)).fetchone()
                aid = str(uuid.uuid4())
                conn.execute("INSERT INTO approval_records (approval_id,result_id,revision_id,action,approved_path,approved_content_hash,note,created_at) "
                             "VALUES (?,?,?,?,NULL,?,?,?)", (aid, result_id, revision_id, action, rev["content_hash"], note, utc_now()))
                transition(conn, result_id, to_status, reason=f"사용자 {action}")
                recompute_job(conn, res["job_id"])
            return {"result_id": result_id, "approval_id": aid, "status": to_status}
        except IllegalTransition as exc:
            raise Conflict("ILLEGAL_TRANSITION", str(exc)) from exc
        finally:
            conn.close()

    def reject(self, result_id: str, revision_id: str, note: str | None = None) -> dict:
        return self._decide(result_id, revision_id, "REJECT", "REJECTED",
                            ("GENERATED", "EDITED", "REVIEW_REQUIRED", "DEFERRED", "CONFLICT", "SAVE_FAILED", "NEEDS_REANALYSIS"), note)

    def defer(self, result_id: str, revision_id: str, note: str | None = None) -> dict:
        return self._decide(result_id, revision_id, "DEFER", "DEFERRED", ("REVIEW_REQUIRED",), note)

    def resume_deferred(self, result_id: str) -> dict:
        conn = connect(self.db_path)
        try:
            with tx(conn):
                res = conn.execute("SELECT job_id FROM analysis_results WHERE result_id=?", (result_id,)).fetchone()
                if not res:
                    raise NotFound("결과를 찾을 수 없습니다.")
                transition(conn, result_id, "REVIEW_REQUIRED", expected_from="DEFERRED", reason="보류 해제")
                recompute_job(conn, res["job_id"])
            return {"result_id": result_id, "status": "REVIEW_REQUIRED"}
        except IllegalTransition as exc:
            raise Conflict("ILLEGAL_TRANSITION", str(exc)) from exc
        finally:
            conn.close()
