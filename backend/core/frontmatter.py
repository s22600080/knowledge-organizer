"""Frontmatter 분리/파싱. 스캐너·검증기·복구가 같은 규칙을 쓴다."""
from __future__ import annotations

import re
from typing import Any

import yaml

_FENCE = re.compile(r"^---[ \t]*$")


def split_frontmatter(text: str) -> tuple[str | None, str, str | None]:
    """(frontmatter_text | None, body, error | None).

    Frontmatter 가 없으면 (None, text, None). 시작은 있는데 닫히지 않으면 error 반환.
    """
    if text.startswith("\ufeff"):
        text = text[1:]
    lines = text.splitlines(keepends=True)
    if not lines or not _FENCE.match(lines[0].rstrip("\r\n")):
        return None, text, None
    for i in range(1, len(lines)):
        if _FENCE.match(lines[i].rstrip("\r\n")):
            fm = "".join(lines[1:i])
            body = "".join(lines[i + 1:])
            return fm, body, None
    return None, text, "YAML_UNCLOSED"


def parse_frontmatter(text: str) -> tuple[dict[str, Any] | None, str, str | None]:
    """(dict | None, body, error_code | None)."""
    fm, body, err = split_frontmatter(text)
    if err:
        return None, body, err
    if fm is None:
        return None, body, None
    try:
        data = yaml.safe_load(fm)
    except yaml.YAMLError:
        return None, body, "YAML_SYNTAX_ERROR"
    if data is None:
        data = {}
    if not isinstance(data, dict):
        return None, body, "YAML_NOT_MAPPING"
    return data, body, None
