from __future__ import annotations

import shutil
import tempfile
import unittest
import uuid
from pathlib import Path

from backend.core.config import AppConfig
from backend.db.db import connect, init_db, utc_now

ROOT = Path(__file__).resolve().parent.parent


class Env:
    """임시 Vault + 임시 DB. Vault 와 프로젝트 DB 는 서로 다른 디렉터리."""

    def __init__(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="ko_test_"))
        self.vault = self.tmp / "vault"
        self.vault.mkdir()
        self.proj = self.tmp / "proj"
        (self.proj / "db").mkdir(parents=True)
        self.db_path = self.proj / "db" / "organizer.db"
        init_db(self.db_path, ROOT / "backend" / "db" / "migrations" / "001_init.sql")
        self.cfg = AppConfig(project_root=self.proj)
        self.vault_id = "vault-main"

    def conn(self):
        return connect(self.db_path)

    def write(self, rel: str, text: str = "x") -> Path:
        p = self.vault / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        return p

    def scanner(self, **kw):
        from backend.services.vault_scanner_service import VaultScannerService
        args = dict(system_excluded_dirs=self.cfg.system_excluded_dirs,
                    blocked_top_dirs=self.cfg.blocked_top_dirs,
                    ai_excluded_top_dirs=self.cfg.ai_excluded_top_dirs,
                    extra_excluded_abs=(self.proj,))
        args.update(kw)
        return VaultScannerService(self.db_path, **args)

    def scan(self, **kw):
        return self.scanner(**kw).connect_and_scan(self.vault_id, "테스트", str(self.vault))

    def snapshot(self) -> dict[str, bytes]:
        # DB·API 는 항상 POSIX 구분자로 경로를 저장한다. Windows 에서도 같은 규칙으로 비교한다.
        return {p.relative_to(self.vault).as_posix(): p.read_bytes()
                for p in sorted(self.vault.rglob("*")) if p.is_file()}

    def cleanup(self):
        shutil.rmtree(self.tmp, ignore_errors=True)


class EnvTestCase(unittest.TestCase):
    def setUp(self):
        self.env = Env()
        self.addCleanup(self.env.cleanup)


# ---------------------------------------------------------------- 시나리오 헬퍼
def note_md(title="새 노트", ko_id=None, body="- 핵심 내용 하나\n- 핵심 내용 둘"):
    from backend.core.note_builder import build_note
    return build_note(title=title, ko_id=ko_id or str(uuid.uuid4()), source_id="src-test",
                      created_at="2026-11-28T00:00:00+00:00",
                      sections=[{"heading": "요약", "bullets": [{"text": t.strip("- ").strip(), "origin": "SOURCE"} for t in body.split("\n") if t.strip()]}])


def make_job(env, text=None):
    from backend.services.intake_service import IntakeService
    env.scan()
    intake = IntakeService(env.db_path, max_chars=100000, max_bytes=10**7)
    src = intake.save_source(env.vault_id, "PASTE", None, text or f"원본 {uuid.uuid4()}")
    return intake.create_job(src["source_id"], env.vault_id)["job_id"]


def make_review_ready(env, rel="강의/새노트.md", md=None, job_id=None, blocked=("Digital Self",)):
    """REVIEW_REQUIRED 상태의 결과를 만든다. (result_service, result_id, revision_id, job_id)"""
    from backend.services.result_service import ResultService
    (env.vault / rel).parent.mkdir(parents=True, exist_ok=True)
    job_id = job_id or make_job(env)
    rs = ResultService(env.db_path, blocked_top_dirs=blocked)
    rid = rs.register_ai_result(job_id, markdown=md or note_md(), path=rel, similar_docs=[],
                                recommended_folder_path=rel.rsplit("/", 1)[0] if "/" in rel else None, confidence=None)
    res = rs.get_result(rid)
    return rs, rid, res["current_revision_id"], job_id


def make_approved(env, rel="강의/새노트.md", md=None, job_id=None):
    rs, rid, rev, job = make_review_ready(env, rel, md, job_id)
    rs.approve(rid, rev, rel)
    return rs, rid, rev, job
