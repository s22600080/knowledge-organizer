import os
import sqlite3
import sys
import threading
import unittest
from unittest import mock

from backend.core.hashing import sha256_text
from backend.services.create_journal_service import CreateJournalService, JournalSaveError, SimulatedCrash
from backend.services.errors import Conflict, ServiceError
from backend.services.recovery_service import RecoveryService
from tests.helpers import EnvTestCase, make_approved, make_review_ready, note_md


class Base(EnvTestCase):
    def svc(self):
        return CreateJournalService(self.env.db_path, blocked_top_dirs=self.env.cfg.blocked_top_dirs)

    def rec(self):
        return RecoveryService(self.env.db_path, blocked_top_dirs=self.env.cfg.blocked_top_dirs)

    def q(self, sql, *a):
        c = self.env.conn()
        try:
            return [dict(r) for r in c.execute(sql, a)]
        finally:
            c.close()

    def result_status(self, rid):
        return self.q("SELECT status FROM analysis_results WHERE result_id=?", rid)[0]["status"]

    def job_status(self, jid):
        return self.q("SELECT status FROM jobs WHERE job_id=?", jid)[0]["status"]

    def temp_files(self):
        return [p for p in self.env.vault.rglob(".tmp_ko_*")]


class NormalFlow(Base):
    def test_no_file_before_approval_P1A_11(self):
        before = self.env.snapshot()
        rs, rid, rev, job = make_review_ready(self.env)
        self.assertEqual(self.env.snapshot(), before)
        with self.assertRaises(Conflict):
            self.svc().execute_create(rid)           # 승인 전 저장 시도
        self.assertEqual(self.env.snapshot(), before)

    def test_create_success_P1A_12(self):
        md = note_md("정상 노트")
        rs, rid, rev, job = make_approved(self.env, "강의/정상.md", md)
        res = self.svc().execute_create(rid)
        p = self.env.vault / "강의" / "정상.md"
        self.assertEqual(res["status"], "SAVED")
        self.assertEqual(p.read_bytes(), md.encode("utf-8"))
        self.assertEqual(sha256_text(md), res["content_hash"])
        self.assertEqual(self.result_status(rid), "SAVED")
        self.assertEqual(self.job_status(job), "COMPLETED")
        docs = self.q("SELECT path,status,content_hash,title FROM documents WHERE path='강의/정상.md'")
        self.assertEqual(len(docs), 1)
        self.assertEqual(docs[0]["content_hash"], sha256_text(md))
        self.assertEqual(docs[0]["title"], "정상 노트")
        self.assertEqual(self.temp_files(), [])
        j = self.q("SELECT status FROM operation_journal")[0]["status"]
        self.assertEqual(j, "COMPLETED")
        stages = [r["stage"] for r in self.q("SELECT stage FROM operation_logs ORDER BY rowid")]
        self.assertEqual(stages, ["PREPARED", "TEMP_WRITTEN", "TARGET_VALIDATED", "FILE_COMMITTED", "DB_COMMITTED", "COMPLETED"])

    def test_existing_notes_untouched(self):
        self.env.write("강의/기존.md", "기존 내용")
        self.env.write("다른/x.md", "x")
        before = self.env.snapshot()
        rs, rid, rev, job = make_approved(self.env, "강의/새.md")
        self.svc().execute_create(rid)
        after = self.env.snapshot()
        for k, v in before.items():
            self.assertEqual(after[k], v)
        self.assertEqual(set(after) - set(before), {"강의/새.md"})

    def test_repeat_save_creates_no_duplicate_P1A_14(self):
        rs, rid, rev, job = make_approved(self.env, "강의/a.md")
        self.svc().execute_create(rid)
        with self.assertRaises(Conflict):
            self.svc().execute_create(rid)
        self.assertEqual(len(self.q("SELECT 1 FROM operation_journal")), 1)
        self.assertEqual([p.name for p in (self.env.vault / "강의").iterdir()], ["a.md"])

    def test_scanner_after_create_sees_same_doc(self):
        rs, rid, rev, job = make_approved(self.env, "강의/a.md")
        self.svc().execute_create(rid)
        self.env.scan()
        docs = self.q("SELECT ko_id,path FROM documents")
        self.assertEqual(len(docs), 1)
        self.assertTrue(docs[0]["ko_id"])

    def test_job_partial_approve_reject_defer_P1A_24(self):
        from backend.services.result_service import ResultService
        rs, r1, v1, job = make_review_ready(self.env, "강의/a.md")
        r2 = rs.register_ai_result(job, markdown=note_md("둘"), path="강의/b.md", similar_docs=[], recommended_folder_path=None, confidence=None)
        r3 = rs.register_ai_result(job, markdown=note_md("셋"), path="강의/c.md", similar_docs=[], recommended_folder_path=None, confidence=None)
        v2 = rs.get_result(r2)["current_revision_id"]
        v3 = rs.get_result(r3)["current_revision_id"]
        self.assertEqual(self.job_status(job), "AWAITING_APPROVAL")
        rs.approve(r1, v1, "강의/a.md")
        rs.reject(r2, v2, "필요 없음")
        rs.defer(r3, v3)
        self.assertEqual(self.job_status(job), "AWAITING_APPROVAL")   # r1 APPROVED 는 아직 저장 전
        self.svc().execute_create(r1)
        self.assertEqual(self.job_status(job), "ON_HOLD")             # SAVED + REJECTED + DEFERRED
        rs.resume_deferred(r3)
        self.assertEqual(self.job_status(job), "AWAITING_APPROVAL")
        rs.reject(r3, v3)
        self.assertEqual(self.job_status(job), "COMPLETED")
        self.assertEqual(len(self.q("SELECT 1 FROM approval_records")), 4)
        self.assertEqual(sorted(p.name for p in (self.env.vault / "강의").iterdir()), ["a.md"])


class Conflicts(Base):
    def test_target_exists_conflict_no_overwrite_P1A_13(self):
        rs, rid, rev, job = make_approved(self.env, "강의/충돌.md")
        self.env.write("강의/충돌.md", "사용자의 기존 노트")
        before = self.env.snapshot()
        with self.assertRaises(JournalSaveError) as cm:
            self.svc().execute_create(rid)
        self.assertTrue(cm.exception.conflict)
        self.assertEqual(cm.exception.code, "PATH_OCCUPIED")
        self.assertEqual(self.env.snapshot(), before)
        self.assertEqual(self.result_status(rid), "CONFLICT")
        self.assertEqual(self.q("SELECT 1 FROM operation_journal"), [])

    def test_case_variant_counts_as_occupied(self):
        rs, rid, rev, job = make_approved(self.env, "강의/Note.md")
        self.env.write("강의/note.MD", "기존")
        with self.assertRaises(JournalSaveError):
            self.svc().execute_create(rid)
        self.assertEqual(self.result_status(rid), "CONFLICT")

    def test_conflict_then_new_path_revision_then_save(self):
        rs, rid, rev, job = make_approved(self.env, "강의/충돌.md")
        self.env.write("강의/충돌.md", "기존")
        with self.assertRaises(JournalSaveError):
            self.svc().execute_create(rid)
        res = rs.get_result(rid)
        out = rs.add_user_revision(rid, res["current_revision_id"], "강의/충돌 (새).md", res["markdown_content"])
        self.assertEqual(out["status"], "REVIEW_REQUIRED")
        rs.approve(rid, out["revision_id"], "강의/충돌 (새).md")
        self.svc().execute_create(rid)
        self.assertEqual((self.env.vault / "강의" / "충돌.md").read_text(encoding="utf-8"), "기존")
        self.assertTrue((self.env.vault / "강의" / "충돌 (새).md").exists())

    def test_concurrent_same_path_only_one_commits_P1A_15(self):
        rs, r1, v1, job = make_review_ready(self.env, "강의/동시.md", note_md("A"))
        r2 = rs.register_ai_result(job, markdown=note_md("B"), path="강의/동시.md", similar_docs=[], recommended_folder_path=None, confidence=None)
        v2 = rs.get_result(r2)["current_revision_id"]
        rs.approve(r1, v1, "강의/동시.md")
        rs.approve(r2, v2, "강의/동시.md")
        results, barrier = {}, threading.Barrier(2)

        def run(name, rid):
            barrier.wait()
            try:
                results[name] = self.svc().execute_create(rid)
            except Exception as exc:       # noqa: BLE001
                results[name] = exc

        ts = [threading.Thread(target=run, args=("a", r1)), threading.Thread(target=run, args=("b", r2))]
        [t.start() for t in ts]
        [t.join() for t in ts]
        oks = [v for v in results.values() if isinstance(v, dict)]
        errs = [v for v in results.values() if isinstance(v, JournalSaveError)]
        self.assertEqual(len(oks), 1, results)
        self.assertEqual(len(errs), 1, results)
        self.assertTrue(errs[0].conflict)
        self.assertEqual(len(list((self.env.vault / "강의").glob("동시.md"))), 1)
        self.assertEqual(self.temp_files(), [])
        # 패자: 저널 유니크 인덱스에 막히면(PATH_BUSY) 롤백되어 APPROVED 유지, 이미 파일이 생긴 뒤면 CONFLICT. 둘 다 올바른 결과.
        statuses = sorted([self.result_status(r1), self.result_status(r2)])
        self.assertIn(statuses, (["APPROVED", "SAVED"], ["CONFLICT", "SAVED"]))
        self.assertIn(errs[0].code, ("PATH_BUSY", "PATH_OCCUPIED"))
        loser = r1 if isinstance(results["a"], Exception) else r2
        with self.assertRaises((JournalSaveError, Conflict)):   # 패자가 다시 저장해도 덮어쓰지 않고 막힘
            self.svc().execute_create(loser)
        self.assertEqual(self.result_status(loser), "CONFLICT")

    def test_file_appears_between_checks_is_not_overwritten(self):
        """검사 후 최종 확정 직전에 같은 경로에 파일이 생기는 경쟁."""
        rs, rid, rev, job = make_approved(self.env, "강의/경쟁.md")
        target = self.env.vault / "강의" / "경쟁.md"

        def hook(stage):
            if stage == "AFTER_TARGET_VALIDATED":
                target.write_text("외부 프로그램이 만든 파일", encoding="utf-8")
        with self.assertRaises(JournalSaveError) as cm:
            self.svc().execute_create(rid, crash_hook=hook)
        self.assertTrue(cm.exception.conflict)
        self.assertEqual(target.read_text(encoding="utf-8"), "외부 프로그램이 만든 파일")
        self.assertEqual(self.temp_files(), [])
        self.assertEqual(self.result_status(rid), "CONFLICT")
        self.assertEqual(self.q("SELECT status FROM operation_journal")[0]["status"], "ABORTED")


class PathSafety(Base):
    def test_traversal_P1A_21(self):
        rs, rid, rev, job = make_review_ready(self.env, "강의/a.md")
        res = rs.get_result(rid)
        before = self.env.snapshot()
        for bad in ["../밖.md", "강의/../../밖.md", "/etc/x.md", "C:/x.md", "강의\\a.md"]:
            out = rs.add_user_revision(rid, rs.get_result(rid)["current_revision_id"], bad, res["markdown_content"])
            self.assertEqual(out["validation_status"], "FAILED", bad)
            self.assertEqual(out["status"], "EDITED")
            with self.assertRaises(Conflict):
                rs.approve(rid, out["revision_id"], bad)
        self.assertEqual(self.env.snapshot(), before)
        self.assertFalse((self.env.tmp / "밖.md").exists())

    def test_blocked_digital_self_target(self):
        (self.env.vault / "Digital Self").mkdir()
        rs, rid, rev, job = make_review_ready(self.env, "강의/a.md")
        res = rs.get_result(rid)
        out = rs.add_user_revision(rid, res["current_revision_id"], "Digital Self/x.md", res["markdown_content"])
        self.assertEqual(out["validation_status"], "FAILED")
        self.assertTrue(any("PATH_BLOCKED" in e for e in out["validation_errors"]))

    def test_parent_folder_missing_blocks_approval_no_folder_created(self):
        rs, rid, rev, job = make_review_ready(self.env, "강의/a.md")
        res = rs.get_result(rid)
        out = rs.add_user_revision(rid, res["current_revision_id"], "없는폴더/a.md", res["markdown_content"])
        self.assertEqual(out["status"], "REVIEW_REQUIRED")
        with self.assertRaises(ServiceError) as cm:
            rs.approve(rid, out["revision_id"], "없는폴더/a.md")
        self.assertEqual(cm.exception.code, "SAFETY_CHECK_FAILED")
        self.assertFalse((self.env.vault / "없는폴더").exists())

    @unittest.skipIf(sys.platform.startswith("win"), "symlink")
    def test_symlinked_folder_rejected(self):
        outside = self.env.tmp / "outside"
        outside.mkdir()
        os.symlink(outside, self.env.vault / "링크")
        rs, rid, rev, job = make_review_ready(self.env, "강의/a.md")
        res = rs.get_result(rid)
        out = rs.add_user_revision(rid, res["current_revision_id"], "링크/a.md", res["markdown_content"])
        with self.assertRaises(ServiceError):
            rs.approve(rid, out["revision_id"], "링크/a.md")
        self.assertEqual(list(outside.iterdir()), [])

    @unittest.skipIf(sys.platform.startswith("win"), "symlink")
    def test_symlink_swapped_after_approval_is_blocked_at_save(self):
        rs, rid, rev, job = make_approved(self.env, "강의/a.md")
        import shutil
        shutil.rmtree(self.env.vault / "강의")
        outside = self.env.tmp / "outside"
        outside.mkdir()
        os.symlink(outside, self.env.vault / "강의")
        with self.assertRaises(ServiceError):
            self.svc().execute_create(rid)
        self.assertEqual(list(outside.iterdir()), [])

    def test_vault_disconnected_blocks_save_P1A_19(self):
        rs, rid, rev, job = make_approved(self.env, "강의/a.md")
        c = self.env.conn()
        c.execute("UPDATE vaults SET status='DISCONNECTED'")
        c.close()
        before = self.env.snapshot()
        with self.assertRaises(Conflict) as cm:
            self.svc().execute_create(rid)
        self.assertEqual(cm.exception.code, "VAULT_NOT_CONNECTED")
        self.assertEqual(self.env.snapshot(), before)
        self.assertEqual(self.result_status(rid), "APPROVED")


class ApprovalRules(Base):
    def test_validation_failed_cannot_approve_P1A_08(self):
        rs, rid, rev, job = make_review_ready(self.env, "강의/a.md")
        out = rs.add_user_revision(rid, rev, "강의/a.md", "본문만 있고 Frontmatter 없음")
        self.assertEqual(out["status"], "EDITED")
        with self.assertRaises(Conflict):       # EDITED 상태는 승인 불가
            rs.approve(rid, out["revision_id"], "강의/a.md")

    def test_edit_makes_new_revision_old_immutable_P1A_09(self):
        rs, rid, rev, job = make_review_ready(self.env, "강의/a.md")
        old = rs.get_result(rid)
        md2 = old["markdown_content"] + "\n- 사용자가 추가\n"
        out = rs.add_user_revision(rid, rev, "강의/a.md", md2)
        self.assertEqual(out["revision_no"], 2)
        revs = rs.list_revisions(rid)
        self.assertEqual([r["author_type"] for r in revs], ["AI", "USER"])
        self.assertEqual(revs[1]["parent_revision_id"], revs[0]["revision_id"])
        c = self.env.conn()
        with self.assertRaises(sqlite3.DatabaseError):
            c.execute("UPDATE result_revisions SET markdown_content='변조' WHERE revision_id=?", (rev,))
        with self.assertRaises(sqlite3.DatabaseError):
            c.execute("DELETE FROM result_revisions WHERE revision_id=?", (rev,))
        c.close()

    def test_old_revision_cannot_be_approved_P1A_10(self):
        rs, rid, rev, job = make_review_ready(self.env, "강의/a.md")
        out = rs.add_user_revision(rid, rev, "강의/a.md", rs.get_result(rid)["markdown_content"] + "\n- 수정\n")
        with self.assertRaises(Conflict) as cm:
            rs.approve(rid, rev, "강의/a.md")
        self.assertEqual(cm.exception.code, "REVISION_MISMATCH")
        with self.assertRaises(Conflict):
            rs.add_user_revision(rid, rev, "강의/a.md", "stale")   # 기준 리비전 불일치

    def test_edit_after_approval_requires_new_approval(self):
        rs, rid, rev, job = make_approved(self.env, "강의/a.md")
        out = rs.add_user_revision(rid, rev, "강의/a.md", rs.get_result(rid)["markdown_content"] + "\n- 승인 후 수정\n")
        self.assertEqual(out["status"], "REVIEW_REQUIRED")
        with self.assertRaises(Conflict):
            self.svc().execute_create(rid)      # 이전 승인으로 저장 불가
        self.assertEqual(self.env.snapshot(), {})

    def test_path_change_at_approve_rejected(self):
        rs, rid, rev, job = make_review_ready(self.env, "강의/a.md")
        with self.assertRaises(Conflict) as cm:
            rs.approve(rid, rev, "강의/다른이름.md")
        self.assertEqual(cm.exception.code, "PATH_CHANGED")

    def test_client_hash_mismatch(self):
        rs, rid, rev, job = make_review_ready(self.env, "강의/a.md")
        with self.assertRaises(Conflict) as cm:
            rs.approve(rid, rev, "강의/a.md", client_content_hash="0" * 64)
        self.assertEqual(cm.exception.code, "HASH_MISMATCH")

    def test_tampered_revision_hash_blocks_save(self):
        rs, rid, rev, job = make_approved(self.env, "강의/a.md")
        c = self.env.conn()
        c.execute("DROP TRIGGER trg_revisions_no_update")      # 공격자가 DB 를 직접 변조했다고 가정
        c.execute("UPDATE result_revisions SET markdown_content='변조된 본문' WHERE revision_id=?", (rev,))
        c.close()
        with self.assertRaises(Conflict):
            self.svc().execute_create(rid)
        self.assertEqual(self.env.snapshot(), {})

    def test_defer_and_reject_records_immutable(self):
        rs, rid, rev, job = make_review_ready(self.env, "강의/a.md")
        rs.defer(rid, rev)
        c = self.env.conn()
        with self.assertRaises(sqlite3.DatabaseError):
            c.execute("UPDATE approval_records SET action='APPROVE'")
        c.close()
        with self.assertRaises(Conflict):
            rs.approve(rid, rev, "강의/a.md")   # DEFERRED 는 승인 불가
        rs.resume_deferred(rid)
        rs.approve(rid, rev, "강의/a.md")


class IoFailures(Base):
    def test_fsync_failure_cleans_temp_and_allows_retry(self):
        rs, rid, rev, job = make_approved(self.env, "강의/a.md")
        with mock.patch("os.fsync", side_effect=OSError("disk full")):
            with self.assertRaises(JournalSaveError) as cm:
                self.svc().execute_create(rid)
        self.assertEqual(cm.exception.code, "IO_ERROR")
        self.assertEqual(self.temp_files(), [])
        self.assertFalse((self.env.vault / "강의" / "a.md").exists())
        self.assertEqual(self.result_status(rid), "SAVE_FAILED")
        self.assertEqual(self.job_status(job), "AWAITING_APPROVAL")
        res = self.svc().execute_create(rid)           # 재시도
        self.assertEqual(res["status"], "SAVED")
        self.assertEqual(len(self.q("SELECT 1 FROM operation_journal WHERE status='COMPLETED'")), 1)

    def test_retry_when_path_taken_meanwhile(self):
        rs, rid, rev, job = make_approved(self.env, "강의/a.md")
        with mock.patch("os.fsync", side_effect=OSError("x")):
            with self.assertRaises(JournalSaveError):
                self.svc().execute_create(rid)
        self.env.write("강의/a.md", "누가 만들었음")
        with self.assertRaises(JournalSaveError) as cm:
            self.svc().execute_create(rid)
        self.assertTrue(cm.exception.conflict)
        self.assertEqual((self.env.vault / "강의" / "a.md").read_text(encoding="utf-8"), "누가 만들었음")
        self.assertEqual(self.result_status(rid), "CONFLICT")


class CrashSimulation(Base):
    """각 단계 경계에서 프로세스가 죽었다고 가정하고(SimulatedCrash) 복구한다. P1A-16/17/18."""
    STAGES = ["AFTER_PREPARED", "AFTER_TEMP_FILE", "AFTER_TEMP_WRITTEN", "AFTER_TARGET_VALIDATED",
              "AFTER_LINK", "AFTER_FILE_COMMITTED", "AFTER_DB_COMMITTED"]

    def crash_at(self, stage, rel="강의/크래시.md"):
        rs, rid, rev, job = make_approved(self.env, rel)

        def hook(s):
            if s == stage:
                raise SimulatedCrash(stage)
        with self.assertRaises(SimulatedCrash):
            self.svc().execute_create(rid, crash_hook=hook)
        return rs, rid, job

    def test_every_stage_recovers_without_loss_or_duplicates(self):
        for stage in self.STAGES:
            with self.subTest(stage=stage):
                self.env.cleanup()
                self.setUp()
                rel = "강의/크래시.md"
                self.env.write("강의/기존.md", "기존 노트")
                rs, rid, job = self.crash_at(stage, rel)
                md = rs.get_result(rid)["markdown_content"]
                pend = self.rec().inspect_pending_operations()
                self.assertEqual(len(pend), 1, stage)
                rec = pend[0]["recommended_action"]
                file_exists = (self.env.vault / rel).exists()
                if stage in ("AFTER_LINK", "AFTER_FILE_COMMITTED", "AFTER_DB_COMMITTED"):
                    self.assertTrue(file_exists)
                    self.assertEqual(rec, "IDEMPOTENT_COMPLETE_DB", stage)
                elif stage in ("AFTER_TEMP_FILE", "AFTER_TEMP_WRITTEN", "AFTER_TARGET_VALIDATED"):
                    self.assertFalse(file_exists)
                    self.assertEqual(rec, "RESUME_FROM_TEMP", stage)
                else:   # AFTER_PREPARED: 임시 파일 자체가 아직 없음
                    self.assertFalse(file_exists)
                    self.assertEqual(rec, "SAFE_RETRY", stage)
                # 시작 시 자동 복구는 무손실 멱등 완료만 수행
                auto = self.rec().auto_recover_safe()
                if rec == "IDEMPOTENT_COMPLETE_DB":
                    self.assertEqual(len(auto), 1)
                    self.assertEqual(auto[0]["outcome"], "IDEMPOTENT_COMPLETED")
                else:
                    self.assertEqual(auto, [])
                    out = self.rec().execute_recovery(pend[0]["operation_id"], "AUTO_SAFE")
                    if rec == "RESUME_FROM_TEMP":
                        self.assertEqual(out["outcome"], "RESUMED_COMPLETED")
                    else:
                        self.assertEqual(out["outcome"], "TEMP_CLEANED_SAVE_FAILED")
                        self.assertEqual(self.result_status(rid), "SAVE_FAILED")
                        self.svc().execute_create(rid)      # 안전하게 재시도 가능
                # 최종 상태: 파일 정확히 1개, 내용 일치, 임시 파일 없음, DB 일치, 저널 완료, 중복 없음
                self.assertEqual((self.env.vault / rel).read_bytes(), md.encode("utf-8"), stage)
                self.assertEqual(self.temp_files(), [], stage)
                self.assertEqual(self.result_status(rid), "SAVED", stage)
                self.assertEqual(self.job_status(job), "COMPLETED", stage)
                self.assertEqual(len(self.q("SELECT 1 FROM documents WHERE path=?", rel)), 1, stage)
                self.assertEqual(self.q("SELECT content_hash FROM documents WHERE path=?", rel)[0]["content_hash"], sha256_text(md))
                self.assertEqual(len(self.q("SELECT 1 FROM operation_journal WHERE status='COMPLETED'")), 1, stage)
                self.assertEqual(self.rec().inspect_pending_operations(), [], stage)
                self.assertEqual((self.env.vault / "강의" / "기존.md").read_text(encoding="utf-8"), "기존 노트")
                self.assertEqual(sorted(p.name for p in (self.env.vault / "강의").iterdir()), ["기존.md", "크래시.md"], stage)

    def test_recovery_is_idempotent(self):
        rs, rid, job = self.crash_at("AFTER_FILE_COMMITTED")
        self.rec().auto_recover_safe()
        self.assertEqual(self.rec().auto_recover_safe(), [])
        self.assertEqual(len(self.q("SELECT 1 FROM documents WHERE path='강의/크래시.md'")), 1)

    def test_hash_mismatch_after_crash_is_never_overwritten_P1A_18(self):
        rs, rid, job = self.crash_at("AFTER_FILE_COMMITTED")
        target = self.env.vault / "강의" / "크래시.md"
        target.write_text("사용자가 그 사이에 고친 내용", encoding="utf-8")
        pend = self.rec().inspect_pending_operations()[0]
        self.assertEqual(pend["recommended_action"], "NEEDS_RECOVERY_HASH_MISMATCH")
        self.assertEqual(self.rec().auto_recover_safe(), [])
        out = self.rec().execute_recovery(pend["operation_id"], "AUTO_SAFE")
        self.assertEqual(out["outcome"], "NEEDS_RECOVERY")
        self.assertEqual(target.read_text(encoding="utf-8"), "사용자가 그 사이에 고친 내용")
        self.assertEqual(self.result_status(rid), "NEEDS_RECOVERY")
        self.assertEqual(self.job_status(job), "NEEDS_RECOVERY")
        out = self.rec().execute_recovery(pend["operation_id"], "REJECT_ISOLATE")
        self.assertEqual(out["outcome"], "REJECTED_ISOLATED")
        self.assertEqual(target.read_text(encoding="utf-8"), "사용자가 그 사이에 고친 내용")   # 여전히 그대로
        self.assertEqual(self.result_status(rid), "REJECTED")
        self.assertEqual(self.job_status(job), "REJECTED")

    def test_reject_isolate_refused_when_we_created_the_file(self):
        rs, rid, job = self.crash_at("AFTER_FILE_COMMITTED")
        op = self.rec().inspect_pending_operations()[0]["operation_id"]
        with self.assertRaises(Conflict):
            self.rec().execute_recovery(op, "REJECT_ISOLATE")
        self.assertTrue((self.env.vault / "강의" / "크래시.md").exists())

    def test_crash_with_temp_but_target_taken_by_other(self):
        rs, rid, job = self.crash_at("AFTER_TEMP_WRITTEN")
        self.env.write("강의/크래시.md", "다른 사람이 만든 파일")
        pend = self.rec().inspect_pending_operations()[0]
        self.assertEqual(pend["recommended_action"], "NEEDS_RECOVERY_HASH_MISMATCH")
        self.rec().execute_recovery(pend["operation_id"], "REJECT_ISOLATE")
        self.assertEqual(self.temp_files(), [])           # 임시 파일만 정리
        self.assertEqual((self.env.vault / "강의" / "크래시.md").read_text(encoding="utf-8"), "다른 사람이 만든 파일")

    def test_corrupted_temp_is_cleaned_not_committed(self):
        rs, rid, job = self.crash_at("AFTER_TEMP_WRITTEN")
        t = self.temp_files()[0]
        t.write_text("깨진 임시 파일", encoding="utf-8")
        pend = self.rec().inspect_pending_operations()[0]
        self.assertEqual(pend["recommended_action"], "CLEANUP_TEMP_AND_MARK_FAILED")
        self.rec().execute_recovery(pend["operation_id"], "AUTO_SAFE")
        self.assertEqual(self.temp_files(), [])
        self.assertFalse((self.env.vault / "강의" / "크래시.md").exists())
        self.assertEqual(self.result_status(rid), "SAVE_FAILED")

    def test_temp_path_outside_vault_is_never_deleted(self):
        rs, rid, job = self.crash_at("AFTER_TEMP_WRITTEN")
        victim = self.env.tmp / "중요한파일.txt"
        victim.write_text("지우면 안 됨", encoding="utf-8")
        c = self.env.conn()
        c.execute("UPDATE operation_journal SET temp_file_path=?", (str(victim),))     # 저널 변조
        c.close()
        op = self.rec().inspect_pending_operations()[0]["operation_id"]
        self.rec().execute_recovery(op, "REJECT_ISOLATE")
        self.assertTrue(victim.exists())
        self.assertEqual(victim.read_text(encoding="utf-8"), "지우면 안 됨")

    def test_concurrent_save_blocked_while_journal_active(self):
        rs, rid, job = self.crash_at("AFTER_TEMP_WRITTEN")
        # 같은 경로를 노리는 다른 결과
        rs2, r2, v2, _ = make_review_ready(self.env, "강의/크래시.md", note_md("다른 결과"), job_id=job)
        rs2.approve(r2, v2, "강의/크래시.md")
        with self.assertRaises(JournalSaveError) as cm:
            self.svc().execute_create(r2)
        self.assertEqual(cm.exception.code, "PATH_BUSY")
        self.assertEqual(self.result_status(r2), "APPROVED")     # 롤백되어 상태 변화 없음


if __name__ == "__main__":
    unittest.main()
