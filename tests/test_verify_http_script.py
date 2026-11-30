"""scripts/verify_http.py 가 올바르게 동작하는지(그리고 main.py 라우팅이 기대대로인지) shim 서버로 시험."""
import socket
import subprocess
import sys
import unittest
from pathlib import Path

from tests.helpers import EnvTestCase
import tests.http_shim as shim

ROOT = Path(__file__).resolve().parent.parent


def free_port():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p


class VerifyHttp(EnvTestCase):
    def test_script_passes_against_shim(self):
        port = free_port()
        srv, main = shim.start(str(self.env.proj), port)
        try:
            r = subprocess.run([sys.executable, str(ROOT / "scripts" / "verify_http.py"), "--base", f"http://127.0.0.1:{port}"],
                               capture_output=True, text=True, encoding="utf-8", errors="replace",
                               timeout=120, cwd=str(ROOT))
            print(r.stdout[-3000:])
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertNotIn("FAIL", r.stdout)
        finally:
            srv.shutdown()
            main._executor.shutdown(wait=True)


if __name__ == "__main__":
    unittest.main()
