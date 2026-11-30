"""서버 실행 도우미: 의존성 확인 후 127.0.0.1 에서만 실행한다.

  python scripts/run.py

환경변수(선택)
  KO_HOME                데이터(DB·로그·백업) 위치. 기본: 이 프로젝트 폴더. Vault 밖의 경로를 권장.
  KO_PORT                기본 8000
  KO_LLM_PROVIDER        heuristic(기본, LLM 없음) | anthropic
  ANTHROPIC_API_KEY      anthropic 사용 시 (또는 KO_ANTHROPIC_API_KEY)
  KO_MODEL_SMALL/STRONG  이해·분류용 소형 모델 / 구조화용 상위 모델 (기본 claude-haiku-5-5 / claude-sonnet-5-5)
  KO_BATCH_MODE=1        (실험적) Batch 처리 — 현재 UI 는 단건 분석만 연결되어 있음
  KO_MONTHLY_TOKEN_LIMIT 월 토큰 한도(0=무제한)
  KO_BLOCKED_TOP_DIRS    쉼표 구분. 기본 'Digital Self' (스캔·생성·AI 입력에서 하드 차단)
  KO_AI_EXCLUDED_TOP_DIRS 쉼표 구분. 최초 스캔 시 AI 제외로 표시할 최상위 폴더
"""
import importlib
import importlib.util  # noqa: F401  — importlib.util 은 별도 서브모듈 (직접 import 해야 attribute 접근 가능)
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

if sys.version_info < (3, 10):
    sys.exit("Python 3.10 이상이 필요합니다.")
missing = [m for m in ("fastapi", "uvicorn", "pydantic", "yaml", "multipart") if importlib.util.find_spec(m) is None]
if missing:
    sys.exit(f"설치되지 않은 패키지: {', '.join(missing)}\n  pip install -r requirements.txt")

if os.getenv("KO_LLM_PROVIDER", "heuristic").lower() == "anthropic" and not (os.getenv("ANTHROPIC_API_KEY") or os.getenv("KO_ANTHROPIC_API_KEY")):
    sys.exit("KO_LLM_PROVIDER=anthropic 인데 ANTHROPIC_API_KEY 가 없습니다.")

import uvicorn  # noqa: E402
from backend.main import config  # noqa: E402

print(f"http://127.0.0.1:{config.port}  (데이터: {config.project_root})")
uvicorn.run("backend.main:app", host="127.0.0.1", port=config.port, log_level="info")
