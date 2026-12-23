"""묶음용 실행기: 빈 포트를 찾아 서버를 켜고 브라우저를 연다. 이미 켜져 있으면 그 화면만 연다.

데이터는 앱 폴더 밖(KO_HOME)에 둔다. 새 버전 폴더로 바꿔도 기록이 남는다.
"""
from __future__ import annotations

import json
import os
import socket
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
_open = urllib.request.build_opener(urllib.request.ProxyHandler({})).open


def default_home() -> Path:
    if os.name == "nt":
        return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "KnowledgeOrganizer"
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "knowledge-organizer"


def running(port: int) -> bool:
    """우리 앱이 그 포트에서 답하는지 본다."""
    try:
        with _open(f"http://127.0.0.1:{port}/api/system/health", timeout=2) as r:
            return isinstance(json.load(r), dict) and r.status == 200
    except (OSError, ValueError):
        return False


def is_free(port: int) -> bool:
    with socket.socket() as s:
        try:
            s.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


def pick_port(first: int = 8765, tries: int = 20) -> int | None:
    return next((p for p in range(first, first + tries) if is_free(p)), None)


def show(url: str) -> None:
    if os.environ.get("KO_NO_BROWSER") != "1":
        webbrowser.open(url)


def main() -> int:
    home = Path(os.environ.get("KO_HOME") or default_home())
    home.mkdir(parents=True, exist_ok=True)
    os.environ["KO_HOME"] = str(home)
    mark = home / "running-port.txt"
    try:
        last = int(mark.read_text(encoding="ascii"))
    except (OSError, ValueError):
        last = 0
    if last and running(last):
        print("이미 켜져 있어요. 화면을 다시 열게요.")
        show(f"http://127.0.0.1:{last}")
        return 0
    port = int(os.environ["KO_PORT"]) if os.environ.get("KO_PORT", "").isdigit() else pick_port()
    if not port:
        print("쓸 수 있는 포트를 찾지 못했어요. 컴퓨터를 다시 켠 뒤 실행해 주세요.")
        return 1
    os.environ["KO_PORT"] = str(port)

    import uvicorn
    from backend.main import app

    url = f"http://127.0.0.1:{port}"

    def when_ready() -> None:
        for _ in range(120):
            if running(port):
                mark.write_text(str(port), encoding="ascii")
                print(f"\n켜졌어요: {url}\n이 창을 닫으면 꺼져요. 기록은 {home} 에 남아요.\n")
                show(url)
                return
            time.sleep(0.25)
        print("켜지는 데 오래 걸려요. 위에 나온 메시지를 확인해 주세요.")

    threading.Thread(target=when_ready, daemon=True).start()
    try:
        uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
    finally:
        mark.unlink(missing_ok=True)
    return 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
