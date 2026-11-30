"""실행 중인 서버(FastAPI)에 대한 HTTP 수준 확인 스크립트. 사용자 PC 에서 서버를 띄운 뒤 실행한다.

  python -m backend.main            # 다른 터미널에서
  python scripts/verify_http.py [--base http://127.0.0.1:8000]

임시 Vault(임시 폴더)를 만들어 연결하므로 실제 Vault 를 건드리지 않는다. 종료 시 DB 의 'vault-main' 연결 정보가
임시 경로로 바뀌므로, 확인 후 UI 에서 실제 Vault 를 다시 연결하세요(테스트용 DB 를 쓰려면 KO_HOME 을 임시 폴더로 지정).
"""
from __future__ import annotations

import argparse
import http.client
import json
import os
import re
import shutil
import sys
import tempfile
import time
import uuid
from urllib.parse import urlparse

results: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    results.append((name, bool(ok), detail))
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail and not ok else ""))


class Client:
    def __init__(self, base: str):
        u = urlparse(base)
        self.host, self.port = u.hostname, u.port or 80
        self.origin = f"{u.scheme}://{u.hostname}:{self.port}"
        self.token = ""

    def req(self, method, path, body=None, headers=None, raw=None, host=None, origin="auto", token="auto"):
        conn = http.client.HTTPConnection(self.host, self.port, timeout=30)
        h = {"Host": host or f"{self.host}:{self.port}"}
        if origin == "auto":
            if method != "GET":
                h["Origin"] = self.origin
        elif origin:
            h["Origin"] = origin
        t = self.token if token == "auto" else token
        if t:
            h["X-Session-Token"] = t
        data = raw
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            h["Content-Type"] = "application/json"
        h.update(headers or {})
        conn.request(method, path, body=data, headers=h)
        r = conn.getresponse()
        txt = r.read().decode("utf-8", errors="replace")
        hdrs = {k.lower(): v for k, v in r.getheaders()}
        conn.close()
        try:
            js = json.loads(txt)
        except ValueError:
            js = None
        return r.status, js, txt, hdrs


def code_of(js) -> str:
    d = (js or {}).get("detail")
    return d.get("code") if isinstance(d, dict) else str(d)


def main() -> int:
    try:
        return _main()
    except Exception as exc:  # noqa: BLE001  스크립트 오류도 실패로 보고
        check("스크립트 실행 중 예외", False, repr(exc))
        return finish()


def _main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8000")
    args = ap.parse_args()
    c = Client(args.base)
    tmp = tempfile.mkdtemp(prefix="ko_verify_")
    vault = os.path.join(tmp, "vault")
    os.makedirs(os.path.join(vault, "강의"))
    with open(os.path.join(vault, "강의", "기존.md"), "w", encoding="utf-8") as f:
        f.write("---\ntitle: 기존\n---\n기존 내용\n")
    ds = os.path.join(vault, "Digital Self")
    os.makedirs(ds)
    with open(os.path.join(ds, "secret.md"), "w", encoding="utf-8") as f:
        f.write("DS_SECRET")
    try:
        # --- 페이지/보안
        st, _, html, hd = c.req("GET", "/", token="")
        m = re.search(r'name="ko-session" content="([^"]+)"', html)
        check("index 제공 + 세션 토큰 주입", st == 200 and bool(m) and m.group(1) != "__SESSION_TOKEN__", f"status={st}")
        c.token = m.group(1) if m else ""
        check("보안 헤더(CSP·nosniff·no-store)", "content-security-policy" in hd and hd.get("x-content-type-options") == "nosniff" and "no-store" in hd.get("cache-control", ""), str(hd))
        st, js, _, _ = c.req("GET", "/api/system/health", host="evil.example.com")
        check("잘못된 Host 거부", st == 403, f"status={st}")
        st, js, _, _ = c.req("GET", "/", host="evil.example.com", token="")
        check("잘못된 Host 로 페이지(토큰) 접근 거부", st == 403, f"status={st}")
        st, js, _, _ = c.req("POST", "/api/vaults/connect", body={"name": "x", "root_path": vault}, origin="http://evil.example.com")
        check("잘못된 Origin 거부", st == 403, f"status={st}")
        st, js, _, _ = c.req("POST", "/api/vaults/connect", body={"name": "x", "root_path": vault}, origin="")
        check("Origin 없는 쓰기 거부", st == 403, f"status={st}")
        st, js, _, _ = c.req("GET", "/api/jobs", token="")
        check("세션 토큰 없으면 401", st == 401, f"status={st}")
        st, js, _, _ = c.req("GET", "/api/jobs", token="wrong")
        check("틀린 토큰 401", st == 401, f"status={st}")
        st, js, _, _ = c.req("GET", "/api/system/health", token="")
        check("health 는 토큰 없이 가능", st == 200 and js.get("phase") == "1-A", f"status={st}")
        check("health 에 Vault 절대 경로 미노출", "root_path" not in json.dumps(js), json.dumps(js)[:200])
        key = os.getenv("ANTHROPIC_API_KEY") or os.getenv("KO_ANTHROPIC_API_KEY")
        if key:
            check("health 에 API 키 미노출", key not in json.dumps(js))
        st, js, _, _ = c.req("GET", "/api/session/refresh", origin="", token="")
        check("출처 증거 없는 세션 갱신 거부", st == 403, f"status={st}")
        st, js, _, _ = c.req("GET", "/api/session/refresh", headers={"Sec-Fetch-Site": "same-origin"}, token="")
        ok_refresh = st == 200 and bool(js and js.get("token"))
        check("같은 출처 세션 갱신", ok_refresh, f"status={st}")
        if ok_refresh:
            c.token = js["token"]

        # --- Vault + 인덱싱
        st, js, _, _ = c.req("POST", "/api/vaults/connect", body={"vault_id": "vault-main", "name": "verify", "root_path": vault})
        check("Vault 연결·스캔", st == 200 and js["status"] == "CONNECTED" and js["document_count"] == 1, f"{st} {js}")
        st, js, _, _ = c.req("GET", "/api/folders?vault_id=vault-main")
        paths = [f["path"] for f in (js or {}).get("folders", [])]
        check("Digital Self 폴더가 인덱스에 없음", paths == ["강의"], str(paths))

        # --- 입력 → Job → 결과
        st, js, _, _ = c.req("POST", "/api/sources", body={"vault_id": "vault-main", "input_type": "PASTE", "raw_text": "   "})
        check("공백 본문 거부", st == 400 and code_of(js) == "EMPTY_TEXT", f"{st} {js}")
        text = f"회의에서 배포 일정을 확정했다. 검증 {uuid.uuid4()}"
        st, js, _, _ = c.req("POST", "/api/sources", body={"vault_id": "vault-main", "input_type": "PASTE", "raw_text": text})
        check("원본 저장 201", st == 201 and not js["is_duplicate"], f"{st} {js}")
        src = js["source_id"]
        st, js, _, _ = c.req("POST", "/api/sources", body={"vault_id": "vault-main", "input_type": "PASTE", "raw_text": text})
        check("동일 원본 재입력 → 중복 안내", st == 201 and js["is_duplicate"] and js["source_id"] == src, f"{st} {js}")
        fid = c.req("GET", "/api/folders?vault_id=vault-main")[1]["folders"][0]["folder_id"]
        st, js, _, _ = c.req("POST", "/api/jobs", body={"source_id": src, "vault_id": "vault-main", "target_folder_id": fid, "title_hint": "검증 노트"})
        check("Job 생성 202", st == 202, f"{st} {js}")
        job = js["job_id"]
        status = ""
        for _ in range(120):
            st, js, _, _ = c.req("GET", f"/api/jobs/{job}")
            status = js["status"]
            if status not in ("UPLOADED", "ANALYZING"):
                break
            time.sleep(0.5)
        check("Job 이 AWAITING_APPROVAL 도달", status == "AWAITING_APPROVAL", f"status={status} {js.get('error_code')} {js.get('error_message')}")
        if status != "AWAITING_APPROVAL":
            return finish()
        st, js, _, _ = c.req("GET", f"/api/jobs/{job}/results")
        r = js["results"][0]
        check("결과 REVIEW_REQUIRED + 안전 검사 포함", r["status"] == "REVIEW_REQUIRED" and bool(r.get("safety_checks")), r["status"])
        rid, rev, path = r["result_id"], r["current_revision_id"], r["proposed_path"]
        check("파일은 승인 전에 만들어지지 않음", not os.path.exists(os.path.join(vault, *path.split("/"))))

        # --- 리비전/승인 규칙
        st, js, _, _ = c.req("POST", f"/api/results/{rid}/revisions", body={"base_revision_id": rev, "proposed_path": "../밖.md", "markdown_content": r["markdown_content"]})
        bad_rev = js["revision_id"] if st == 201 else None
        check("경로 traversal 리비전은 검증 실패로 기록", st == 201 and js["validation_status"] == "FAILED" and js["status"] == "EDITED", f"{st} {js}")
        st, js, _, _ = c.req("POST", f"/api/results/{rid}/revisions", body={"base_revision_id": rev, "proposed_path": path, "markdown_content": r["markdown_content"] + "- x\n"})
        check("오래된 기준 리비전 → 409", st == 409, f"{st} {js}")
        md2 = r["markdown_content"].rstrip("\n") + "\n- 사용자가 추가\n"
        st, js, _, _ = c.req("POST", f"/api/results/{rid}/revisions", body={"base_revision_id": bad_rev, "proposed_path": path, "markdown_content": md2})
        check("정상 리비전 저장 → REVIEW_REQUIRED", st == 201 and js["status"] == "REVIEW_REQUIRED", f"{st} {js}")
        rev2 = js["revision_id"]
        st, js, _, _ = c.req("POST", f"/api/results/{rid}/approve", body={"revision_id": rev2, "approved_path": path})
        check("Idempotency-Key 없으면 400", st == 400 and code_of(js) == "MISSING_IDEMPOTENCY_KEY", f"{st} {js}")
        st, js, _, _ = c.req("POST", f"/api/results/{rid}/approve", body={"revision_id": rev, "approved_path": path}, headers={"Idempotency-Key": "k-old"})
        check("이전 리비전 승인 → 409", st == 409, f"{st} {js}")
        key = f"verify-{uuid.uuid4()}"
        st, js, _, _ = c.req("POST", f"/api/results/{rid}/approve", body={"revision_id": rev2, "approved_path": path}, headers={"Idempotency-Key": key})
        check("승인 → 새 파일 생성", st == 200 and js.get("status") == "SAVED", f"{st} {js}")
        target = os.path.join(vault, *path.split("/"))
        check("파일 내용 = 승인된 리비전", os.path.exists(target) and "사용자가 추가" in open(target, encoding="utf-8").read())
        st, js2, _, _ = c.req("POST", f"/api/results/{rid}/approve", body={"revision_id": rev2, "approved_path": path}, headers={"Idempotency-Key": key})
        check("같은 키 재요청 → 재생(중복 없음)", st == 200 and js2.get("replayed") and js2["operation_id"] == js["operation_id"], f"{st} {js2}")
        st, js2, _, _ = c.req("POST", f"/api/results/{rid}/approve", body={"revision_id": rev2, "approved_path": "강의/다른.md"}, headers={"Idempotency-Key": key})
        check("같은 키 + 다른 요청 → 409", st == 409, f"{st} {js2}")
        check("강의 폴더에 파일 2개(기존+신규), 임시 파일 없음", sorted(os.listdir(os.path.join(vault, "강의"))) == sorted(["기존.md", os.path.basename(target)]), str(os.listdir(os.path.join(vault, "강의"))))
        check("기존 노트 변경 없음", open(os.path.join(vault, "강의", "기존.md"), encoding="utf-8").read() == "---\ntitle: 기존\n---\n기존 내용\n")

        # --- 차단 API / 기타
        st, js, _, _ = c.req("POST", "/api/documents/x/move", body={})
        check("MOVE → 501 PHASE_NOT_SUPPORTED", st == 501 and code_of(js) == "PHASE_NOT_SUPPORTED", f"{st} {js}")
        st, js, _, _ = c.req("POST", f"/api/results/{rid}/reanalyze", body={})
        check("reanalyze → 501", st == 501, f"{st}")
        st, js, _, _ = c.req("GET", "/api/conflicts/anything")
        check("conflicts/* → 501", st == 501, f"{st}")
        st, js, _, _ = c.req("POST", "/api/system/backup", body={})
        check("SQLite 백업 + 무결성", st == 200 and js.get("integrity") == "ok", f"{st} {js}")
        st, js, _, _ = c.req("GET", "/api/system/recovery")
        check("미완료 저널 없음", st == 200 and js["pending_count"] == 0, f"{st} {js}")
        st, js, _, _ = c.req("POST", "/api/sources/upload-txt", raw=b"x", headers={"Content-Type": "multipart/form-data; boundary=zz"})
        check("잘못된 업로드 요청은 4xx", 400 <= st < 500, f"status={st}")
        return finish()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def finish() -> int:
    bad = [r for r in results if not r[1]]
    print(f"\n{len(results) - len(bad)}/{len(results)} 통과")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
