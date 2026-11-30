"""verify_http.py 를 이 환경에서 시험하기 위한 기준 서버.

stub 으로 import 한 backend.main 의 '실제 라우트 표/핸들러/미들웨어'를 표준 라이브러리 http.server 로 호출한다.
(FastAPI 자체의 동작은 시험하지 않는다. 라우팅 규칙 이외의 HTTP 의미는 이 shim 이 흉내낸다.)
"""
from __future__ import annotations

import asyncio
import importlib
import inspect
import json
import os
import re
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from tests.test_main_adapter import install_stubs


def start(ko_home: str, port: int = 8000):
    routes, middleware, handlers = [], [], {}
    os.environ["KO_HOME"] = ko_home
    os.environ["KO_PORT"] = str(port)
    install_stubs(routes, middleware, handlers)
    for k in [k for k in sys.modules if k.startswith("backend.main")]:
        sys.modules.pop(k)
    main = importlib.import_module("backend.main")
    from backend.services.errors import ServiceError
    handlers["startup"]() if "startup" in handlers else None
    for ev, fn in list(handlers.items()):
        if isinstance(ev, str):
            fn()
    compiled = []
    for r in routes:
        rx = re.compile("^" + re.sub(r"{(\w+)(?::\w+)?}", lambda m: f"(?P<{m.group(1)}>" + (".*" if ":path" in m.group(0) else "[^/]+") + ")", r.path) + "$")
        compiled.append((r, rx))
    guard = middleware[0]

    class Req:
        def __init__(self, headers, method): self.headers, self.method = headers, method

    class H(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        def log_message(self, *a): pass

        def _do(self, method):
            u = urlparse(self.path)
            n = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(n) if n else b""
            headers = {k: v for k, v in self.headers.items()}
            holder = {}

            async def call_next(_req):
                holder["resp"] = self._dispatch(method, u, headers, raw)
                return holder["resp"]
            resp = asyncio.run(guard(Req(headers, method), call_next))
            status = getattr(resp, "status_code", 200)
            content = resp.content
            ctype = "text/html; charset=utf-8" if isinstance(content, str) else "application/json"
            data = (content if isinstance(content, str) else json.dumps(content, ensure_ascii=False)).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            for k, v in getattr(resp, "headers", {}).items():
                self.send_header(k, v)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _dispatch(self, method, u, headers, raw):
            class Resp:
                headers = {}
            r_ = Resp()
            r_.headers = {}
            try:
                if u.path == "/" and method == "GET":
                    r_.status_code, r_.content = 200, main.index().content
                    return r_
                for r, rx in compiled:
                    if method in r.methods and (m := rx.match(u.path)):
                        for dep in (r.deps or []):
                            main.api.security.verify_request({k: v for k, v in headers.items()}, method)
                        kwargs = dict(m.groupdict())
                        sig = inspect.signature(r.fn)
                        q = {k: v[0] for k, v in parse_qs(u.query).items()}
                        for name, p in sig.parameters.items():
                            if name in kwargs:
                                continue
                            ann = p.annotation
                            if isinstance(ann, str):
                                ann = getattr(main, ann, ann)
                            if inspect.isclass(ann) and ann.__module__ == "backend.main":
                                try:
                                    kwargs[name] = ann(**json.loads(raw or b"{}"))
                                except ValueError:
                                    raise ServiceError("BAD_JSON", "잘못된 본문", 422)
                            elif name == "idempotency_key":
                                kwargs[name] = next((v for k, v in headers.items() if k.lower() == "idempotency-key"), None)
                            elif name == "request":
                                kwargs[name] = type("R", (), {"headers": headers, "method": method})()
                            elif name in q:
                                kwargs[name] = int(q[name]) if str(p.annotation) in ('int', "<class 'int'>") else q[name]
                            elif name in ("file",):
                                raise ServiceError("BAD_UPLOAD", "multipart 미지원 shim", 422)
                            elif p.default is not inspect._empty and p.default is not None and not isinstance(p.default, tuple):
                                kwargs[name] = p.default
                            elif p.default is None or isinstance(p.default, tuple):
                                kwargs[name] = None if p.default is None else (q.get(name))
                            else:
                                raise ServiceError("MISSING_PARAM", f"필수 매개변수 {name}", 422)
                        out = r.fn(**kwargs)
                        if inspect.iscoroutine(out):
                            out = asyncio.run(out)
                        if hasattr(out, "content") and isinstance(out.content, str):
                            r_.status_code, r_.content = 200, out.content
                        else:
                            r_.status_code, r_.content = (201 if (method == "POST" and r.path in ("/api/sources", "/api/results/{result_id}/revisions")) else 202 if r.path in ("/api/jobs", "/api/jobs/{job_id}/retry") and method == "POST" else 200), out
                        return r_
                r_.status_code, r_.content = 404, {"detail": {"code": "NOT_FOUND", "message": "경로 없음"}}
                return r_
            except ServiceError as exc:
                r_.status_code, r_.content = exc.status_code, {"detail": {"code": exc.code, "message": exc.message, **exc.extra}}
                return r_

        def do_GET(self): self._do("GET")
        def do_POST(self): self._do("POST")

    srv = ThreadingHTTPServer(("127.0.0.1", port), H)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv, main
