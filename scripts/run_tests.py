"""전체 자동 테스트 실행 + 로그 저장.  python scripts/run_tests.py"""
import io
import platform
import subprocess
import sys
import unittest
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
buf = io.StringIO()
suite = unittest.defaultTestLoader.discover(str(ROOT / "tests"), top_level_dir=str(ROOT))
res = unittest.TextTestRunner(stream=buf, verbosity=2).run(suite)
out = [f"실행 시각: {datetime.now().isoformat(timespec='seconds')}", f"Python {platform.python_version()} / {platform.platform()}", "",
       buf.getvalue(), ""]
def _has_node() -> bool:
    try:
        return subprocess.run(["node", "-v"], capture_output=True).returncode == 0
    except (FileNotFoundError, OSError):
        return False

node = None
if _has_node():
    try:
        node = subprocess.run(["node", str(ROOT / "tests" / "frontend_smoke.js")],
                              capture_output=True, text=True, encoding="utf-8", errors="replace")
    except (FileNotFoundError, OSError) as exc:
        out.append(f"프론트엔드 스모크(node): 실행 실패 — {exc}")
else:
    out.append("프론트엔드 스모크(node): node 없음 — 건너뜀")
if node is not None and not out[-1].startswith("프론트"):
    out.append("프론트엔드 스모크(node): " + (node.stdout.strip() + node.stderr.strip() or f"returncode={node.returncode}"))
out.append("")
out.append(f"결과: {res.testsRun}건 실행, 실패 {len(res.failures)}, 오류 {len(res.errors)}, 건너뜀 {len(res.skipped)}")
text = "\n".join(out)
(ROOT / "docs").mkdir(exist_ok=True)
(ROOT / "docs" / "TEST_LOG.txt").write_text(text, encoding="utf-8")
print(text[-1500:])
sys.exit(0 if res.wasSuccessful() and (node is None or node.returncode == 0) else 1)
