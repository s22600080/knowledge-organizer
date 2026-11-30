"""AI 가 준 '구조 데이터'를 Markdown 노트로 렌더링한다.

Frontmatter 는 LLM 이 쓰지 않고 이 모듈이 결정적으로 만든다(스키마 일관성·YAML 안전).
키는 Digital Self 등 다른 시스템과 섞이지 않도록 ko_ 접두어를 쓴다.
  title, ko_id, ko_source, ko_created_at, ko_origin, tags(ko/ 계층)
"""
from __future__ import annotations

import re
from typing import Any

import yaml

from backend.core.path_guard import FORBIDDEN_CHARS, MAX_SEGMENT

INFERRED_MARK = "〔AI 추론〕"


def safe_filename_stem(title: str) -> str:
    s = "".join(" " if c in FORBIDDEN_CHARS or c == "/" else c for c in title)
    s = re.sub(r"\s+", " ", s).strip().rstrip(". ")
    s = s[: MAX_SEGMENT - 10].rstrip(". ")
    return s or "새 노트"


def _clean(s: Any) -> str:
    return re.sub(r"\s+", " ", str(s or "")).strip()


def build_note(*, title: str, ko_id: str, source_id: str, created_at: str,
               sections: list[dict], summary: str = "") -> str:
    """sections: [{heading, bullets:[{text, origin: SOURCE|INFERRED}]}]"""
    title = _clean(title) or "제목 없음"
    fm = {
        "title": title,
        "ko_id": ko_id,
        "ko_source": source_id,
        "ko_created_at": created_at,
        "ko_origin": "ai-draft",
        "tags": ["ko/ai-draft"],
    }
    fm_text = yaml.safe_dump(fm, allow_unicode=True, sort_keys=False, default_flow_style=False).strip()

    out: list[str] = ["---", fm_text, "---", "", f"# {title}", ""]
    clean_sections = []
    for sec in sections or []:
        heading = _clean(sec.get("heading"))
        bullets = []
        for b in sec.get("bullets") or []:
            text = _clean(b.get("text") if isinstance(b, dict) else b)
            if not text:
                continue
            origin = (b.get("origin") if isinstance(b, dict) else "SOURCE") or "SOURCE"
            bullets.append((text, str(origin).upper()))
        if heading and bullets:
            clean_sections.append((heading, bullets))

    if summary.strip():
        out += ["> " + _clean(summary), ""]
    if len(clean_sections) >= 2:
        out += ["## 목차", ""]
        out += [f"- [[#{h}]]" for h, _ in clean_sections]
        out.append("")
    for heading, bullets in clean_sections:
        out += [f"## {heading}", ""]
        for text, origin in bullets:
            out.append(f"- {text}" + (f" {INFERRED_MARK}" if origin == "INFERRED" else ""))
        out.append("")
    if not clean_sections:
        out += ["(본문 구조를 만들지 못했습니다. 직접 작성해 주세요.)", ""]
    return "\n".join(out).rstrip("\n") + "\n"
