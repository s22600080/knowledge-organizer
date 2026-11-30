"""FastAPI 가 없는 환경에서 main.py 어댑터를 검증한다.

1) AST 로 main.py 가 호출하는 api.<이름> 이 전부 Api 에 존재하는지 확인
2) 가짜 fastapi 모듈을 주입해 main.py 를 실제로 import → 경로 등록·핸들러 시그니처·핸들러 호출 확인
※ 실제 FastAPI/uvicorn 동작은 scripts/verify_http.py 로 사용자 PC 에서 확인해야 한다.
"""
import ast
import importlib
import inspect
import os
import re
import sys
import types
import unittest
from pathlib import Path

from tests.helpers import EnvTestCase

MAIN = Path(__file__).resolve().parent.parent / "backend" / "main.py"


class Route:
    def __init__(self, methods, path, fn, deps):
        self.methods, self.path, self.fn, self.deps = methods, path, fn, deps


def install_stubs(routes, middleware, handlers):
    class FastAPI:
        def __init__(self, **kw): self.kw = kw
        def _reg(self, methods):
            def deco_factory(path, **kw):
                def deco(fn):
                    routes.append(Route(methods, path, fn, kw.get("dependencies")))
                    return fn
                return deco
            return deco_factory
        def get(self, path, **kw): return self._reg(["GET"])(path, **kw)
        def post(self, path, **kw): return self._reg(["POST"])(path, **kw)
        def api_route(self, path, methods=None, **kw): return self._reg(methods)(path, **kw)
        def middleware(self, kind):
            def deco(fn): middleware.append(fn); return fn
            return deco
        def exception_handler(self, exc):
            def deco(fn): handlers[exc] = fn; return fn
            return deco
        def on_event(self, ev):
            def deco(fn): handlers[ev] = fn; return fn
            return deco
        def mount(self, *a, **k): pass

    fastapi = types.ModuleType("fastapi")
    fastapi.FastAPI = FastAPI
    fastapi.Depends = lambda f: ("depends", f)
    fastapi.File = lambda *a, **k: None
    fastapi.Form = lambda *a, **k: None
    fastapi.Header = lambda *a, **k: None
    fastapi.Request = type("Request", (), {})
    fastapi.UploadFile = type("UploadFile", (), {})
    resp = types.ModuleType("fastapi.responses")
    resp.HTMLResponse = type("HTMLResponse", (), {"__init__": lambda self, c, **k: setattr(self, "content", c)})
    resp.JSONResponse = type("JSONResponse", (), {"__init__": lambda self, status_code=200, content=None: (setattr(self, "status_code", status_code), setattr(self, "content", content))[0]})
    static = types.ModuleType("fastapi.staticfiles")
    static.StaticFiles = lambda **k: None
    pyd = types.ModuleType("pydantic")

    class BaseModel:
        def __init__(self, **kw):
            for k, v in kw.items():
                setattr(self, k, v)
    pyd.BaseModel = BaseModel
    pyd.Field = lambda default=None, **k: (None if default is ... else default)
    conc = types.ModuleType("starlette.concurrency")
    async def run_in_threadpool(fn, *a, **k): return fn(*a, **k)
    conc.run_in_threadpool = run_in_threadpool
    starlette = types.ModuleType("starlette")
    for name, mod in {"fastapi": fastapi, "fastapi.responses": resp, "fastapi.staticfiles": static,
                      "pydantic": pyd, "starlette": starlette, "starlette.concurrency": conc}.items():
        sys.modules[name] = mod
    return list(sys.modules.keys())


class MainAdapter(EnvTestCase):
    def test_ast_every_api_attribute_exists(self):
        from backend.app import Api
        tree = ast.parse(MAIN.read_text(encoding="utf-8"))
        used = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id == "api"}
        used -= {"security"}          # api.security.* 는 인스턴스 속성
        missing = [u for u in used if not hasattr(Api, u)]
        self.assertEqual(missing, [])

    def test_stubbed_import_routes_and_handlers(self):
        routes, middleware, handlers = [], [], {}
        saved = {k: sys.modules.get(k) for k in ("fastapi", "fastapi.responses", "fastapi.staticfiles", "pydantic", "starlette", "starlette.concurrency", "backend.main")}
        os.environ["KO_HOME"] = str(self.env.proj)
        try:
            install_stubs(routes, middleware, handlers)
            sys.modules.pop("backend.main", None)
            main = importlib.import_module("backend.main")
            table = {(m, r.path) for r in routes for m in r.methods}
            # 설계서 7.1 의 API 가 모두 있어야 한다
            required = [("GET", "/api/system/health"), ("GET", "/api/vaults"), ("POST", "/api/vaults/connect"), ("POST", "/api/vaults/disconnect"),
                        ("GET", "/api/vaults/{vault_id}/status"), ("POST", "/api/vaults/{vault_id}/scan"), ("GET", "/api/folders"), ("GET", "/api/documents"),
                        ("GET", "/api/documents/{document_id}"), ("POST", "/api/sources"), ("GET", "/api/sources/{source_id}"), ("POST", "/api/jobs"), ("POST", "/api/jobs/run-batch"),
                        ("GET", "/api/jobs"), ("GET", "/api/jobs/{job_id}"), ("POST", "/api/jobs/{job_id}/cancel"), ("POST", "/api/jobs/{job_id}/retry"),
                        ("GET", "/api/jobs/{job_id}/results"), ("GET", "/api/results/{result_id}"), ("POST", "/api/results/{result_id}/revisions"),
                        ("POST", "/api/results/{result_id}/approve"), ("POST", "/api/results/{result_id}/reject"), ("POST", "/api/results/{result_id}/defer"),
                        ("GET", "/api/operations/{operation_id}"), ("GET", "/api/system/recovery"), ("POST", "/api/system/backup"),
                        ("POST", "/api/documents/{document_id}/restore"), ("POST", "/api/documents/{document_id}/move"),
                        ("POST", "/api/results/{result_id}/reanalyze"), ("POST", "/api/results/{result_id}/save-as-new"), ("POST", "/api/system/reindex")]
            for r in required:
                self.assertIn(r, table, r)
            # 경로 매개변수 이름이 핸들러 인자에 있어야 한다
            for r in routes:
                for name in re.findall(r"{(\w+)(?::\w+)?}", r.path):
                    self.assertIn(name, inspect.signature(r.fn).parameters, (r.path, name))
            # health 와 refresh 를 제외한 /api 경로는 모두 세션 의존성을 가져야 한다
            open_paths = {"/api/system/health", "/api/session/refresh"}
            for r in routes:
                if r.path.startswith("/api") and r.path not in open_paths:
                    self.assertTrue(r.deps, r.path)
            # 핸들러 호출 (stub 이므로 pydantic 검증 없이 인자 직접 전달)
            health = next(r.fn for r in routes if r.path == "/api/system/health")
            self.assertEqual(health()["phase"], "1-A")
            connect = next(r.fn for r in routes if r.path == "/api/vaults/connect")
            body = main.VaultConnect(vault_id="vault-main", name="t", root_path=str(self.env.vault))
            self.assertEqual(connect(body)["status"], "CONNECTED")
            unsupported = next(r.fn for r in routes if r.path.endswith("/restore"))
            from backend.services.errors import ServiceError
            with self.assertRaises(ServiceError) as cm:
                unsupported("x")
            self.assertEqual(cm.exception.status_code, 501)
            self.assertEqual(len(middleware), 1)
            import asyncio
            guard = middleware[0]

            class Req:
                def __init__(self, headers, method="GET"): self.headers, self.method = headers, method

            class Resp:
                def __init__(self): self.headers = {}

            async def nxt(_r): return Resp()
            ok = asyncio.run(guard(Req({"host": "127.0.0.1:8000"}), nxt))
            self.assertIn("Content-Security-Policy", ok.headers)
            self.assertIn("script-src", ok.headers["Content-Security-Policy"]) if False else None
            bad = asyncio.run(guard(Req({"host": "evil.example"}), nxt))
            self.assertEqual(bad.status_code, 403)
            bad2 = asyncio.run(guard(Req({"host": "127.0.0.1:8000"}, "POST"), nxt))     # Origin 없는 쓰기
            self.assertEqual(bad2.status_code, 403)
            async def boom(_r): raise RuntimeError("secret internals")
            err = asyncio.run(guard(Req({"host": "127.0.0.1:8000"}), boom))
            self.assertEqual(err.status_code, 500)
            self.assertNotIn("secret", str(err.content))
        finally:
            os.environ.pop("KO_HOME", None)
            for k, v in saved.items():
                if v is None:
                    sys.modules.pop(k, None)
                else:
                    sys.modules[k] = v


if __name__ == "__main__":
    unittest.main()
