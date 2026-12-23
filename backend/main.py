"""FastAPI 진입점 — 얇은 HTTP 어댑터. 동작은 전부 backend/app.py(Api)에 있다.

실행:  python -m backend.main        (또는 scripts/run.py)
검증: scripts/verify_http.py 와 tests/ 로 확인한다 (docs/VERIFICATION_STATUS.md 참조).
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
import os
from pathlib import Path

from fastapi import Depends, FastAPI, File, Form, Header, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from backend.app import Api
from backend.core.config import AppConfig
from backend.services.create_journal_service import JournalSaveError
from backend.services.errors import ServiceError

BASE_DIR = Path(__file__).resolve().parent.parent
FRONTEND_DIR = BASE_DIR / "frontend"
# 데이터(DB·로그·백업) 위치. 기본은 프로젝트 폴더, KO_HOME 으로 Vault 밖의 다른 곳을 지정할 수 있다.
DATA_DIR = Path(os.getenv("KO_HOME") or BASE_DIR).resolve()
config = AppConfig.from_env(DATA_DIR)
_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="ko-job")   # 참조를 유지해 작업이 사라지지 않게 한다
api = Api(config, submit=lambda fn, args: _executor.submit(fn, *args))

@asynccontextmanager
async def lifespan(_app: FastAPI):
    api.startup()
    yield


app = FastAPI(title="Knowledge Organizer (1-A)", version="1.5.0-1A", docs_url=None, redoc_url=None, openapi_url=None,
              lifespan=lifespan)


def _err(exc: ServiceError) -> JSONResponse:
    return JSONResponse(status_code=exc.status_code,
                        content={"detail": {"code": exc.code, "message": exc.message, **exc.extra}})


@app.middleware("http")
async def guard(request: Request, call_next):
    # 모든 요청(정적 파일 포함)에 Host/Origin 검사: DNS rebinding 으로 페이지·토큰을 읽는 것을 막는다.
    try:
        api.security.check_host_origin(dict(request.headers), request.method)
    except ServiceError as exc:
        return _err(exc)
    try:
        resp = await call_next(request)
    except ServiceError as exc:
        return _err(exc)
    except Exception:  # noqa: BLE001  내부 정보를 응답에 싣지 않는다
        return JSONResponse(status_code=500, content={"detail": {"code": "INTERNAL_ERROR", "message": "내부 오류가 발생했습니다."}})
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Cache-Control"] = "no-store"
    resp.headers["Content-Security-Policy"] = "default-src 'self'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
    return resp


@app.exception_handler(ServiceError)
async def _svc(_req: Request, exc: ServiceError):
    return _err(exc)


def session(request: Request) -> None:
    api.security.verify_request(dict(request.headers), request.method)


S = [Depends(session)]


class VaultConnect(BaseModel):
    vault_id: str = Field(default="vault-main", min_length=1, max_length=64)
    name: str = Field(..., min_length=1, max_length=100)
    root_path: str = Field(..., min_length=1, max_length=1000)


class SourceCreate(BaseModel):
    vault_id: str
    input_type: str = Field(..., pattern="^(TXT|PASTE)$")
    filename: str | None = None
    raw_text: str = Field(..., min_length=1)


class JobCreate(BaseModel):
    source_id: str
    vault_id: str
    title_hint: str | None = Field(default=None, max_length=200)
    target_folder_id: str | None = None


class RevisionCreate(BaseModel):
    base_revision_id: str
    proposed_path: str
    markdown_content: str = Field(..., min_length=1)


class Approve(BaseModel):
    revision_id: str
    approved_path: str
    client_content_hash: str | None = Field(default=None, min_length=64, max_length=64)


class Decision(BaseModel):
    revision_id: str
    note: str | None = Field(default=None, max_length=500)


class RecoveryAction(BaseModel):
    action: str = Field(..., pattern="^(AUTO_SAFE|REJECT_ISOLATE)$")


# ---- 세션/시스템
@app.get("/api/session/refresh")
def session_refresh(request: Request) -> dict:
    return {"token": api.security.refresh(dict(request.headers))}


@app.get("/api/system/health")
def health() -> dict:
    return api.health()


@app.get("/api/system/recovery", dependencies=S)
def recovery_list() -> dict:
    return api.recovery_list()


@app.post("/api/system/recovery/{operation_id}", dependencies=S)
def recovery_run(operation_id: str, body: RecoveryAction) -> dict:
    return api.recovery_run(operation_id, body.action)


@app.post("/api/system/backup", dependencies=S)
def backup() -> dict:
    return api.backup()


@app.get("/api/system/usage", dependencies=S)
def usage() -> dict:
    return api.usage()


@app.post("/api/system/reindex", dependencies=S)
def reindex(vault_id: str = "vault-main") -> dict:
    return api.vault_rescan(vault_id)


# ---- Vault / 폴더 / 문서
@app.get("/api/vaults", dependencies=S)
def vaults() -> dict:
    return api.vaults_list()


@app.get("/api/vaults/candidates", dependencies=S)
def vault_candidates() -> dict:
    return api.vault_candidates()


@app.post("/api/vaults/connect", dependencies=S)
def vault_connect(body: VaultConnect) -> dict:
    return api.vault_connect(body.vault_id, body.name, body.root_path)


@app.post("/api/vaults/disconnect", dependencies=S)
def vault_disconnect(vault_id: str = "vault-main") -> dict:
    return api.vault_disconnect(vault_id)


@app.get("/api/vaults/{vault_id}/status", dependencies=S)
def vault_status(vault_id: str) -> dict:
    return api.vault_status(vault_id)


@app.post("/api/vaults/{vault_id}/scan", dependencies=S)
def vault_scan(vault_id: str) -> dict:
    return api.vault_rescan(vault_id)


@app.get("/api/folders", dependencies=S)
def folders(vault_id: str) -> dict:
    return api.folders(vault_id)


@app.get("/api/documents", dependencies=S)
def documents(vault_id: str, q: str | None = None, limit: int = 100) -> dict:
    return api.documents(vault_id, q, limit)


@app.get("/api/documents/{document_id}", dependencies=S)
def document_get(document_id: str) -> dict:
    return api.document_preview(document_id)


@app.post("/api/documents/{document_id}/restore", dependencies=S)
@app.post("/api/documents/{document_id}/move", dependencies=S)
def doc_unsupported(document_id: str) -> dict:
    return api.unsupported("문서 복원/이동")


# ---- Source / Job
@app.post("/api/sources", dependencies=S, status_code=201)
def source_create(body: SourceCreate) -> dict:
    return api.source_create(body.vault_id, body.input_type, body.filename, body.raw_text)


@app.post("/api/sources/upload-txt", dependencies=S, status_code=201)
async def source_upload(vault_id: str = Form(...), file: UploadFile = File(...)) -> dict:
    data = await file.read(config.max_source_bytes + 1)
    return await run_in_threadpool(api.source_upload_txt, vault_id, file.filename or "", data)


@app.get("/api/sources/{source_id}", dependencies=S)
def source_get(source_id: str) -> dict:
    return api.source_get(source_id)


@app.post("/api/jobs", dependencies=S, status_code=202)
def job_create(body: JobCreate) -> dict:
    return api.job_create(body.source_id, body.vault_id, body.title_hint, body.target_folder_id)


@app.post("/api/jobs/run-batch", dependencies=S, status_code=202)
def run_batch() -> dict:
    return api.run_batch()


@app.get("/api/jobs", dependencies=S)
def jobs_list(status: str | None = None, limit: int = 50) -> dict:
    return api.jobs_list(status, max(1, min(limit, 200)))


@app.get("/api/jobs/{job_id}", dependencies=S)
def job_get(job_id: str) -> dict:
    return api.job_get(job_id)


@app.post("/api/jobs/{job_id}/cancel", dependencies=S)
def job_cancel(job_id: str) -> dict:
    return api.job_cancel(job_id)


@app.post("/api/jobs/{job_id}/retry", dependencies=S, status_code=202)
def job_retry(job_id: str) -> dict:
    return api.job_retry(job_id)


@app.get("/api/jobs/{job_id}/results", dependencies=S)
def job_results(job_id: str) -> dict:
    return api.job_results(job_id)


# ---- Result
@app.get("/api/results/{result_id}", dependencies=S)
def result_get(result_id: str) -> dict:
    return api.result_get(result_id)


@app.get("/api/results/{result_id}/revisions", dependencies=S)
def revisions(result_id: str) -> dict:
    return api.revisions_list(result_id)


@app.get("/api/results/{result_id}/revisions/{revision_id}", dependencies=S)
def revision_get(result_id: str, revision_id: str) -> dict:
    return api.revision_get(result_id, revision_id)


@app.post("/api/results/{result_id}/revisions", dependencies=S, status_code=201)
def revision_create(result_id: str, body: RevisionCreate) -> dict:
    return api.revision_create(result_id, body.base_revision_id, body.proposed_path, body.markdown_content)


@app.post("/api/results/{result_id}/approve", dependencies=S)
def approve(result_id: str, body: Approve, idempotency_key: str | None = Header(default=None, alias="Idempotency-Key")) -> dict:
    return api.approve(result_id, body.revision_id, body.approved_path, body.client_content_hash, idempotency_key)


@app.post("/api/results/{result_id}/reject", dependencies=S)
def reject(result_id: str, body: Decision) -> dict:
    return api.reject(result_id, body.revision_id, body.note)


@app.post("/api/results/{result_id}/defer", dependencies=S)
def defer(result_id: str, body: Decision) -> dict:
    return api.defer(result_id, body.revision_id, body.note)


@app.post("/api/results/{result_id}/resume", dependencies=S)
def resume(result_id: str) -> dict:
    return api.resume(result_id)


@app.post("/api/results/{result_id}/reanalyze", dependencies=S)
@app.post("/api/results/{result_id}/save-as-new", dependencies=S)
def result_unsupported(result_id: str) -> dict:
    return api.unsupported("재분석(UPDATE)/다른 이름 저장")


@app.api_route("/api/conflicts/{path:path}", methods=["GET", "POST"], dependencies=S)
def conflicts_unsupported(path: str) -> dict:
    return api.unsupported("고급 충돌 해결")


@app.get("/api/operations/{operation_id}", dependencies=S)
def operation_get(operation_id: str) -> dict:
    return api.operation_get(operation_id)


@app.get("/api/history/{kind}", dependencies=S)
def history(kind: str, limit: int = 100) -> dict:
    return api.history(kind, limit)


# ---- 프론트엔드
if FRONTEND_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")

    @app.get("/", response_class=HTMLResponse)
    def index() -> HTMLResponse:
        html = (FRONTEND_DIR / "index.html").read_text(encoding="utf-8")
        return HTMLResponse(html.replace("__SESSION_TOKEN__", api.security.session_token))


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host=config.host, port=config.port, log_level="info")
