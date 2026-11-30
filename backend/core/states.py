"""결과(analysis_results) 상태 전이와 Job 상태 계산.

모든 결과 상태 변경은 transition() 하나를 거친다. 표에 없는 전이는 IllegalTransition(409).
UPDATE ... WHERE status = :from 으로 비교-교체(CAS)를 하므로 동시 요청이 겹쳐도
'이미 바뀐 상태'에서 다시 전이하지 못한다.

[v1.4 표 대비 변경] 표시: v1.4 3.3 상태표를 그대로 구현하면 정상 흐름이 막히는 곳을 보강했다.
  - 검토 대기(REVIEW_REQUIRED)/보류/승인/저장실패에서도 사용자가 편집(EDITED)할 수 있어야 한다.
  - 저장 중 경쟁으로 경로가 점유되면 SAVING→CONFLICT.
  - 거절은 NEEDS_REANALYSIS/CONFLICT/DEFERRED/SAVE_FAILED/GENERATED/EDITED에서도 가능.
  - 복구 후 안전 재시도: NEEDS_RECOVERY→SAVE_FAILED.
"""
from __future__ import annotations

import sqlite3
import uuid
from dataclasses import dataclass

from backend.db.db import utc_now

RESULT_STATES = (
    "GENERATED", "EDITED", "REVIEW_REQUIRED", "APPROVED", "SAVING", "SAVED", "REJECTED",
    "DEFERRED", "CONFLICT", "SAVE_FAILED", "NEEDS_REANALYSIS", "NEEDS_RECOVERY",
)
TERMINAL = frozenset({"SAVED", "REJECTED"})

# (from, to): (코드, 설명, v1.4 표에 있었는가)
TRANSITIONS: dict[tuple[str, str], tuple[str, str, bool]] = {
    ("GENERATED", "REVIEW_REQUIRED"): ("T01", "AI 초안 검증 통과", True),
    ("GENERATED", "EDITED"): ("T02", "사용자 수정 리비전(검증 실패 상태 유지)", True),
    ("GENERATED", "NEEDS_REANALYSIS"): ("T03", "재분석 필요", True),
    ("GENERATED", "REJECTED"): ("T33", "검증 실패한 초안 거절", False),
    ("EDITED", "REVIEW_REQUIRED"): ("T04", "수정 리비전 검증 통과", True),
    ("EDITED", "EDITED"): ("T05", "수정 리비전 재저장(여전히 검증 실패)", False),
    ("EDITED", "NEEDS_REANALYSIS"): ("T06", "재분석 필요", True),
    ("EDITED", "REJECTED"): ("T34", "수정 중 거절", False),
    ("REVIEW_REQUIRED", "APPROVED"): ("T07", "사용자 승인", True),
    ("REVIEW_REQUIRED", "REJECTED"): ("T08", "사용자 거절", True),
    ("REVIEW_REQUIRED", "DEFERRED"): ("T09", "사용자 보류", True),
    ("REVIEW_REQUIRED", "EDITED"): ("T10", "검토 중 새 리비전", False),
    ("APPROVED", "SAVING"): ("T11", "CREATE 저널 시작", True),
    ("APPROVED", "CONFLICT"): ("T12", "저장 전 경로 점유/검사 충돌", True),
    ("APPROVED", "EDITED"): ("T13", "승인 후 편집: 새 리비전+새 승인 필요", False),
    ("SAVING", "SAVED"): ("T14", "파일 생성·DB 반영 완료", True),
    ("SAVING", "SAVE_FAILED"): ("T15", "재시도 가능한 저장 실패", True),
    ("SAVING", "NEEDS_RECOVERY"): ("T16", "복구 필요", True),
    ("SAVING", "CONFLICT"): ("T17", "저장 중 경로 경쟁 패배", False),
    ("DEFERRED", "REVIEW_REQUIRED"): ("T18", "보류 해제", True),
    ("DEFERRED", "EDITED"): ("T19", "보류 중 편집", False),
    ("DEFERRED", "REJECTED"): ("T20", "보류 중 거절", False),
    ("CONFLICT", "EDITED"): ("T21", "경로 변경 리비전", True),
    ("CONFLICT", "NEEDS_REANALYSIS"): ("T22", "재분석 필요", True),
    ("CONFLICT", "REJECTED"): ("T23", "충돌 결과 거절", False),
    ("SAVE_FAILED", "SAVING"): ("T24", "저장 재시도", True),
    ("SAVE_FAILED", "NEEDS_RECOVERY"): ("T25", "복구 필요", True),
    ("SAVE_FAILED", "EDITED"): ("T26", "저장 실패 후 편집", False),
    ("SAVE_FAILED", "REJECTED"): ("T27", "저장 실패 결과 거절", False),
    ("NEEDS_REANALYSIS", "GENERATED"): ("T28", "재분석 결과 생성", True),
    ("NEEDS_REANALYSIS", "REJECTED"): ("T29", "재분석 대신 거절", False),
    ("NEEDS_RECOVERY", "SAVED"): ("T30", "복구로 완료 확인", True),
    ("NEEDS_RECOVERY", "REJECTED"): ("T31", "복구 대신 거절 격리", True),
    ("NEEDS_RECOVERY", "SAVE_FAILED"): ("T32", "안전 정리 후 재시도 가능", False),
}


class IllegalTransition(Exception):
    def __init__(self, from_status: str | None, to_status: str, message: str | None = None):
        self.from_status = from_status
        self.to_status = to_status
        super().__init__(message or f"허용되지 않은 상태 전이: {from_status} → {to_status}")


def transition(conn: sqlite3.Connection, result_id: str, to_status: str, *,
               expected_from: str | None = None, reason: str | None = None,
               extra_set: dict | None = None) -> str:
    """결과 상태를 전이한다. 호출자는 열린 트랜잭션 안에서 호출해야 한다. 전이 코드를 돌려준다."""
    row = conn.execute("SELECT status FROM analysis_results WHERE result_id = ?", (result_id,)).fetchone()
    if row is None:
        raise LookupError(f"result not found: {result_id}")
    cur = row["status"]
    if expected_from is not None and cur != expected_from:
        raise IllegalTransition(cur, to_status, f"예상 상태({expected_from})와 현재 상태({cur})가 다릅니다.")
    t = TRANSITIONS.get((cur, to_status))
    if t is None:
        raise IllegalTransition(cur, to_status)
    now = utc_now()
    sets = ["status = ?", "updated_at = ?"]
    params: list = [to_status, now]
    for k, v in (extra_set or {}).items():
        if k not in {"current_revision_id", "target_path", "validation_status", "validation_errors",
                     "validation_warnings", "similar_docs", "recommended_folder_path", "confidence"}:
            raise ValueError(f"bad column: {k}")
        sets.append(f"{k} = ?")
        params.append(v)
    params += [result_id, cur]
    n = conn.execute(f"UPDATE analysis_results SET {', '.join(sets)} WHERE result_id = ? AND status = ?", params).rowcount
    if n != 1:
        raise IllegalTransition(cur, to_status, "동시에 다른 요청이 상태를 바꿨습니다.")
    conn.execute(
        "INSERT INTO state_transitions (transition_id, result_id, from_status, to_status, transition_code, reason, created_at) "
        "VALUES (?,?,?,?,?,?,?)",
        (str(uuid.uuid4()), result_id, cur, to_status, t[0], reason, now),
    )
    return t[0]


# ---------------- Job 상태 계산표 ----------------
# 우선순위가 높은 규칙이 먼저 적용된다.
#   1. NEEDS_RECOVERY 결과가 하나라도 있으면            → NEEDS_RECOVERY
#   2. SAVING 결과가 하나라도 있으면                    → SAVING
#   3. 사용자 조치가 필요한 결과가 하나라도 있으면      → AWAITING_APPROVAL
#      (GENERATED, EDITED, REVIEW_REQUIRED, APPROVED, CONFLICT, SAVE_FAILED, NEEDS_REANALYSIS)
#   4. 보류(DEFERRED)만 남았으면                         → ON_HOLD
#   5. 모두 종료(SAVED/REJECTED): SAVED가 하나라도 있으면 COMPLETED, 전부 REJECTED면 REJECTED
#   6. 결과가 없으면 계산하지 않는다(None) — 실행 단계(UPLOADED/ANALYZING/FAILED/CANCELLED)가 우선
ACTION_STATES = frozenset({"GENERATED", "EDITED", "REVIEW_REQUIRED", "APPROVED", "CONFLICT",
                           "SAVE_FAILED", "NEEDS_REANALYSIS"})


def compute_job_status(result_statuses: list[str]) -> str | None:
    s = set(result_statuses)
    if not s:
        return None
    if "NEEDS_RECOVERY" in s:
        return "NEEDS_RECOVERY"
    if "SAVING" in s:
        return "SAVING"
    if s & ACTION_STATES:
        return "AWAITING_APPROVAL"
    if "DEFERRED" in s:
        return "ON_HOLD"
    if "SAVED" in s:
        return "COMPLETED"
    return "REJECTED"


def recompute_job(conn: sqlite3.Connection, job_id: str) -> str | None:
    """결과 상태로부터 Job 상태를 다시 계산해 저장한다. FAILED/CANCELLED 는 건드리지 않는다."""
    job = conn.execute("SELECT status FROM jobs WHERE job_id = ?", (job_id,)).fetchone()
    if job is None or job["status"] in ("FAILED", "CANCELLED"):
        return None
    sts = [r["status"] for r in conn.execute("SELECT status FROM analysis_results WHERE job_id = ?", (job_id,))]
    new = compute_job_status(sts)
    if new is None:
        return None
    now = utc_now()
    done = now if new in ("COMPLETED", "REJECTED") else None
    conn.execute(
        "UPDATE jobs SET status = ?, updated_at = ?, completed_at = COALESCE(?, completed_at) WHERE job_id = ?",
        (new, now, done, job_id),
    )
    return new
