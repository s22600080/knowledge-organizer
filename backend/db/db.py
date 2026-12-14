from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def connect(db_path: Path) -> sqlite3.Connection:
    # isolation_level=None: 트랜잭션은 tx() 로 명시적으로 관리한다.
    conn = sqlite3.connect(str(db_path), timeout=30.0, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA journal_mode = WAL;")
    conn.execute("PRAGMA busy_timeout = 30000;")
    return conn


@contextmanager
def tx(conn: sqlite3.Connection):
    """BEGIN IMMEDIATE ... COMMIT/ROLLBACK. 쓰기 경합을 시작 시점에 직렬화한다."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    else:
        conn.execute("COMMIT")


def _migration_files(migration_path: Path) -> list[tuple[int, Path]]:
    """migration_path 가 파일이면 그 폴더, 폴더면 그대로 사용. NNN_이름.sql 을 번호순으로."""
    folder = migration_path if migration_path.is_dir() else migration_path.parent
    found = []
    for f in folder.glob("[0-9][0-9][0-9]_*.sql"):
        found.append((int(f.name[:3]), f))
    return sorted(found)


def init_db(db_path: Path, migration_path: Path) -> None:
    """순번 마이그레이션 적용. 이미 적용된 번호는 건너뛰고, DB 가 프로그램보다 새 버전이면 거부한다.
    schema_version 표가 없던 기존 DB 는 001 이 이미 적용된 것으로 보고 이어간다."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    files = _migration_files(migration_path)
    conn = connect(db_path)
    try:
        conn.execute("CREATE TABLE IF NOT EXISTS schema_version("
                     "version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)")
        done = {r[0] for r in conn.execute("SELECT version FROM schema_version")}
        if done and files and max(done) > files[-1][0]:
            raise RuntimeError(f"DB 스키마 v{max(done)} 가 이 프로그램(v{files[-1][0]})보다 새 버전입니다. 프로그램을 업데이트하세요.")
        legacy = not done and conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='vaults'").fetchone()
        for ver, f in files:
            if ver in done:
                continue
            if legacy and ver == 1:
                conn.execute("INSERT INTO schema_version VALUES(1, ?)", (utc_now(),))
                continue
            conn.executescript(f.read_text(encoding="utf-8"))
            conn.execute("INSERT INTO schema_version VALUES(?, ?)", (ver, utc_now()))
    finally:
        conn.close()
