"""재시작/수동 복구 (v1.4 6.3 표).

핵심 규칙
- 삭제하는 것은 '저널에 기록된, Vault 내부의 .tmp_ko_ 임시 파일'뿐이다. 최종 파일은 어떤 경우에도 지우거나 덮어쓰지 않는다.
- 최종 파일이 있고 해시가 기대값과 같으면 → DB 반영만 멱등 수행 후 완료.
- 최종 파일이 있고 해시가 다르면 → NEEDS_RECOVERY 로 격리, 자동 조치 없음.
- 시작 시 자동 처리(auto_recover_safe)는 위의 '멱등 완료'만 한다. 나머지는 사용자 선택을 기다린다.
"""
from __future__ import annotations

from pathlib import Path

from backend.core.hashing import sha256_file
from backend.core.path_guard import PathValidationError, resolve_inside_vault, resolve_temp_inside_vault
from backend.db.db import connect, tx, utc_now
from backend.services.create_journal_service import (ACTIVE_JOURNAL, CreateJournalService, JournalSaveError, SimulatedCrash,
                                                     _safe_unlink, complete_operation, force_result_status, log,
                                                     register_document)
from backend.services.errors import Conflict, NotFound, ServiceError
from backend.services.result_service import path_occupied
from backend.core.states import recompute_job


class RecoveryService:
    def __init__(self, db_path, *, blocked_top_dirs=()):
        self.db_path = db_path
        self.journal = CreateJournalService(db_path, blocked_top_dirs=blocked_top_dirs)

    # ------------------------------------------------------------------ 진단
    def _load(self, conn, operation_id: str | None = None):
        sql = """SELECT j.*, v.root_path, v.status AS vault_status, r.status AS result_status
                 FROM operation_journal j
                 LEFT JOIN vaults v ON v.vault_id = j.vault_id
                 LEFT JOIN analysis_results r ON r.result_id = j.result_id
                 WHERE j.status IN ({})""".format(",".join("?" * len(ACTIVE_JOURNAL)))
        params = list(ACTIVE_JOURNAL)
        if operation_id:
            sql += " AND j.operation_id = ?"
            params.append(operation_id)
        return conn.execute(sql + " ORDER BY j.created_at", params).fetchall()

    def _diagnose(self, row) -> dict:
        info = {"operation_id": row["operation_id"], "result_id": row["result_id"], "journal_status": row["status"],
                "result_status": row["result_status"], "target_path": row["target_path"],
                "expected_new_hash": row["expected_new_hash"], "actual_file_hash": None,
                "temp_exists": False, "target_exists": False, "temp_hash_ok": None, "recommended_action": None,
                "auto_safe": False}
        if not row["root_path"] or not Path(row["root_path"]).is_dir():
            info["recommended_action"] = "NEEDS_RECOVERY_VAULT_UNAVAILABLE"
            return info
        root = Path(row["root_path"])
        try:
            target = resolve_inside_vault(root, row["target_path"])
        except PathValidationError:
            info["recommended_action"] = "NEEDS_RECOVERY_INVALID_PATH"
            return info
        temp = resolve_temp_inside_vault(root, row["temp_file_path"] or "")
        info["temp_exists"] = bool(temp and temp.is_file())
        if info["temp_exists"]:
            try:
                info["temp_hash_ok"] = sha256_file(temp) == row["expected_new_hash"]
            except OSError:
                info["temp_hash_ok"] = False
        info["target_exists"] = target.is_file()
        if target.is_file():
            try:
                info["actual_file_hash"] = sha256_file(target)
            except OSError:
                info["actual_file_hash"] = None
        occupied = path_occupied(target.parent, target.name)
        if info["target_exists"] and info["actual_file_hash"] == row["expected_new_hash"]:
            info["recommended_action"] = "IDEMPOTENT_COMPLETE_DB"
            info["auto_safe"] = True
        elif info["target_exists"] or occupied:
            info["recommended_action"] = "NEEDS_RECOVERY_HASH_MISMATCH"
        elif info["temp_exists"] and info["temp_hash_ok"] and row["status"] in ("PREPARED", "TEMP_WRITTEN", "TARGET_VALIDATED"):
            info["recommended_action"] = "RESUME_FROM_TEMP"
        elif info["temp_exists"]:
            info["recommended_action"] = "CLEANUP_TEMP_AND_MARK_FAILED"
        else:
            info["recommended_action"] = "SAFE_RETRY"
        return info

    def inspect_pending_operations(self) -> list[dict]:
        conn = connect(self.db_path)
        try:
            return [self._diagnose(r) for r in self._load(conn)]
        finally:
            conn.close()

    # ------------------------------------------------------------------ 시작 시 자동 처리(무손실 멱등 완료만)
    def auto_recover_safe(self) -> list[dict]:
        out = []
        conn = connect(self.db_path)
        try:
            for r in self._load(conn):
                d = self._diagnose(r)
                if d["auto_safe"]:
                    out.append(self._execute(conn, r, d, "AUTO_SAFE"))
        finally:
            conn.close()
        return out

    # ------------------------------------------------------------------ 사용자 선택 실행
    def execute_recovery(self, operation_id: str, action: str) -> dict:
        if action not in ("AUTO_SAFE", "REJECT_ISOLATE"):
            raise ServiceError("BAD_ACTION", "action 은 AUTO_SAFE 또는 REJECT_ISOLATE 여야 합니다.")
        conn = connect(self.db_path)
        try:
            rows = self._load(conn, operation_id)
            if not rows:
                raise NotFound("복구 대상 저널을 찾을 수 없습니다(이미 처리됐을 수 있습니다).")
            return self._execute(conn, rows[0], self._diagnose(rows[0]), action)
        finally:
            conn.close()

    def _execute(self, conn, row, d: dict, action: str) -> dict:
        opid = row["operation_id"]
        rec = d["recommended_action"]
        root = Path(row["root_path"]) if row["root_path"] else None
        temp = resolve_temp_inside_vault(root, row["temp_file_path"] or "") if root else None

        if action == "REJECT_ISOLATE":
            if rec == "IDEMPOTENT_COMPLETE_DB":
                raise Conflict("ACTION_NOT_ALLOWED", "이 작업이 만든 파일이 이미 있습니다. 안전 복구(AUTO_SAFE)로 완료 처리하세요. 파일은 삭제하지 않습니다.")
            if rec in ("NEEDS_RECOVERY_VAULT_UNAVAILABLE", "NEEDS_RECOVERY_INVALID_PATH"):
                pass  # 임시 파일은 건드리지 않고 기록만 격리
            else:
                _safe_unlink(temp)
            with tx(conn):
                conn.execute("UPDATE operation_journal SET status='ABORTED', error_code='ISOLATED_REJECTED', error_message=?, updated_at=? WHERE operation_id=?",
                             ("사용자 복구 결정: 임시 파일 정리, 최종 파일은 건드리지 않고 결과만 거절", utc_now(), opid))
                force_result_status(conn, row["result_id"], "REJECTED", "복구: 거절 격리")
                job = conn.execute("SELECT job_id FROM analysis_results WHERE result_id=?", (row["result_id"],)).fetchone()["job_id"]
                recompute_job(conn, job)
                log(conn, opid, "RECOVERY", "REJECT_ISOLATE 실행", "WARN")
            return {"operation_id": opid, "outcome": "REJECTED_ISOLATED"}

        # AUTO_SAFE
        if rec == "IDEMPOTENT_COMPLETE_DB":
            target = resolve_inside_vault(root, row["target_path"])
            content = target.read_text(encoding="utf-8")
            with tx(conn):
                register_document(conn, row["vault_id"], row["target_path"], target, content, d["actual_file_hash"])
                conn.execute("UPDATE operation_journal SET status='DB_COMMITTED', actual_file_hash=?, updated_at=? WHERE operation_id=?",
                             (d["actual_file_hash"], utc_now(), opid))
                _safe_unlink(temp)  # 임시 파일 정리(최종 파일이 이미 같은 내용)
                complete_operation(conn, opid)
                log(conn, opid, "RECOVERY", "해시 일치 확인 후 DB 멱등 반영")
            return {"operation_id": opid, "outcome": "IDEMPOTENT_COMPLETED"}

        if rec == "NEEDS_RECOVERY_HASH_MISMATCH":
            with tx(conn):
                conn.execute("UPDATE operation_journal SET status='NEEDS_RECOVERY', actual_file_hash=?, error_code='HASH_MISMATCH', error_message=?, updated_at=? WHERE operation_id=?",
                             (d["actual_file_hash"], "대상 경로의 파일이 기대 해시와 다릅니다. 자동 덮어쓰기·삭제 차단", utc_now(), opid))
                force_result_status(conn, row["result_id"], "NEEDS_RECOVERY", "해시 불일치")
                job = conn.execute("SELECT job_id FROM analysis_results WHERE result_id=?", (row["result_id"],)).fetchone()["job_id"]
                recompute_job(conn, job)
                log(conn, opid, "RECOVERY", "해시 불일치 — 사용자 결정 대기", "ERROR")
            return {"operation_id": opid, "outcome": "NEEDS_RECOVERY"}

        if rec in ("NEEDS_RECOVERY_VAULT_UNAVAILABLE", "NEEDS_RECOVERY_INVALID_PATH"):
            with tx(conn):
                conn.execute("UPDATE operation_journal SET status='NEEDS_RECOVERY', error_code=?, error_message=?, updated_at=? WHERE operation_id=?",
                             (rec, "Vault 또는 경로를 확인할 수 없습니다.", utc_now(), opid))
                force_result_status(conn, row["result_id"], "NEEDS_RECOVERY", rec)
                job = conn.execute("SELECT job_id FROM analysis_results WHERE result_id=?", (row["result_id"],)).fetchone()["job_id"]
                recompute_job(conn, job)
                log(conn, opid, "RECOVERY", rec, "ERROR")
            return {"operation_id": opid, "outcome": rec}

        if rec == "RESUME_FROM_TEMP":
            # 승인 유효성(현재 리비전·해시)은 임시 해시 == expected(승인 해시)로 이미 확인됨. 경로 점유는 재개 중 재검사.
            op = conn.execute("SELECT * FROM operation_journal WHERE operation_id=?", (opid,)).fetchone()
            try:
                res = self.journal._continue_from_temp(conn, op, root, resolve_inside_vault(root, row["target_path"]), lambda s: None)
                return {"operation_id": opid, "outcome": "RESUMED_COMPLETED", **{k: res[k] for k in ("target_path",)}}
            except JournalSaveError as exc:
                return {"operation_id": opid, "outcome": exc.code}

        # CLEANUP_TEMP_AND_MARK_FAILED / SAFE_RETRY
        _safe_unlink(temp)
        with tx(conn):
            conn.execute("UPDATE operation_journal SET status='SAVE_FAILED', error_code='UNCOMMITTED_CLEANED', error_message=?, updated_at=? WHERE operation_id=?",
                         ("저장 전에 중단됨. 임시 파일을 정리했고 기존 파일은 변경되지 않았습니다. 다시 저장할 수 있습니다.", utc_now(), opid))
            force_result_status(conn, row["result_id"], "SAVE_FAILED", "미커밋 정리")
            job = conn.execute("SELECT job_id FROM analysis_results WHERE result_id=?", (row["result_id"],)).fetchone()["job_id"]
            recompute_job(conn, job)
            log(conn, opid, "RECOVERY", "미커밋 상태 정리, 재시도 가능", "WARN")
        return {"operation_id": opid, "outcome": "TEMP_CLEANED_SAVE_FAILED"}
