"""옵시디언이 기억하는 보관함 목록을 읽는다(읽기 전용). 경로를 직접 입력하지 않아도 되게 한다."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path


def obsidian_config_path() -> Path:
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / "obsidian" / "obsidian.json"


def find_vaults(config: Path | None = None) -> list[dict]:
    """최근에 연 순서. 없거나 읽을 수 없으면 빈 목록(직접 입력하면 된다)."""
    try:
        data = json.loads((config or obsidian_config_path()).read_text(encoding="utf-8"))
        items = [v for v in data["vaults"].values() if isinstance(v, dict) and isinstance(v.get("path"), str)]
    except (OSError, ValueError, KeyError, AttributeError, TypeError):
        return []
    items.sort(key=lambda v: v["ts"] if isinstance(v.get("ts"), (int, float)) else 0, reverse=True)
    out = []
    for v in items:
        path = Path(v["path"])
        try:
            if path.is_dir():
                out.append({"name": path.name or str(path), "path": str(path)})
        except OSError:
            continue
    return out[:20]
