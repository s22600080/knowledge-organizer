"""SQLite 백업 (WAL 안전: sqlite3 Backup API) + 무결성 확인 + 일 단위 보존."""
from __future__ import annotations

import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from backend.services.errors import ServiceError

_PAT = re.compile(r"^organizer-(\d{8})-(\d{6})(?:-\d+)?\.db$")


def backup_database(db_path: Path, backup_dir: Path, keep_days: int = 7) -> dict:
    backup_dir.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc)
    name = f"organizer-{now.strftime('%Y%m%d-%H%M%S')}.db"
    dest = backup_dir / name
    n = 0
    while dest.exists():
        n += 1
        dest = backup_dir / f"organizer-{now.strftime('%Y%m%d-%H%M%S')}-{n}.db"
    src = sqlite3.connect(str(db_path), timeout=30.0)
    dst = sqlite3.connect(str(dest))
    try:
        src.backup(dst)
        dst.commit()
        ok = dst.execute("PRAGMA integrity_check").fetchone()[0]
    finally:
        dst.close()
        src.close()
    if ok != "ok":
        dest.unlink(missing_ok=True)
        raise ServiceError("BACKUP_INTEGRITY_FAILED", f"백업 무결성 검사 실패: {ok}", 500)
    removed = _prune(backup_dir, keep_days)
    return {"backup_file": dest.name, "integrity": ok, "size": dest.stat().st_size, "pruned": removed}


def _prune(backup_dir: Path, keep_days: int) -> list[str]:
    by_day: dict[str, list[Path]] = {}
    for p in backup_dir.iterdir():
        m = _PAT.match(p.name)
        if m and p.is_file():
            by_day.setdefault(m.group(1), []).append(p)
    keep_dates = set(sorted(by_day, reverse=True)[:keep_days])
    removed = []
    for day, files in by_day.items():
        files.sort(key=lambda x: x.name)
        survivors = [files[-1]] if day in keep_dates else []
        for f in files:
            if f not in survivors:
                f.unlink(missing_ok=True)
                removed.append(f.name)
    return removed
