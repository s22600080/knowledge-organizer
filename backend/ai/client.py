"""LLM 클라이언트 인터페이스.

- HeuristicClient : LLM 없이 규칙으로 구조 JSON 을 만든다(키 없는 환경, 화면에 'HEURISTIC' 표시).
- AnthropicClient : Anthropic Messages API / Message Batches API (표준 라이브러리 urllib 만 사용).
  ※ 이 구현은 실제 API 에 연결해 검증하지 못했다(개발 환경에 키·네트워크 없음). 요청/응답 형식은 문서 기준이며,
     scripts/verify_llm.py 로 사용자 PC 에서 먼저 확인할 것.
- API 키는 환경변수(ANTHROPIC_API_KEY 또는 KO_ANTHROPIC_API_KEY)에서만 읽고 로그·응답·DB 에 남기지 않는다.
"""
from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field


class LLMError(Exception):
    def __init__(self, message: str, retryable: bool = False):
        super().__init__(message)
        self.retryable = retryable


class LLMOutputError(LLMError):
    """모델이 약속한 JSON 형식을 지키지 않음."""

    def __init__(self, message: str):
        super().__init__(message, retryable=True)


@dataclass
class LLMRequest:
    custom_id: str
    stage: str
    model: str
    system: str
    user: str
    max_tokens: int = 2000


@dataclass
class LLMResponse:
    custom_id: str
    text: str
    input_tokens: int = 0
    output_tokens: int = 0
    model: str = ""
    error: str | None = None


class LLMClient:
    name = "base"
    is_llm = True

    def complete(self, req: LLMRequest) -> LLMResponse:  # pragma: no cover - interface
        raise NotImplementedError

    def complete_batch(self, reqs: list[LLMRequest]) -> list[LLMResponse]:
        """기본 구현은 순차 호출. Anthropic 구현은 Message Batches 로 한 번에 보낸다."""
        return [self.complete(r) for r in reqs]


_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.I)


def parse_json_output(text: str) -> dict:
    t = _FENCE.sub("", (text or "").strip()).strip()
    if not t.startswith("{"):
        i, j = t.find("{"), t.rfind("}")
        if i == -1 or j <= i:
            raise LLMOutputError("모델 출력에서 JSON 객체를 찾지 못했습니다.")
        t = t[i:j + 1]
    try:
        data = json.loads(t)
    except json.JSONDecodeError as exc:
        raise LLMOutputError(f"JSON 해석 실패: {exc.msg}") from exc
    if not isinstance(data, dict):
        raise LLMOutputError("JSON 최상위가 객체가 아닙니다.")
    return data


class AnthropicClient(LLMClient):
    name = "anthropic"
    API = "https://api.anthropic.com"
    VERSION = "2023-06-01"

    def __init__(self, api_key: str | None = None, *, timeout: int = 120, batch_poll_seconds: float = 15.0,
                 batch_max_wait_seconds: float = 24 * 3600):
        self._key = api_key or os.getenv("KO_ANTHROPIC_API_KEY") or os.getenv("ANTHROPIC_API_KEY") or ""
        if not self._key:
            raise LLMError("API 키가 설정되지 않았습니다(ANTHROPIC_API_KEY).", retryable=False)
        self.timeout = timeout
        self.batch_poll_seconds = batch_poll_seconds
        self.batch_max_wait_seconds = batch_max_wait_seconds

    def _call(self, method: str, url: str, body: dict | None = None) -> bytes:
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(url, data=data, method=method, headers={
            "x-api-key": self._key, "anthropic-version": self.VERSION, "content-type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                return r.read()
        except urllib.error.HTTPError as exc:
            retry = exc.code in (408, 409, 429, 500, 502, 503, 504, 529)
            try:
                detail = json.loads(exc.read().decode("utf-8")).get("error", {}).get("message", "")
            except Exception:  # noqa: BLE001
                detail = ""
            raise LLMError(f"Anthropic API 오류 {exc.code}: {detail[:200]}", retryable=retry) from None
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise LLMError(f"네트워크 오류: {type(exc).__name__}", retryable=True) from None

    @staticmethod
    def _params(r: LLMRequest) -> dict:
        return {"model": r.model, "max_tokens": r.max_tokens, "system": r.system,
                "messages": [{"role": "user", "content": r.user}]}

    @staticmethod
    def _text(message: dict) -> str:
        return "".join(b.get("text", "") for b in message.get("content", []) if b.get("type") == "text")

    def complete(self, req: LLMRequest) -> LLMResponse:
        raw = self._call("POST", f"{self.API}/v1/messages", self._params(req))
        m = json.loads(raw.decode("utf-8"))
        u = m.get("usage", {})
        return LLMResponse(req.custom_id, self._text(m), int(u.get("input_tokens", 0)), int(u.get("output_tokens", 0)), m.get("model", req.model))

    def complete_batch(self, reqs: list[LLMRequest]) -> list[LLMResponse]:
        if not reqs:
            return []
        body = {"requests": [{"custom_id": r.custom_id, "params": self._params(r)} for r in reqs]}
        b = json.loads(self._call("POST", f"{self.API}/v1/messages/batches", body).decode("utf-8"))
        batch_id = b["id"]
        deadline = time.monotonic() + self.batch_max_wait_seconds
        while True:
            st = json.loads(self._call("GET", f"{self.API}/v1/messages/batches/{batch_id}").decode("utf-8"))
            if st.get("processing_status") == "ended":
                break
            if time.monotonic() > deadline:
                raise LLMError("Batch 처리 대기 시간을 초과했습니다.", retryable=True)
            time.sleep(self.batch_poll_seconds)
        url = st.get("results_url") or f"{self.API}/v1/messages/batches/{batch_id}/results"
        out: dict[str, LLMResponse] = {}
        for line in self._call("GET", url).decode("utf-8").splitlines():
            if not line.strip():
                continue
            item = json.loads(line)
            cid, res = item["custom_id"], item.get("result", {})
            if res.get("type") == "succeeded":
                msg = res["message"]
                u = msg.get("usage", {})
                out[cid] = LLMResponse(cid, self._text(msg), int(u.get("input_tokens", 0)), int(u.get("output_tokens", 0)), msg.get("model", ""))
            else:
                out[cid] = LLMResponse(cid, "", error=str(res.get("type", "failed")))
        return [out.get(r.custom_id, LLMResponse(r.custom_id, "", error="missing")) for r in reqs]
