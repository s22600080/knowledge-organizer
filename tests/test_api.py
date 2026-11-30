import json
import os
import sqlite3
import time
import unittest
from unittest import mock

from backend.app import Api
from backend.core.security import LocalSessionSecurity
from backend.services.errors import ServiceError, Conflict
from backend.services.create_journal_service import SimulatedCrash
from tests.fakes import RecordingFake
from tests.helpers import EnvTestCase

H = {"host": "127.0.0.1:8000", "origin": "http://127.0.0.1:8000"}


class ApiFlow(EnvTestCase):
    def api(self, client=None):
        a = Api(self.env.cfg, client=client or RecordingFake(folders_pick="강의"))
        a.vault_connect("vault-main", "테스트", str(self.env.vault))
        return a

    def test_full_flow_end_to_end(self):
        self.env.write("강의/기존.md", "---\ntitle: 기존\n---\n기존 내용")
        a = self.api()
        a.vault_connect("vault-main", "테스트", str(self.env.vault))
        self.assertEqual(len(a.folders("vault-main")["folders"]), 1)
        src = a.source_create("vault-main", "PASTE", None, "오늘 회의에서 배포 일정을 확정했다.")
        job = a.job_create(src["source_id"], "vault-main")
        j = a.job_get(job["job_id"])
        self.assertEqual((j["status"], j["progress"]), ("AWAITING_APPROVAL", 100))
        res = a.job_results(job["job_id"])["results"][0]
        self.assertEqual(res["status"], "REVIEW_REQUIRED")
        self.assertTrue(all(c["ok"] for c in res["safety_checks"] if c["name"] != "TARGET_FREE"))
        # 사용자 편집 → 새 리비전
        md = res["markdown_content"] + "\n- 사용자가 추가한 항목\n"
        rv = a.revision_create(res["result_id"], res["current_revision_id"], res["proposed_path"], md)
        self.assertEqual(rv["status"], "REVIEW_REQUIRED")
        # Idempotency-Key 없으면 거부
        with self.assertRaises(ServiceError) as cm:
            a.approve(res["result_id"], rv["revision_id"], res["proposed_path"], None, None)
        self.assertEqual(cm.exception.code, "MISSING_IDEMPOTENCY_KEY")
        out = a.approve(res["result_id"], rv["revision_id"], res["proposed_path"], rv["content_hash"], "key-1")
        self.assertEqual(out["status"], "SAVED")
        # 같은 키 재요청: 재생, 중복 파일 없음
        again = a.approve(res["result_id"], rv["revision_id"], res["proposed_path"], rv["content_hash"], "key-1")
        self.assertTrue(again["replayed"])
        self.assertEqual(again["operation_id"], out["operation_id"])
        # 같은 키 + 다른 요청: 거부
        with self.assertRaises(Conflict) as cm:
            a.approve(res["result_id"], rv["revision_id"], "강의/다른.md", None, "key-1")
        self.assertEqual(cm.exception.code, "IDEMPOTENCY_KEY_REUSED")
        names = sorted(p.name for p in (self.env.vault / "강의").iterdir())
        self.assertEqual(len(names), 2)
        self.assertIn("사용자가 추가한 항목", (self.env.vault / "강의" / names[1] if names[0] == "기존.md" else self.env.vault / "강의" / names[0]).read_text(encoding="utf-8"))
        op = a.operation_get(out["operation_id"])
        self.assertEqual(op["operation"]["status"], "COMPLETED")
        self.assertEqual(a.job_get(job["job_id"])["status"], "COMPLETED")
        self.assertGreaterEqual(len(a.history("transitions")["items"]), 3)

    def test_unsafe_state_keys_not_leaked_and_api_key_never_exposed_P1A_22(self):
        secret = "sk-ant-TEST-SECRET-1234567890"
        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": secret}):
            a = self.api()
            src = a.source_create("vault-main", "PASTE", None, "텍스트")
            job = a.job_create(src["source_id"], "vault-main")
            blob = json.dumps([a.health(), a.usage(), a.job_get(job["job_id"]), a.job_results(job["job_id"]), a.history("sources")], ensure_ascii=False, default=str)
        self.assertNotIn(secret, blob)
        self.assertNotIn("root_path", json.dumps(a.health()))          # Vault 절대 경로 미노출
        for fn in ("index.html", "app.js"):
            with open(os.path.join(os.path.dirname(__file__), "..", "frontend", fn), encoding="utf-8") as f:
                txt = f.read()
            self.assertNotIn("sk-ant", txt)
            self.assertNotIn("ANTHROPIC", txt)

    def test_unsupported_phase_P1A_20(self):
        with self.assertRaises(ServiceError) as cm:
            Api.unsupported("UPDATE/MOVE")
        self.assertEqual((cm.exception.code, cm.exception.status_code), ("PHASE_NOT_SUPPORTED", 501))

    def test_retry_and_cancel_rules(self):
        a = self.api(RecordingFake(bad_stage="structuring"))
        src = a.source_create("vault-main", "PASTE", None, "재시도 테스트")
        job = a.job_create(src["source_id"], "vault-main")
        self.assertEqual(a.job_get(job["job_id"])["status"], "FAILED")
        with self.assertRaises(Conflict):
            a.job_cancel(job["job_id"])
        a.client.bad_stage = None
        a.job_retry(job["job_id"])
        self.assertEqual(a.job_get(job["job_id"])["status"], "AWAITING_APPROVAL")
        self.assertEqual(a.job_get(job["job_id"])["retry_count"], 1)
        with self.assertRaises(Conflict):
            a.job_retry(job["job_id"])
        self.assertEqual(len(a.job_results(job["job_id"])["results"]), 1)    # 결과 중복 없음

    def test_startup_marks_interrupted_and_auto_recovers(self):
        a = self.api()
        src = a.source_create("vault-main", "PASTE", None, "시작 시 복구 테스트")
        job = a.job_create(src["source_id"], "vault-main")
        res = a.job_results(job["job_id"])["results"][0]
        a.results.approve(res["result_id"], res["current_revision_id"], res["proposed_path"])
        try:
            a.journal.execute_create(res["result_id"], crash_hook=lambda s: (_ for _ in ()).throw(SimulatedCrash()) if s == "AFTER_FILE_COMMITTED" else None)
        except SimulatedCrash:
            pass
        src2 = a.source_create("vault-main", "PASTE", None, "중단된 분석")
        j2 = a.intake.create_job(src2["source_id"], "vault-main")     # 실행되지 않은 채 UPLOADED
        c = self.env.conn(); c.execute("UPDATE jobs SET status='ANALYZING' WHERE job_id=?", (j2["job_id"],)); c.close()
        b = Api(self.env.cfg, client=RecordingFake())                 # '재시작'
        info = b.startup()
        self.assertEqual(info["interrupted_jobs"], 1)
        self.assertEqual(len(info["auto_recovered"]), 1)
        self.assertEqual(info["pending"], [])
        self.assertEqual(b.job_get(j2["job_id"])["error_code"], "INTERRUPTED")
        self.assertEqual(b.job_get(job["job_id"])["status"], "COMPLETED")

    def test_document_preview_read_only_and_bounded(self):
        self.env.write("강의/큰.md", "가" * 300000)
        a = self.api()
        d = a.documents("vault-main", "큰")["documents"][0]
        p = a.document_preview(d["document_id"])
        self.assertTrue(p["truncated"])
        self.assertLessEqual(len(p["text"].encode("utf-8")), 200 * 1024 + 3)

    def test_backup_P1A_23(self):
        a = self.api()
        a.source_create("vault-main", "PASTE", None, "백업 대상")
        out = a.backup()
        self.assertEqual(out["integrity"], "ok")
        con = sqlite3.connect(self.env.proj / "db" / "backups" / out["backup_file"])
        self.assertEqual(con.execute("SELECT COUNT(*) FROM sources").fetchone()[0], 1)
        con.close()

    def test_backup_pruning_keeps_newest_per_day(self):
        from backend.services.backup_service import backup_database
        a = self.api()
        d = self.env.proj / "db" / "backups"
        d.mkdir(exist_ok=True)
        for day in range(1, 11):
            for t in ("010101", "020202"):
                (d / f"organizer-202611{day:02d}-{t}.db").write_bytes(b"x")
        (d / "다른파일.txt").write_text("보존")
        out = backup_database(self.env.db_path, d, keep_days=7)
        kept = sorted(p.name for p in d.iterdir() if p.name.startswith("organizer-"))
        days = {n[10:18] for n in kept}
        self.assertEqual(len(days), 7)
        self.assertEqual(len(kept), 7)
        self.assertTrue((d / "다른파일.txt").exists())


class SecurityTests(EnvTestCase):
    def sec(self, ttl=86400):
        from dataclasses import replace
        return LocalSessionSecurity(replace(self.env.cfg, session_ttl_seconds=ttl))

    def test_token_host_origin(self):
        s = self.sec()
        ok = {**H, "x-session-token": s.session_token}
        s.verify_request(ok, "POST")
        for bad_headers, code in [
            ({**H}, "UNAUTHORIZED_SESSION"),
            ({**H, "x-session-token": "wrong"}, "UNAUTHORIZED_SESSION"),
            ({**ok, "host": "evil.com"}, "INVALID_HOST"),
            ({**ok, "host": "127.0.0.1:9999"}, "INVALID_HOST"),
            ({**ok, "origin": "http://evil.com"}, "INVALID_ORIGIN"),
            ({"host": H["host"], "x-session-token": s.session_token}, "MISSING_ORIGIN"),
        ]:
            with self.assertRaises(ServiceError) as cm:
                s.verify_request(bad_headers, "POST")
            self.assertEqual(cm.exception.code, code)
        s.verify_request({"host": H["host"], "x-session-token": s.session_token}, "GET")   # GET 은 Origin 없어도 됨

    def test_expiry_and_refresh(self):
        s = self.sec(ttl=60)
        old = s.session_token
        s._issued -= 120
        with self.assertRaises(ServiceError) as cm:
            s.verify_request({**H, "x-session-token": old}, "GET")
        self.assertEqual(cm.exception.code, "SESSION_EXPIRED")
        with self.assertRaises(ServiceError):
            s.refresh({"host": H["host"]})                      # 출처 증거 없음
        with self.assertRaises(ServiceError):
            s.refresh({"host": "evil.com", "origin": H["origin"]})
        new = s.refresh({**H, "sec-fetch-site": "same-origin"})
        self.assertNotEqual(new, old)
        s.verify_request({**H, "x-session-token": new}, "POST")
        with self.assertRaises(ServiceError):
            s.verify_request({**H, "x-session-token": old}, "GET")


if __name__ == "__main__":
    unittest.main()
