"""Windows 묶음 만들기: python packaging/build_windows.py  →  release/KnowledgeOrganizer-Windows.zip

어느 운영체제에서나 만들 수 있다. 파이썬은 묶음에 없고, 처음 켤 때 uv가 준비한다.
"""
from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HERE = ROOT / "packaging"
OUT = ROOT / "release" / "KnowledgeOrganizer-Windows.zip"
UV = "uv==0.14.0"
TEXT = {".bat", ".txt"}


def download(dest: Path, *what: str) -> None:
    subprocess.run([sys.executable, "-m", "pip", "download", "-q", "--disable-pip-version-check", "--only-binary=:all:", "--platform", "win_amd64",
                    "--python-version", "3.12", "-d", str(dest), *what], check=True)


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        app = Path(tmp) / "KnowledgeOrganizer"
        pack = app / "packaging"
        shutil.copytree(ROOT / "backend", app / "backend", ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        shutil.copytree(ROOT / "frontend", app / "frontend")
        pack.mkdir()
        for name in ("launch.py", "requirements.lock", "first-run.txt", "failed.txt"):
            shutil.copy(HERE / name, pack / name)
        shutil.copy(HERE / "start.bat", app / "start.bat")
        shutil.copy(HERE / "README.txt", app / "먼저 읽어주세요.txt")
        download(pack / "wheels", "--no-deps", "-r", str(HERE / "requirements.lock"))
        download(Path(tmp) / "uv", "--no-deps", UV)
        with zipfile.ZipFile(next((Path(tmp) / "uv").glob("*.whl"))) as whl:
            name = next(n for n in whl.namelist() if n.endswith("/scripts/uv.exe"))
            (pack / "uv.exe").write_bytes(whl.read(name))
            for n in whl.namelist():
                if "license" in n.lower() and not n.endswith("/"):
                    (pack / ("uv-" + Path(n).name + ".txt")).write_bytes(whl.read(n))
        OUT.parent.mkdir(exist_ok=True)
        OUT.unlink(missing_ok=True)
        with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED) as z:
            for f in sorted(app.rglob("*")):
                if not f.is_file():
                    continue
                data = f.read_bytes()
                if f.suffix in TEXT:  # cmd와 메모장이 바르게 읽도록 줄 끝을 맞춘다
                    data = data.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
                z.writestr(f.relative_to(tmp).as_posix(), data)
    print(f"{OUT} ({OUT.stat().st_size / 1e6:.1f}MB)")


if __name__ == "__main__":
    main()
