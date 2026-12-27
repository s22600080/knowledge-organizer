"""Playwright-only server: never uses a real Vault or the default app database."""
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="ko_browser_home_") as home:
        os.environ["KO_HOME"] = home
        os.environ["KO_PORT"] = "18765"
        os.environ["KO_LLM_PROVIDER"] = "heuristic"
        import uvicorn
        uvicorn.run("backend.main:app", host="127.0.0.1", port=18765, log_level="warning")
