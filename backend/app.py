"""HTTP 와 무관한 API 동작 계층. FastAPI(main.py)는 이 클래스를 얇게 감싼다.

모든 메서드는 dict 를 돌려주거나 ServiceError(status_code 포함)를 던진다.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Callable

from backend.ai.client import AnthropicClient, LLMClient, LLMError
from backend.ai.heuristic import HeuristicClient
from backend.ai.pipeline import AnalysisPipeline
from backend.core.config import AppConfig
from backend.core.hashing import sha256_text
from backend.core.path_guard import PathValidationError, make_path_key, resolve_inside_vault
from backend.core.security import LocalSessionSecurity
from backend.db.db import connect, init_db, tx, utc_now
from backend.services.backup_service import backup_database
from backend.services.create_journal_service import CreateJournalService, JournalSaveError
from backend.services.errors import Conflict, NotFound, ServiceError
from backend.services.idempotency import IdempotencyStore
from backend.services.intake_service import IntakeService, decode_bytes
from backend.services.recovery_service import RecoveryService
from backend.services.result_service import ResultService, safety_check
from backend.services.vault_finder import find_vaults
from backend.services.vault_scanner_service import VaultScannerService

MAX_PREVIEW_BYTES = 200 * 1024


def build_client(config: AppConfig) -> LLMClient:
    if config.llm_provider == "anthropic":
        return AnthropicClient()
    return HeuristicClient()


class Api:
    def __init__(self, config: AppConfig, *, client: LLMClient | None = None,
                 submit: Callable[[Callable, tuple], None] | None = None):
        self.config = config
        self.client = client or build_client(config)
        self.submit = submit or (lambda fn, args: fn(*args))
        self.security = LocalSessionSecurity(config)
        self.db = config.db_path
        init_db(self.db, config.migration_path)
        (config.project_root / "logs").mkdir(parents=True, exist_ok=True)
        self.scanner = VaultScannerService(self.db, system_excluded_dirs=config.system_excluded_dirs,
                                           blocked_top_dirs=config.blocked_top_dirs,
                                           ai_excluded_top_dirs=config.ai_excluded_top_dirs,
                                           extra_excluded_abs=(config.project_root,))
        self.intake = IntakeService(self.db, max_chars=config.max_source_chars, max_bytes=config.max_source_bytes,
                                    monthly_token_limit=config.monthly_token_limit)
        self.results = ResultService(self.db, blocked_top_dirs=config.blocked_top_dirs)
        self.journal = CreateJournalService(self.db, blocked_top_dirs=config.blocked_top_dirs)
        self.recovery = RecoveryService(self.db, blocked_top_dirs=config.blocked_top_dirs)
        self.idem = IdempotencyStore(self.db)
        self.pipeline = AnalysisPipeline(self.db, client=self.client, model_small=config.model_small,
                                         model_strong=config.model_strong, blocked_top_dirs=config.blocked_top_dirs,
                                         batch_mode=config.batch_mode)

    # ---------------------------------------------------------------- 시작 시 점검
    def startup(self) -> dict:
        """중단된 Job 을 실패로 표시(재시도 가능)하고, 무손실 복구만 자동 수행한다."""
        conn = connect(self.db)
        try:
            with tx(conn):
                n = conn.execute("UPDATE jobs SET status='FAILED', error_code='INTERRUPTED', "
                                 "error_message='서버가 재시작되어 분석이 중단되었습니다. 재시도하세요.', updated_at=? "
                                 "WHERE status IN ('ANALYZING','UPLOADED')", (utc_now(),)).rowcount
        finally:
            conn.close()
        auto = self.recovery.auto_recover_safe()
        return {"interrupted_jobs": n, "auto_recovered": auto, "pending": self.recovery.inspect_pending_operations()}

    # ---------------------------------------------------------------- 시스템
    def health(self) -> dict:
        conn = connect(self.db)
        try:
            v = conn.execute("SELECT vault_id,name,status,last_scanned_at FROM vaults LIMIT 1").fetchone()
            warn = conn.execute("SELECT code, COUNT(*) c FROM scan_warnings GROUP BY code").fetchall()
        finally:
            conn.close()
        return {"status": "ok", "phase": "1-A", "generator_mode": "LLM" if self.client.is_llm else "HEURISTIC_NO_LLM",
                "llm_provider": self.client.name,
                "models": {"small": self.config.model_small, "strong": self.config.model_strong} if self.client.is_llm else None,
                "batch_mode": self.config.batch_mode,
                "vault": dict(v) if v else None, "scan_warnings": {r["code"]: r["c"] for r in warn},
                "pending_recovery": len(self.recovery.inspect_pending_operations())}

    def recovery_list(self) -> dict:
        p = self.recovery.inspect_pending_operations()
        return {"pending_count": len(p), "pending": p}

    def recovery_run(self, operation_id: str, action: str) -> dict:
        return self.recovery.execute_recovery(operation_id, action)

    def backup(self) -> dict:
        return backup_database(self.db, self.config.backup_dir, self.config.backup_keep_daily)

    def usage(self) -> dict:
        conn = connect(self.db)
        try:
            used = self.intake.tokens_used_this_month(conn)
            rows = conn.execute("SELECT stage, model, mode, SUM(input_tokens) i, SUM(output_tokens) o FROM ai_usage "
                                "WHERE created_at >= strftime('%Y-%m-01','now') GROUP BY stage, model, mode").fetchall()
        finally:
            conn.close()
        return {"month_tokens": used, "limit": self.config.monthly_token_limit,
                "by_stage": [dict(r) for r in rows], "note": "토큰 수는 API 응답 기준 실제 사용량이며 비용이 아닙니다."}

    # ---------------------------------------------------------------- Vault
    def vault_connect(self, vault_id: str, name: str, root_path: str) -> dict:
        r = self.scanner.connect_and_scan(vault_id, name, root_path)
        r["app_inside_vault"] = self._app_inside(root_path)
        return r

    def _app_inside(self, root_path: str) -> bool:
        try:
            Path(os.path.realpath(self.config.project_root)).relative_to(Path(os.path.realpath(root_path)))
            return True
        except ValueError:
            return False

    def vaults_list(self) -> dict:
        conn = connect(self.db)
        try:
            return {"vaults": [dict(r) for r in conn.execute("SELECT vault_id,name,status,last_scanned_at FROM vaults")]}
        finally:
            conn.close()

    def vault_candidates(self) -> dict:
        return {"candidates": find_vaults()}

    def vault_rescan(self, vault_id: str) -> dict:
        """읽기 전용 재인덱싱. 저장된 경로를 그대로 다시 스캔한다(경로를 새로 받지 않는다)."""
        conn = connect(self.db)
        try:
            v = conn.execute("SELECT name, root_path, status FROM vaults WHERE vault_id=?", (vault_id,)).fetchone()
        finally:
            conn.close()
        if not v:
            raise NotFound("Vault 를 찾을 수 없습니다.")
        if v["status"] == "DISCONNECTED":
            raise Conflict("VAULT_NOT_CONNECTED", "연결이 해제된 Vault 입니다. 다시 연결하세요.")
        return self.scanner.connect_and_scan(vault_id, v["name"], v["root_path"])

    def vault_disconnect(self, vault_id: str) -> dict:
        conn = connect(self.db)
        try:
            with tx(conn):
                n = conn.execute("UPDATE vaults SET status='DISCONNECTED', updated_at=? WHERE vault_id=?", (utc_now(), vault_id)).rowcount
        finally:
            conn.close()
        if not n:
            raise NotFound("Vault 를 찾을 수 없습니다.")
        return {"vault_id": vault_id, "status": "DISCONNECTED"}

    def vault_status(self, vault_id: str) -> dict:
        conn = connect(self.db)
        try:
            v = conn.execute("SELECT vault_id,name,status,last_scanned_at FROM vaults WHERE vault_id=?", (vault_id,)).fetchone()
            if not v:
                raise NotFound("Vault 를 찾을 수 없습니다.")
            w = [dict(r) for r in conn.execute("SELECT code,path,detail FROM scan_warnings WHERE vault_id=? LIMIT 100", (vault_id,))]
            return {**dict(v), "warnings": w}
        finally:
            conn.close()

    def folders(self, vault_id: str) -> dict:
        conn = connect(self.db)
        try:
            rows = conn.execute("SELECT folder_id,name,path,ai_excluded,doc_count FROM folders WHERE vault_id=? AND is_deleted=0 ORDER BY path", (vault_id,)).fetchall()
            return {"folders": [dict(r) for r in rows]}
        finally:
            conn.close()

    def documents(self, vault_id: str, q: str | None = None, limit: int = 100) -> dict:
        limit = max(1, min(int(limit), 500))
        conn = connect(self.db)
        try:
            if q:
                like = "%" + q.replace("%", "").replace("_", "") + "%"
                rows = conn.execute("SELECT document_id,title,path,status,id_conflict,modified_at FROM documents WHERE vault_id=? AND (title LIKE ? OR path LIKE ?) ORDER BY path LIMIT ?", (vault_id, like, like, limit)).fetchall()
            else:
                rows = conn.execute("SELECT document_id,title,path,status,id_conflict,modified_at FROM documents WHERE vault_id=? ORDER BY path LIMIT ?", (vault_id, limit)).fetchall()
            return {"documents": [dict(r) for r in rows]}
        finally:
            conn.close()

    def document_preview(self, document_id: str) -> dict:
        conn = connect(self.db)
        try:
            d = conn.execute("SELECT d.*, v.root_path FROM documents d JOIN vaults v ON v.vault_id=d.vault_id WHERE d.document_id=?", (document_id,)).fetchone()
        finally:
            conn.close()
        if not d:
            raise NotFound("문서를 찾을 수 없습니다.")
        try:
            p = resolve_inside_vault(Path(d["root_path"]), d["path"])
            if not p.is_file():
                raise NotFound("파일이 더 이상 없습니다. 다시 스캔하세요.", "FILE_MISSING")
            data = p.read_bytes()[:MAX_PREVIEW_BYTES]
        except PathValidationError as exc:
            raise ServiceError(exc.code, exc.message) from exc
        return {"document_id": document_id, "path": d["path"], "title": d["title"], "read_only": True,
                "truncated": p.stat().st_size > MAX_PREVIEW_BYTES, "text": data.decode("utf-8", errors="replace")}

    # ---------------------------------------------------------------- Source / Job
    def source_create(self, vault_id: str, input_type: str, filename: str | None, raw_text: str) -> dict:
        return self.intake.save_source(vault_id, input_type, filename, raw_text)

    def source_upload_txt(self, vault_id: str, filename: str, data: bytes) -> dict:
        if not (filename or "").lower().endswith(".txt"):
            raise ServiceError("UNSUPPORTED_FILE_TYPE", ".txt 파일만 지원합니다.")
        if len(data) > self.config.max_source_bytes:
            raise ServiceError("FILE_TOO_LARGE", f"{self.config.max_source_bytes // (1024 * 1024)}MB 를 넘는 파일입니다.", 413)
        text, enc = decode_bytes(data)
        r = self.intake.save_source(vault_id, "TXT", filename, text, enc)
        r["encoding"] = enc
        return r

    def source_get(self, source_id: str) -> dict:
        conn = connect(self.db)
        try:
            s = conn.execute("SELECT source_id,vault_id,input_type,filename,content_hash,encoding,status,created_at,LENGTH(normalized_text) chars FROM sources WHERE source_id=?", (source_id,)).fetchone()
            if not s:
                raise NotFound("원본을 찾을 수 없습니다.")
            return dict(s)
        finally:
            conn.close()

    def job_create(self, source_id: str, vault_id: str, title_hint: str | None = None, target_folder_id: str | None = None) -> dict:
        job = self.intake.create_job(source_id, vault_id, title_hint, target_folder_id)
        if self.config.batch_mode:
            job["queued_for_batch"] = True      # Batch 모드: 모아서 run_batch() 로 한 번에 보낸다
        else:
            self.submit(self._run_job, (job["job_id"],))
        return job

    def run_batch(self) -> dict:
        """대기(UPLOADED) 중인 모든 Job 을 단계별 Batch 로 분석한다(KO_BATCH_MODE=1 일 때만)."""
        if not self.config.batch_mode:
            raise Conflict("BATCH_MODE_OFF", "Batch 모드가 꺼져 있습니다(KO_BATCH_MODE=1).")
        conn = connect(self.db)
        try:
            ids = [r["job_id"] for r in conn.execute("SELECT job_id FROM jobs WHERE status='UPLOADED' ORDER BY created_at")]
        finally:
            conn.close()
        if ids:
            self.submit(self._run_batch, (ids,))
        return {"queued": len(ids), "job_ids": ids}

    def _run_batch(self, job_ids: list) -> None:
        self.pipeline.run_jobs_batch(job_ids)

    def _run_job(self, job_id: str) -> None:
        self.pipeline.run_job(job_id)

    def job_get(self, job_id: str) -> dict:
        conn = connect(self.db)
        try:
            j = conn.execute("SELECT * FROM jobs WHERE job_id=?", (job_id,)).fetchone()
            if not j:
                raise NotFound("작업을 찾을 수 없습니다.")
            return dict(j)
        finally:
            conn.close()

    def jobs_list(self, status: str | None = None, limit: int = 50) -> dict:
        conn = connect(self.db)
        try:
            if status:
                rows = conn.execute("SELECT job_id,status,current_stage,progress,error_code,created_at FROM jobs WHERE status=? ORDER BY created_at DESC LIMIT ?", (status, limit)).fetchall()
            else:
                rows = conn.execute("SELECT job_id,status,current_stage,progress,error_code,created_at FROM jobs ORDER BY created_at DESC LIMIT ?", (limit,)).fetchall()
            return {"jobs": [dict(r) for r in rows]}
        finally:
            conn.close()

    def job_cancel(self, job_id: str) -> dict:
        conn = connect(self.db)
        try:
            with tx(conn):
                j = conn.execute("SELECT status FROM jobs WHERE job_id=?", (job_id,)).fetchone()
                if not j:
                    raise NotFound("작업을 찾을 수 없습니다.")
                if j["status"] not in ("UPLOADED", "ANALYZING"):
                    raise Conflict("NOT_CANCELLABLE", f"{j['status']} 상태의 작업은 취소할 수 없습니다. 저장 중인 파일 작업은 저널 규칙을 따릅니다.")
                conn.execute("UPDATE jobs SET cancel_requested=1, updated_at=? WHERE job_id=?", (utc_now(), job_id))
            return {"job_id": job_id, "cancel_requested": True}
        finally:
            conn.close()

    def job_retry(self, job_id: str) -> dict:
        conn = connect(self.db)
        try:
            with tx(conn):
                j = conn.execute("SELECT status, error_code FROM jobs WHERE job_id=?", (job_id,)).fetchone()
                if not j:
                    raise NotFound("작업을 찾을 수 없습니다.")
                if j["status"] not in ("FAILED", "CANCELLED"):
                    raise Conflict("NOT_RETRYABLE", f"{j['status']} 상태의 작업은 재시도할 수 없습니다.")
                if conn.execute("SELECT 1 FROM analysis_results WHERE job_id=?", (job_id,)).fetchone():
                    raise Conflict("RESULT_EXISTS", "이미 결과가 있는 작업은 재시도할 수 없습니다(결과 중복 방지).")
                conn.execute("UPDATE jobs SET status='UPLOADED', current_stage='Queued', progress=0, cancel_requested=0, error_code=NULL, "
                             "error_message=NULL, retry_count=retry_count+1, completed_at=NULL, updated_at=? WHERE job_id=?", (utc_now(), job_id))
        finally:
            conn.close()
        if not self.config.batch_mode:
            self.submit(self._run_job, (job_id,))
        return {"job_id": job_id, "status": "UPLOADED"}

    def job_results(self, job_id: str) -> dict:
        conn = connect(self.db)
        try:
            ids = [r["result_id"] for r in conn.execute("SELECT result_id FROM analysis_results WHERE job_id=? ORDER BY created_at", (job_id,))]
        finally:
            conn.close()
        return {"job_id": job_id, "results": [self.result_get(i) for i in ids]}

    # ---------------------------------------------------------------- Result
    def result_get(self, result_id: str, with_checks: bool = True) -> dict:
        r = self.results.get_result(result_id)
        if with_checks and r["status"] in ("REVIEW_REQUIRED", "APPROVED", "CONFLICT", "SAVE_FAILED", "EDITED", "GENERATED", "DEFERRED"):
            conn = connect(self.db)
            try:
                v = conn.execute("SELECT root_path, status FROM vaults WHERE vault_id=?", (r["vault_id"],)).fetchone()
            finally:
                conn.close()
            checks = safety_check(Path(v["root_path"]), r["proposed_path"], self.config.blocked_top_dirs) if v else []
            r["safety_checks"] = checks
            r["safety_checked_at"] = utc_now()
            r["vault_status"] = v["status"] if v else None
        return r

    def revision_create(self, result_id: str, base_revision_id: str, proposed_path: str, markdown_content: str) -> dict:
        return self.results.add_user_revision(result_id, base_revision_id, proposed_path, markdown_content)

    def revisions_list(self, result_id: str) -> dict:
        return {"revisions": self.results.list_revisions(result_id)}

    def revision_get(self, result_id: str, revision_id: str) -> dict:
        conn = connect(self.db)
        try:
            r = conn.execute("SELECT * FROM result_revisions WHERE revision_id=? AND result_id=?", (revision_id, result_id)).fetchone()
            if not r:
                raise NotFound("리비전을 찾을 수 없습니다.")
            return dict(r)
        finally:
            conn.close()

    def approve(self, result_id: str, revision_id: str, approved_path: str, client_content_hash: str | None,
                idempotency_key: str | None) -> dict:
        """승인 → CREATE 저장. 같은 Idempotency-Key 는 같은 응답을 재생한다."""
        if not idempotency_key:
            raise ServiceError("MISSING_IDEMPOTENCY_KEY", "Idempotency-Key 헤더가 필요합니다.", 400)
        req_hash = self.idem.request_hash("approve", {"r": result_id, "v": revision_id, "p": approved_path, "h": client_content_hash})
        replay, is_new = self.idem.begin(idempotency_key, "approve", req_hash)
        if not is_new:
            return {**replay, "replayed": True}
        try:
            cur = self.results.get_result(result_id)
            if cur["status"] in ("APPROVED", "SAVE_FAILED") and cur["current_revision_id"] == revision_id:
                pass  # 이전 시도에서 승인은 끝났고 저장만 재시도
            else:
                self.results.approve(result_id, revision_id, approved_path, client_content_hash)
            out = self.journal.execute_create(result_id)
        except JournalSaveError as exc:
            self.idem.abort(idempotency_key)
            raise
        except BaseException:
            self.idem.abort(idempotency_key)
            raise
        self.idem.complete(idempotency_key, out)
        return out

    def reject(self, result_id: str, revision_id: str, note: str | None = None) -> dict:
        return self.results.reject(result_id, revision_id, note)

    def defer(self, result_id: str, revision_id: str, note: str | None = None) -> dict:
        return self.results.defer(result_id, revision_id, note)

    def resume(self, result_id: str) -> dict:
        return self.results.resume_deferred(result_id)

    def operation_get(self, operation_id: str) -> dict:
        conn = connect(self.db)
        try:
            op = conn.execute("SELECT * FROM operation_journal WHERE operation_id=?", (operation_id,)).fetchone()
            if not op:
                raise NotFound("작업을 찾을 수 없습니다.")
            logs = conn.execute("SELECT stage,level,message,created_at FROM operation_logs WHERE operation_id=? ORDER BY rowid", (operation_id,)).fetchall()
            return {"operation": dict(op), "logs": [dict(r) for r in logs]}
        finally:
            conn.close()

    def history(self, kind: str, limit: int = 100) -> dict:
        tables = {
            "sources": "SELECT source_id,input_type,filename,content_hash,created_at FROM sources ORDER BY created_at DESC LIMIT ?",
            "approvals": "SELECT approval_id,result_id,revision_id,action,approved_path,created_at FROM approval_records ORDER BY created_at DESC LIMIT ?",
            "operations": "SELECT operation_id,result_id,status,target_path,error_code,created_at FROM operation_journal ORDER BY created_at DESC LIMIT ?",
            "transitions": "SELECT result_id,from_status,to_status,transition_code,reason,created_at FROM state_transitions ORDER BY created_at DESC LIMIT ?",
        }
        if kind not in tables:
            raise NotFound("알 수 없는 이력 종류입니다.")
        conn = connect(self.db)
        try:
            return {"items": [dict(r) for r in conn.execute(tables[kind], (max(1, min(limit, 500)),))]}
        finally:
            conn.close()

    @staticmethod
    def unsupported(what: str) -> dict:
        raise ServiceError("PHASE_NOT_SUPPORTED", f"{what} 은(는) 1-A 에서 지원하지 않습니다.", 501)
