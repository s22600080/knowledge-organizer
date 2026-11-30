import itertools
import unittest
import uuid

from backend.core.states import (RESULT_STATES, TERMINAL, TRANSITIONS, IllegalTransition,
                                 compute_job_status, recompute_job, transition)
from backend.db.db import tx, utc_now
from tests.helpers import EnvTestCase


def make_result(env, status="GENERATED"):
    c = env.conn()
    now = utc_now()
    vid = env.vault_id
    with tx(c):
        c.execute("INSERT OR IGNORE INTO vaults VALUES (?,?,?,?,?,?,?)", (vid, "v", str(env.vault), "CONNECTED", None, now, now))
        sid, jid, rid = (str(uuid.uuid4()) for _ in range(3))
        c.execute("INSERT INTO sources (source_id,vault_id,input_type,raw_text,normalized_text,content_hash,created_at) VALUES (?,?,?,?,?,?,?)",
                  (sid, vid, "PASTE", "t", "t", "h" + sid, now))
        c.execute("INSERT INTO jobs (job_id,source_id,vault_id,status,created_at,updated_at) VALUES (?,?,?,?,?,?)",
                  (jid, sid, vid, "ANALYZING", now, now))
        c.execute("INSERT INTO analysis_results (result_id,job_id,status,created_at,updated_at) VALUES (?,?,?,?,?)",
                  (rid, jid, status, now, now))
    return c, jid, rid


class TransitionTable(EnvTestCase):
    def test_every_allowed_transition_works_and_logs(self):
        for (frm, to), (code, _d, _in14) in TRANSITIONS.items():
            c, jid, rid = make_result(self.env, frm)
            with tx(c):
                self.assertEqual(transition(c, rid, to), code)
            self.assertEqual(c.execute("SELECT status FROM analysis_results WHERE result_id=?", (rid,)).fetchone()[0], to)
            row = c.execute("SELECT transition_code FROM state_transitions WHERE result_id=?", (rid,)).fetchone()
            self.assertEqual(row[0], code)
            c.close()

    def test_every_forbidden_transition_is_rejected(self):
        n = 0
        for frm, to in itertools.product(RESULT_STATES, RESULT_STATES):
            if (frm, to) in TRANSITIONS:
                continue
            c, jid, rid = make_result(self.env, frm)
            with self.assertRaises(IllegalTransition, msg=f"{frm}->{to}"):
                with tx(c):
                    transition(c, rid, to)
            self.assertEqual(c.execute("SELECT status FROM analysis_results WHERE result_id=?", (rid,)).fetchone()[0], frm)
            c.close()
            n += 1
        self.assertGreater(n, 100)

    def test_terminal_states_have_no_outgoing(self):
        for (frm, _to) in TRANSITIONS:
            self.assertNotIn(frm, TERMINAL)

    def test_codes_unique(self):
        codes = [v[0] for v in TRANSITIONS.values()]
        self.assertEqual(len(codes), len(set(codes)))

    def test_expected_from_mismatch(self):
        c, jid, rid = make_result(self.env, "REVIEW_REQUIRED")
        with self.assertRaises(IllegalTransition):
            with tx(c):
                transition(c, rid, "SAVING", expected_from="APPROVED")


class JobStatusTable(EnvTestCase):
    def test_table(self):
        cases = [
            ([], None),
            (["REVIEW_REQUIRED"], "AWAITING_APPROVAL"),
            (["SAVED"], "COMPLETED"),
            (["REJECTED"], "REJECTED"),
            (["SAVED", "REJECTED"], "COMPLETED"),
            (["SAVED", "REVIEW_REQUIRED"], "AWAITING_APPROVAL"),
            (["DEFERRED"], "ON_HOLD"),
            (["DEFERRED", "REJECTED"], "ON_HOLD"),
            (["DEFERRED", "SAVED"], "ON_HOLD"),
            (["DEFERRED", "REVIEW_REQUIRED"], "AWAITING_APPROVAL"),
            (["SAVING", "REVIEW_REQUIRED"], "SAVING"),
            (["NEEDS_RECOVERY", "SAVING"], "NEEDS_RECOVERY"),
            (["CONFLICT"], "AWAITING_APPROVAL"),
            (["SAVE_FAILED", "SAVED"], "AWAITING_APPROVAL"),
            (["NEEDS_REANALYSIS"], "AWAITING_APPROVAL"),
        ]
        for sts, exp in cases:
            self.assertEqual(compute_job_status(sts), exp, sts)

    def test_recompute_skips_failed_and_cancelled(self):
        c, jid, rid = make_result(self.env, "REVIEW_REQUIRED")
        with tx(c):
            c.execute("UPDATE jobs SET status='FAILED' WHERE job_id=?", (jid,))
            self.assertIsNone(recompute_job(c, jid))
        self.assertEqual(c.execute("SELECT status FROM jobs WHERE job_id=?", (jid,)).fetchone()[0], "FAILED")

    def test_recompute_sets_status(self):
        c, jid, rid = make_result(self.env, "REVIEW_REQUIRED")
        with tx(c):
            self.assertEqual(recompute_job(c, jid), "AWAITING_APPROVAL")


if __name__ == "__main__":
    unittest.main()
