"""설정 중앙화.

원칙
- Organizer 코드/DB는 Vault 밖에 둔다. 안에 있어도 절대경로로 스캔에서 제외한다.
- 'Digital Self' 등 BLOCKED 폴더는 스캔·CREATE 대상·LLM 입력에서 서버 코드가 하드 차단한다.
  (ai_excluded 플래그는 사용자가 바꿀 수 있는 UI 설정이라 보안 경계로 쓰지 않는다.)
- 시스템 제외 폴더는 '정확한 이름' 일치만 사용한다. 'Obsidian' 같은 일반 이름은 넣지 않는다.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

DEFAULT_SYSTEM_EXCLUDED = (".obsidian", ".trash", ".git", "__pycache__", "node_modules")
DEFAULT_BLOCKED_TOP = ("Digital Self",)


def _int_env(name: str, default: int, lo: int, hi: int) -> int:
    raw = os.getenv(name, "").strip()
    if raw.isdigit():
        v = int(raw)
        if lo <= v <= hi:
            return v
    return default


def _list_env(name: str, default: tuple[str, ...]) -> tuple[str, ...]:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    return tuple(x.strip() for x in raw.split(",") if x.strip())


@dataclass(frozen=True)
class AppConfig:
    project_root: Path
    host: str = "127.0.0.1"
    port: int = 8000
    session_ttl_seconds: int = 86400
    system_excluded_dirs: tuple[str, ...] = DEFAULT_SYSTEM_EXCLUDED
    blocked_top_dirs: tuple[str, ...] = DEFAULT_BLOCKED_TOP
    ai_excluded_top_dirs: tuple[str, ...] = ()
    max_source_bytes: int = 5 * 1024 * 1024
    max_source_chars: int = 200_000
    backup_keep_daily: int = 7
    monthly_token_limit: int = 0  # 0 = 무제한
    llm_provider: str = "heuristic"  # heuristic | anthropic
    model_small: str = "claude-haiku-5-5"
    model_strong: str = "claude-sonnet-5-5"
    batch_mode: bool = False

    @property
    def db_path(self) -> Path:
        return self.project_root / "db" / "organizer.db"

    @property
    def backup_dir(self) -> Path:
        return self.project_root / "db" / "backups"

    @property
    def migration_path(self) -> Path:
        return Path(__file__).resolve().parents[1] / "db" / "migrations" / "001_init.sql"

    @property
    def allowed_origins(self) -> frozenset[str]:
        return frozenset({f"http://127.0.0.1:{self.port}", f"http://localhost:{self.port}"})

    @property
    def allowed_hosts(self) -> frozenset[str]:
        return frozenset({f"127.0.0.1:{self.port}", f"localhost:{self.port}"})

    @classmethod
    def from_env(cls, project_root: Path) -> "AppConfig":
        provider = os.getenv("KO_LLM_PROVIDER", "heuristic").strip().lower()
        if provider not in ("heuristic", "anthropic"):
            provider = "heuristic"
        return cls(
            project_root=project_root,
            port=_int_env("KO_PORT", 8000, 1024, 65535),
            session_ttl_seconds=_int_env("KO_SESSION_TTL", 86400, 60, 7 * 86400),
            system_excluded_dirs=_list_env("KO_SYSTEM_EXCLUDED_DIRS", DEFAULT_SYSTEM_EXCLUDED),
            blocked_top_dirs=_list_env("KO_BLOCKED_TOP_DIRS", DEFAULT_BLOCKED_TOP),
            ai_excluded_top_dirs=_list_env("KO_AI_EXCLUDED_TOP_DIRS", ()),
            monthly_token_limit=_int_env("KO_MONTHLY_TOKEN_LIMIT", 0, 0, 10**12),
            llm_provider=provider,
            model_small=os.getenv("KO_MODEL_SMALL", "claude-haiku-5-5").strip() or "claude-haiku-5-5",
            model_strong=os.getenv("KO_MODEL_STRONG", "claude-sonnet-5-5").strip() or "claude-sonnet-5-5",
            batch_mode=os.getenv("KO_BATCH_MODE", "").strip() == "1",
        )
