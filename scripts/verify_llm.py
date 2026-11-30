"""Anthropic API 연결 확인(사용자 PC, 키 필요). 키는 출력하지 않는다.

  set ANTHROPIC_API_KEY=...            (Windows)   /   export ANTHROPIC_API_KEY=...
  python scripts/verify_llm.py [--batch]

확인 내용: 소형/상위 모델이 요청에 응답하는가, 토큰 사용량이 오는가, JSON 형식 지시를 따르는가, (--batch) Message Batches 가 동작하는가.
※ 모델 이름은 KO_MODEL_SMALL / KO_MODEL_STRONG 로 바꿀 수 있다. 계정에서 쓸 수 있는 이름인지 먼저 확인하세요.
"""
import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from backend.ai.client import AnthropicClient, LLMError, LLMRequest, parse_json_output  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--batch", action="store_true")
args = ap.parse_args()
small = os.getenv("KO_MODEL_SMALL", "claude-haiku-5-5")
strong = os.getenv("KO_MODEL_STRONG", "claude-sonnet-5-5")
try:
    cl = AnthropicClient()
except LLMError as exc:
    sys.exit(str(exc))
SYS = "반드시 JSON 객체 하나만 출력하세요."
USER = '다음 형식으로만 답하세요: {"ok": true, "word": "<아무 한글 단어>"}'
bad = 0
for label, model in (("소형", small), ("상위", strong)):
    try:
        r = cl.complete(LLMRequest("t1", "understanding", model, SYS, USER, 100))
        d = parse_json_output(r.text)
        print(f"PASS {label} 모델 {model}: JSON 응답, 토큰 in={r.input_tokens} out={r.output_tokens}, 응답 {d}")
    except Exception as exc:  # noqa: BLE001
        bad += 1
        print(f"FAIL {label} 모델 {model}: {type(exc).__name__}: {exc}")
if args.batch:
    try:
        rs = cl.complete_batch([LLMRequest(f"b{i}", "understanding", small, SYS, USER, 100) for i in range(2)])
        ok = all(not x.error and x.text for x in rs)
        print(("PASS" if ok else "FAIL") + f" Batch 2건: {[ (x.custom_id, x.error, x.input_tokens) for x in rs]}")
        bad += 0 if ok else 1
    except Exception as exc:  # noqa: BLE001
        bad += 1
        print(f"FAIL Batch: {type(exc).__name__}: {exc}")
sys.exit(1 if bad else 0)
