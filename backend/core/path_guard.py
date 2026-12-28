"""경로 검증. 사용자/AI가 준 경로 문자열은 항상 이 모듈을 거친다.

Windows 규칙(금지 문자·예약 장치명·끝의 점/공백·길이)은 실행 OS와 무관하게 적용한다.
Vault가 Windows 에서 열릴 수 있기 때문이다.
"""
from __future__ import annotations

import os
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

FORBIDDEN_CHARS = set('<>:"|?*\\') | {chr(i) for i in range(32)}
RESERVED_NAMES = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}
MAX_REL_PATH = 200       # Vault 루트 경로 길이 여유를 두고 상대경로만 제한
MAX_SEGMENT = 120
TEMP_PREFIX = ".tmp_ko_"


@dataclass
class PathValidationError(Exception):
    code: str
    message: str

    def __str__(self) -> str:  # pragma: no cover
        return f"{self.code}: {self.message}"


def normalize_relative_path(raw: str) -> str:
    """NFC 정규화 + '/' 통일 후 검증된 상대 경로를 돌려준다."""
    if raw is None or not str(raw).strip():
        raise PathValidationError("PATH_EMPTY", "경로가 비어 있습니다.")
    # Do not silently trim a path component: Windows ignores trailing dots/spaces,
    # which could make the saved file name differ from the one the user reviewed.
    s = unicodedata.normalize("NFC", str(raw))
    if "\\" in s:
        # 백슬래시는 구분자로 받아주지 않는다(Windows 입력 혼동 방지: 명시적으로 '/'만 허용)
        raise PathValidationError("PATH_BACKSLASH", "경로 구분자는 '/'만 사용할 수 있습니다.")
    if s.startswith("/") or re.match(r"^[A-Za-z]:", s):
        raise PathValidationError("PATH_ABSOLUTE", "절대 경로는 허용되지 않습니다.")
    if len(s) > MAX_REL_PATH:
        raise PathValidationError("PATH_TOO_LONG", f"경로가 {MAX_REL_PATH}자를 넘습니다.")
    parts = s.split("/")
    out: list[str] = []
    for seg in parts:
        if seg == "" :
            raise PathValidationError("PATH_EMPTY_SEGMENT", "빈 경로 구성 요소가 있습니다.")
        if seg in (".", ".."):
            raise PathValidationError("PATH_TRAVERSAL", "'.' 또는 '..' 구성 요소는 허용되지 않습니다.")
        bad = [c for c in seg if c in FORBIDDEN_CHARS]
        if bad:
            raise PathValidationError("PATH_FORBIDDEN_CHAR", f"금지 문자가 포함되어 있습니다: {''.join(sorted(set(bad)))!r}")
        if seg.endswith(".") or seg.endswith(" "):
            raise PathValidationError("PATH_TRAILING_DOT_SPACE", "구성 요소가 점이나 공백으로 끝날 수 없습니다.")
        if len(seg) > MAX_SEGMENT:
            raise PathValidationError("PATH_SEGMENT_TOO_LONG", f"구성 요소가 {MAX_SEGMENT}자를 넘습니다.")
        stem = seg.split(".", 1)[0].upper()
        if stem in RESERVED_NAMES:
            raise PathValidationError("PATH_RESERVED_NAME", f"예약된 이름입니다: {seg}")
        if seg.startswith(TEMP_PREFIX):
            raise PathValidationError("PATH_RESERVED_PREFIX", "내부 임시 파일 접두어는 사용할 수 없습니다.")
        out.append(seg)
    return "/".join(out)


def make_path_key(rel_path: str) -> str:
    """대소문자·유니코드 정규화 비교용 키."""
    s = unicodedata.normalize("NFC", rel_path.replace("\\", "/")).strip("/")
    return s.casefold()


def top_segment(rel_path: str) -> str:
    return unicodedata.normalize("NFC", rel_path.replace("\\", "/")).strip("/").split("/", 1)[0]


def is_blocked_path(rel_path: str, blocked_top_dirs) -> bool:
    top = top_segment(rel_path).casefold()
    return any(top == unicodedata.normalize("NFC", b).casefold() for b in blocked_top_dirs)


def _has_symlink_component(root: Path, rel: str) -> bool:
    cur = root
    for seg in rel.split("/"):
        cur = cur / seg
        if os.path.lexists(cur) and cur.is_symlink():
            return True
    return False


def resolve_inside_vault(root: Path, rel_path: str) -> Path:
    """검증된 상대경로를 절대 경로로. Vault 루트 이탈·심볼릭 링크 구성 요소를 거부한다."""
    rel = normalize_relative_path(rel_path)
    root_real = Path(os.path.realpath(root))
    if _has_symlink_component(root_real, rel):
        raise PathValidationError("PATH_SYMLINK", "심볼릭 링크를 통과하는 경로는 허용되지 않습니다.")
    target = root_real.joinpath(*rel.split("/"))
    real_parent = Path(os.path.realpath(target.parent))
    try:
        real_parent.relative_to(root_real)
    except ValueError as exc:
        raise PathValidationError("PATH_OUTSIDE_VAULT", "Vault 루트 밖의 경로입니다.") from exc
    return target


def resolve_temp_inside_vault(root: Path, temp_path_str: str) -> Path | None:
    """저널에 기록된 임시 파일 경로가 Vault 내부이고 임시 접두어를 가질 때만 돌려준다."""
    if not temp_path_str:
        return None
    p = Path(temp_path_str)
    if not p.name.startswith(TEMP_PREFIX):
        return None
    root_real = Path(os.path.realpath(root))
    try:
        Path(os.path.realpath(p.parent)).relative_to(root_real)
    except ValueError:
        return None
    return p
