"""AI 초안·사용자 리비전 공통 검증기 (v1.4 4.1: YAML 구문, 제목, 경로, 금지 문자, 빈 본문)."""
from __future__ import annotations

from dataclasses import dataclass, field

from backend.core.frontmatter import parse_frontmatter
from backend.core.path_guard import PathValidationError, is_blocked_path, normalize_relative_path

MAX_CONTENT_BYTES = 2 * 1024 * 1024


@dataclass(frozen=True)
class ValidationOutcome:
    status: str  # PASSED | PASSED_WITH_WARNINGS | FAILED
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    normalized_path: str = ""


def validate_markdown_draft(proposed_path: str, markdown_content: str, *,
                            blocked_top_dirs=(), warnings: list[str] | None = None) -> ValidationOutcome:
    errors: list[str] = []
    warns: list[str] = list(warnings or [])

    try:
        norm = normalize_relative_path(proposed_path)
        if not norm.lower().endswith(".md"):
            errors.append("PATH_NOT_MARKDOWN: 대상 경로는 .md 로 끝나야 합니다.")
        if "/" not in norm:
            warns.append("PATH_AT_VAULT_ROOT: Vault 루트에 생성됩니다. 폴더를 선택했는지 확인하세요.")
        if is_blocked_path(norm, blocked_top_dirs):
            errors.append("PATH_BLOCKED: 보호된 폴더에는 생성할 수 없습니다.")
    except PathValidationError as exc:
        norm = str(proposed_path or "")
        errors.append(f"{exc.code}: {exc.message}")

    content = markdown_content or ""
    if len(content.encode("utf-8")) > MAX_CONTENT_BYTES:
        errors.append("CONTENT_TOO_LARGE: 본문이 2MB 를 넘습니다.")

    fm, body, ferr = parse_frontmatter(content)
    if ferr:
        errors.append(f"{ferr}: Frontmatter 를 해석할 수 없습니다.")
    elif fm is None:
        errors.append("YAML_MISSING: YAML Frontmatter 가 없습니다.")
    else:
        if not str(fm.get("title") or "").strip():
            errors.append("YAML_MISSING_TITLE: Frontmatter 에 title 이 필요합니다.")
        if not str(fm.get("ko_id") or "").strip():
            errors.append("YAML_MISSING_KO_ID: Frontmatter 에 ko_id 가 필요합니다.")
        if "id" in fm:
            warns.append("YAML_PLAIN_ID: 'id' 키는 Digital Self 등 다른 시스템과 충돌할 수 있습니다. ko_id 를 사용하세요.")

    if not body.strip():
        errors.append("EMPTY_CONTENT: Markdown 본문이 비어 있습니다.")

    if errors:
        return ValidationOutcome("FAILED", errors, warns, norm)
    if warns:
        return ValidationOutcome("PASSED_WITH_WARNINGS", [], warns, norm)
    return ValidationOutcome("PASSED", [], [], norm)
