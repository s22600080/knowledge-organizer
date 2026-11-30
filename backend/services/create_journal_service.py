"""CREATE 저장 엔진 (v1.4 6장).

원칙
- 승인된 새 파일만 만든다. 기존 파일은 절대 덮어쓰거나 삭제하지 않는다.
- 저널 단계: PREPARED → TEMP_WRITTEN → TARGET_VALIDATED → FILE_COMMITTED → DB_COMMITTED → COMPLETED
- 최종 확정은 '덮어쓰기 없는' 방식: os.link(임시, 대상) — 대상이 있으면 FileExistsError.
  hard link 를 쓸 수 없는 Windows 파일 시스템에서만 os.rename(Windows 는 대상이 있으면 실패)으로 대체한다.
  (Windows 실제 동작은 이 개발 환경에서 검증하지 못했다. docs/WINDOWS_CHECKLIST.md 참고.)
- crash_hook(단계명) 은 테스트용: 각 단계 경계에서 SimulatedCrash(BaseException)를 던져 프로세스 종료를 흉내낸다.
"""
from __future__ import annotations

import os
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path

from backend.core.frontmatter import parse_frontmatter
from backend.core.hashing import sha256_bytes, sha256_file, sha256_text
from backend.core.path_guard import (TEMP_PREFIX, PathValidationError, make_path_key, normalize_relative_path,
                                     resolve_inside_vault, resolve_temp_inside_vault)
from backend.core.states import TRANSITIONS, IllegalTransition, recompute_job, transition
from backend.db.db import connect, tx, utc_now
from backend.services.errors import Conflict, NotFound, ServiceError
from backend.services.result_service import path_occupied, safety_check


class SimulatedCrash(BaseException):
    """프로세스 강제 종료 흉내. except Exception 에 잡히지 않도록 BaseException 을 상속한다."""


class JournalSaveError(ServiceError):
    def __init__(self, code: str, message: str, conflict: bool = False, operation_id: str | None = None):
        super().__init__(code, message, 409 if conflict else 400, {"operation_id": operation_id} if operation_id else {})
        self.conflict = conflict
        self.operation_id = operation_id


ACTIVE_JOURNAL = ("PREPARED", "TEMP_WRITTEN", "TARGET_VALIDATED", "FILE_COMMITTED", "DB_COMMITTED", "NEEDS_RECOVERY")


def log(conn, operation_id: str, stage: str, message: str, level: str = "INFO") -> None:
    conn.execute("INSERT INTO operation_logs (log_id,operation_id,stage,level,message,created_at) VALUES (?,?,?,?,?,?)",
                 (str(uuid.uuid4()), operation_id, stage, level, message, utc_now()))


def commit_no_overwrite(temp: Path, target: Path) -> None:
    """target 이 이미 있으면 FileExistsError. 있는 파일을 절대 교체하지 않는다."""
    try:
        os.link(temp, target)
        return
    except FileExistsError:
        raise
    except (OSError, NotImplementedError, AttributeError):
        if os.name != "nt":
            raise
    # Windows 의 hard link 불가 환경: rename 은 대상이 있으면 FileExistsError (os.replace 와 다름)
    os.rename(temp, target)


def _safe_unlink(p: Path | None) -> None:
    if p is None:
        return
    try:
        p.unlink()
    except FileNotFoundError:
        pass
    except OSError:
        pass


def force_result_status(conn, result_id: str, to_status: str, reason: str) -> None:
    """복구/실패 처리에서 현재 상태(SAVING / NEEDS_RECOVERY / SAVE_FAILED)에서 목표 상태로 간다."""
    cur = conn.execute("SELECT status FROM analysis_results WHERE result_id=?", (result_id,)).fetchone()["status"]
    if cur == to_status:
        return
    if (cur, to_status) in TRANSITIONS:
        transition(conn, result_id, to_status, reason=reason)
        return
    # 직접 경로가 없으면 NEEDS_RECOVERY 를 경유 (SAVING→NEEDS_RECOVERY→REJECTED/SAVE_FAILED/SAVED)
    if cur == "SAVING":
        transition(conn, result_id, "NEEDS_RECOVERY", reason=reason)
        transition(conn, result_id, to_status, reason=reason)
        return
    raise IllegalTransition(cur, to_status)


def register_document(conn, vault_id: str, rel_path: str, abs_path: Path, content: str, content_hash: str) -> None:
    """생성된 파일을 documents 인덱스에 멱등 반영한다."""
    st = abs_path.stat()
    fm, _body, _e = parse_frontmatter(content)
    title = (str(fm.get("title")).strip() if fm and fm.get("title") else abs_path.stem)
    ko_id = str(fm.get("ko_id")).strip() if fm and fm.get("ko_id") else None
    key = make_path_key(rel_path)
    parent = rel_path.rsplit("/", 1)[0] if "/" in rel_path else ""
    folder = None
    if parent:
        folder = conn.execute("SELECT folder_id FROM folders WHERE vault_id=? AND path_key=?", (vault_id, make_path_key(parent))).fetchone()
    dup = 0
    if ko_id:
        dup = 1 if conn.execute("SELECT 1 FROM documents WHERE vault_id=? AND ko_id=? AND path_key<>? AND status='ACTIVE'", (vault_id, ko_id, key)).fetchone() else 0
    now = utc_now()
    conn.execute(
        """INSERT INTO documents (document_id,vault_id,folder_id,ko_id,id_conflict,title,path,path_key,content_hash,file_size,modified_at,indexed_at,status)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,'ACTIVE')
           ON CONFLICT(vault_id,path_key) DO UPDATE SET folder_id=excluded.folder_id, ko_id=excluded.ko_id, id_conflict=excluded.id_conflict,
             title=excluded.title, path=excluded.path, content_hash=excluded.content_hash, file_size=excluded.file_size,
             modified_at=excluded.modified_at, indexed_at=excluded.indexed_at, status='ACTIVE'""",
        (str(uuid.uuid4()), vault_id, folder["folder_id"] if folder else None, ko_id, dup, title, rel_path, key, content_hash,
         st.st_size, datetime.fromtimestamp(st.st_mtime, tz=timezone.utc).isoformat(), now))
    folder_row = folder
    if folder_row:
        conn.execute("UPDATE folders SET doc_count=(SELECT COUNT(*) FROM documents d WHERE d.folder_id=folders.folder_id AND d.status='ACTIVE') WHERE folder_id=?",
                     (folder_row["folder_id"],))


def complete_operation(conn, operation_id: str) -> None:
    """저널 COMPLETED + 결과 SAVED + Job 재계산. 이미 완료됐으면 아무것도 하지 않는다(멱등)."""
    op = conn.execute("SELECT status, result_id FROM operation_journal WHERE operation_id=?", (operation_id,)).fetchone()
    if op["status"] == "COMPLETED":
        return
    conn.execute("UPDATE operation_journal SET status='COMPLETED', updated_at=? WHERE operation_id=?", (utc_now(), operation_id))
    force_result_status(conn, op["result_id"], "SAVED", "CREATE 완료")
    job = conn.execute("SELECT job_id FROM analysis_results WHERE result_id=?", (op["result_id"],)).fetchone()["job_id"]
    recompute_job(conn, job)
    log(conn, operation_id, "COMPLETED", "CREATE 완료")


class CreateJournalService:
    def __init__(self, db_path, *, blocked_top_dirs=()):
        self.db_path = db_path
        self.blocked_top_dirs = tuple(blocked_top_dirs)

    # ------------------------------------------------------------------ 진입점
    def execute_create(self, result_id: str, *, crash_hook=None) -> dict:
        hook = crash_hook or (lambda stage: None)
        conn = connect(self.db_path)
        try:
            op, root, content, target_abs = self._prepare(conn, result_id)
            opid = op["operation_id"]
            hook("AFTER_PREPARED")
            try:
                return self._run(conn, op, root, content, target_abs, hook)
            except SimulatedCrash:
                raise
            except OSError as exc:
                self._handle_io_error(conn, opid, exc)
        finally:
            conn.close()


    def _handle_io_error(self, conn, opid: str, exc: OSError) -> None:
        """파일 확정 전의 I/O 오류는 SAVE_FAILED(임시 파일 정리), 확정 이후의 오류는 NEEDS_RECOVERY."""
        op = conn.execute("SELECT * FROM operation_journal WHERE operation_id=?", (opid,)).fetchone()
        detail = f"{type(exc).__name__}: {exc}"
        if op["status"] in ("PREPARED", "TEMP_WRITTEN", "TARGET_VALIDATED"):
            _safe_unlink(Path(op["temp_file_path"]))
            self._fail(conn, opid, "SAVE_FAILED", "IO_ERROR", detail)
            raise JournalSaveError("IO_ERROR", "파일 쓰기에 실패했습니다. 기존 파일은 변경되지 않았습니다. 다시 시도할 수 있습니다.", operation_id=opid) from exc
        with tx(conn):
            self._set_journal(conn, opid, "NEEDS_RECOVERY", error_code="IO_ERROR_AFTER_COMMIT", error_message=detail[:500])
            force_result_status(conn, op["result_id"], "NEEDS_RECOVERY", detail[:200])
            log(conn, opid, op["status"], f"확정 이후 I/O 오류: {detail}", "ERROR")
        raise JournalSaveError("IO_ERROR_AFTER_COMMIT", "파일은 생성됐지만 후속 처리에 실패했습니다. 복구 화면에서 확인하세요.", operation_id=opid) from exc

    # ------------------------------------------------------------------ 1단계: 사전 조건 + PREPARED
    def _prepare(self, conn, result_id: str):
        crash_conflict: JournalSaveError | None = None
        with tx(conn):
            res = conn.execute("SELECT * FROM analysis_results WHERE result_id=?", (result_id,)).fetchone()
            if not res:
                raise NotFound("결과를 찾을 수 없습니다.")
            if res["result_type"] != "CREATE":
                raise ServiceError("PHASE_NOT_SUPPORTED", "1-A 는 CREATE 만 지원합니다.", 501)
            if res["status"] not in ("APPROVED", "SAVE_FAILED"):
                raise Conflict("NOT_SAVABLE", f"{res['status']} 상태에서는 저장할 수 없습니다. 먼저 승인하세요.")
            rev = conn.execute("SELECT * FROM result_revisions WHERE revision_id=?", (res["current_revision_id"],)).fetchone()
            appr = conn.execute(
                "SELECT * FROM approval_records WHERE result_id=? AND action='APPROVE' ORDER BY created_at DESC, rowid DESC LIMIT 1", (result_id,)).fetchone()
            if not appr or appr["revision_id"] != rev["revision_id"]:
                raise Conflict("APPROVAL_MISMATCH", "승인 기록이 현재 리비전과 일치하지 않습니다.")
            content = rev["markdown_content"]
            expected = sha256_text(content)
            if expected != rev["content_hash"] or expected != appr["approved_content_hash"]:
                raise Conflict("HASH_MISMATCH", "승인된 본문 해시와 저장 대상 본문이 일치하지 않습니다.")
            if make_path_key(appr["approved_path"]) != make_path_key(rev["proposed_path"]):
                raise Conflict("PATH_CHANGED", "승인 경로와 리비전 경로가 다릅니다.")
            job = conn.execute("SELECT j.vault_id, j.job_id, v.root_path, v.status FROM jobs j JOIN vaults v ON v.vault_id=j.vault_id WHERE j.job_id=?",
                               (res["job_id"],)).fetchone()
            if job["status"] != "CONNECTED":
                raise Conflict("VAULT_NOT_CONNECTED", "Vault 연결이 해제되어 파일을 만들 수 없습니다.")
            root = Path(job["root_path"])
            if not root.is_dir():
                raise Conflict("VAULT_NOT_FOUND", "Vault 경로를 찾을 수 없습니다.")
            rel = rev["proposed_path"]
            checks = safety_check(root, rel, self.blocked_top_dirs)
            hard = [c for c in checks if not c["ok"] and c["name"] != "TARGET_FREE"]
            if hard:
                raise ServiceError("SAFETY_CHECK_FAILED", "; ".join(f"{c['name']}: {c['detail']}" for c in hard))
            target_abs = resolve_inside_vault(root, rel)
            occupied = path_occupied(target_abs.parent, target_abs.name)

            if res["status"] == "SAVE_FAILED":
                transition(conn, result_id, "SAVING", reason="저장 재시도")
                if occupied:
                    transition(conn, result_id, "CONFLICT", reason="재시도 시 경로 점유")
            elif occupied:
                transition(conn, result_id, "CONFLICT", reason="경로 점유")
            if occupied:
                recompute_job(conn, res["job_id"])
                crash_conflict = JournalSaveError("PATH_OCCUPIED", "대상 경로에 이미 파일이 있습니다. 기존 파일은 변경되지 않았습니다. 새 경로로 리비전을 저장하세요.", conflict=True)
            else:
                opid = str(uuid.uuid4())
                temp = target_abs.parent / f"{TEMP_PREFIX}{opid}.md"
                now = utc_now()
                try:
                    conn.execute(
                        "INSERT INTO operation_journal (operation_id,result_id,approval_id,vault_id,status,target_path,target_path_key,"
                        "temp_file_path,expected_new_hash,created_at,updated_at) VALUES (?,?,?,?,'PREPARED',?,?,?,?,?,?)",
                        (opid, result_id, appr["approval_id"], job["vault_id"], rel, make_path_key(rel), str(temp), expected, now, now))
                except sqlite3.IntegrityError as exc:
                    raise JournalSaveError("PATH_BUSY", "같은 경로 또는 같은 결과에 진행 중인 저장 작업이 있습니다.", conflict=True) from exc
                if res["status"] == "APPROVED":
                    transition(conn, result_id, "SAVING", expected_from="APPROVED", reason="CREATE 저널 시작")
                log(conn, opid, "PREPARED", f"target={rel}")
                recompute_job(conn, res["job_id"])
                op = conn.execute("SELECT * FROM operation_journal WHERE operation_id=?", (opid,)).fetchone()
                return op, root, content, target_abs
        raise crash_conflict  # 트랜잭션 커밋 후 충돌 응답

    # ------------------------------------------------------------------ 2~6단계
    def _set_journal(self, conn, opid: str, status: str, **cols) -> None:
        sets = ["status=?", "updated_at=?"]
        params = [status, utc_now()]
        for k, v in cols.items():
            sets.append(f"{k}=?")
            params.append(v)
        params.append(opid)
        conn.execute(f"UPDATE operation_journal SET {', '.join(sets)} WHERE operation_id=?", params)

    def _fail(self, conn, opid: str, journal_status: str, code: str, message: str, result_to: str | None = None) -> None:
        """저널을 실패 상태로, 결과를 SAVE_FAILED(기본)/CONFLICT 등으로. 임시 파일 정리는 호출자가 이미 했거나 복구가 한다."""
        with tx(conn):
            op = conn.execute("SELECT result_id, temp_file_path, vault_id FROM operation_journal WHERE operation_id=?", (opid,)).fetchone()
            self._set_journal(conn, opid, journal_status, error_code=code, error_message=message[:500])
            to = result_to or ("SAVE_FAILED" if journal_status == "SAVE_FAILED" else "CONFLICT")
            force_result_status(conn, op["result_id"], to, message[:200])
            job = conn.execute("SELECT job_id FROM analysis_results WHERE result_id=?", (op["result_id"],)).fetchone()["job_id"]
            recompute_job(conn, job)
            log(conn, opid, journal_status, f"{code}: {message}"[:500], "ERROR" if journal_status != "ABORTED" else "WARN")

    def _run(self, conn, op, root: Path, content: str, target_abs: Path, hook) -> dict:
        opid = op["operation_id"]
        expected = op["expected_new_hash"]
        temp = Path(op["temp_file_path"])
        data = content.encode("utf-8")
        # 2. 임시 파일 (같은 디렉터리 = 같은 볼륨). 'x' 모드: 이미 있으면 실패.
        with open(temp, "xb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        hook("AFTER_TEMP_FILE")
        with tx(conn):
            self._set_journal(conn, opid, "TEMP_WRITTEN")
            log(conn, opid, "TEMP_WRITTEN", temp.name)
        hook("AFTER_TEMP_WRITTEN")
        return self._continue_from_temp(conn, op, root, target_abs, hook)

    def _continue_from_temp(self, conn, op, root: Path, target_abs: Path, hook) -> dict:
        """3~6단계. 복구의 '임시 파일에서 재개'도 이 함수를 쓴다."""
        opid = op["operation_id"]
        expected = op["expected_new_hash"]
        rel = op["target_path"]
        temp = Path(op["temp_file_path"])
        # 3. 임시 파일 해시 + 최종 경로 재검사
        if sha256_file(temp) != expected:
            _safe_unlink(temp)
            self._fail(conn, opid, "SAVE_FAILED", "TEMP_HASH_MISMATCH", "임시 파일 해시가 기대값과 다릅니다. 임시 파일을 정리했습니다.")
            raise JournalSaveError("TEMP_HASH_MISMATCH", "임시 파일 검증에 실패했습니다.", operation_id=opid)
        try:
            target_abs = resolve_inside_vault(root, rel)
        except PathValidationError as exc:
            _safe_unlink(temp)
            self._fail(conn, opid, "SAVE_FAILED", exc.code, exc.message)
            raise JournalSaveError(exc.code, exc.message, operation_id=opid) from exc
        if path_occupied(target_abs.parent, target_abs.name):
            _safe_unlink(temp)
            self._fail(conn, opid, "ABORTED", "PATH_OCCUPIED", "저장 직전 검사에서 대상 경로가 점유되어 있습니다.", result_to="CONFLICT")
            raise JournalSaveError("PATH_OCCUPIED", "대상 경로가 이미 점유되어 있습니다. 기존 파일은 변경되지 않았습니다.", conflict=True, operation_id=opid)
        with tx(conn):
            self._set_journal(conn, opid, "TARGET_VALIDATED")
            log(conn, opid, "TARGET_VALIDATED", "임시 해시·경로 확인")
        hook("AFTER_TARGET_VALIDATED")
        # 4. 덮어쓰기 없는 최종 생성
        try:
            commit_no_overwrite(temp, target_abs)
        except FileExistsError:
            _safe_unlink(temp)
            self._fail(conn, opid, "ABORTED", "PATH_OCCUPIED", "최종 확정 시점에 파일이 생겼습니다. 덮어쓰지 않았습니다.", result_to="CONFLICT")
            raise JournalSaveError("PATH_OCCUPIED", "최종 확정 직전에 같은 경로에 파일이 생겼습니다. 덮어쓰지 않았습니다.", conflict=True, operation_id=opid)
        hook("AFTER_LINK")
        _safe_unlink(temp)
        actual = sha256_file(target_abs)
        if actual != expected:
            with tx(conn):
                self._set_journal(conn, opid, "NEEDS_RECOVERY", actual_file_hash=actual, error_code="HASH_MISMATCH",
                                  error_message="생성 직후 해시 불일치")
                force_result_status(conn, op["result_id"], "NEEDS_RECOVERY", "생성 직후 해시 불일치")
                log(conn, opid, "FILE_COMMITTED", "해시 불일치 — 자동 조치 없음", "ERROR")
            raise JournalSaveError("HASH_MISMATCH", "생성된 파일 해시가 다릅니다. 복구가 필요합니다.", operation_id=opid)
        with tx(conn):
            self._set_journal(conn, opid, "FILE_COMMITTED", actual_file_hash=actual)
            log(conn, opid, "FILE_COMMITTED", rel)
        hook("AFTER_FILE_COMMITTED")
        # 5. DB 인덱스
        content = target_abs.read_text(encoding="utf-8")
        with tx(conn):
            register_document(conn, op["vault_id"], rel, target_abs, content, actual)
            self._set_journal(conn, opid, "DB_COMMITTED")
            log(conn, opid, "DB_COMMITTED", "documents 반영")
        hook("AFTER_DB_COMMITTED")
        # 6. 완료
        with tx(conn):
            complete_operation(conn, opid)
        return {"operation_id": opid, "result_id": op["result_id"], "status": "SAVED", "target_path": rel,
                "content_hash": actual}
