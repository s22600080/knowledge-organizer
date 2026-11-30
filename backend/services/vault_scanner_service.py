"""읽기 전용 Vault 스캐너. Vault 파일을 쓰거나 바꾸지 않는다.

v1 zip 대비 수정
- ko_id 중복(노트 복제)을 ID_CONFLICT 경고로 기록하고 스캔을 계속한다(UNIQUE 제약으로 죽지 않음).
- 대소문자만 다른 두 파일(path_key 충돌)은 하나만 인덱싱하고 PATH_KEY_COLLISION 경고.
- BLOCKED 폴더('Digital Self')와 앱 자신의 폴더는 이름이 아니라 정확한 규칙으로 제외.
  'Obsidian' 같은 일반 이름은 제외하지 않는다.
- 자식 폴더는 부모의 ai_excluded 를 상속한다.
- 읽는 도중 파일이 사라지거나 읽기 실패해도 건너뛰고 READ_ERROR 로 기록.
"""
from __future__ import annotations

import os
import re
import unicodedata
import uuid
from datetime import datetime, timezone
from pathlib import Path

from backend.core.frontmatter import parse_frontmatter
from backend.core.hashing import sha256_file
from backend.core.path_guard import TEMP_PREFIX, make_path_key, top_segment
from backend.db.db import connect, tx, utc_now

_H1 = re.compile(r"^#\s+(.+?)\s*#*\s*$")


def extract_title_and_ko_id(md_path: Path) -> tuple[str, str | None]:
    text = md_path.read_text(encoding="utf-8", errors="replace")
    fm, body, _err = parse_frontmatter(text)
    ko_id = None
    title = None
    if fm:
        v = fm.get("ko_id")
        if v is not None and str(v).strip():
            ko_id = str(v).strip()
        t = fm.get("title")
        if t is not None and str(t).strip():
            title = str(t).strip()
    if title is None:
        in_fence = False
        for line in body.splitlines():
            s = line.strip()
            if s.startswith("```") or s.startswith("~~~"):
                in_fence = not in_fence
                continue
            if not in_fence:
                m = _H1.match(s)
                if m:
                    title = m.group(1).strip()
                    break
    if title is None:
        title = md_path.stem
    return unicodedata.normalize("NFC", title), ko_id


class VaultScannerService:
    def __init__(self, db_path: Path, *, system_excluded_dirs=(), blocked_top_dirs=(),
                 ai_excluded_top_dirs=(), extra_excluded_abs: tuple[Path, ...] = ()):
        self.db_path = db_path
        self.system_excluded = {d.casefold() for d in system_excluded_dirs}
        self.blocked_top = {unicodedata.normalize("NFC", d).casefold() for d in blocked_top_dirs}
        self.ai_excluded_top = {unicodedata.normalize("NFC", d).casefold() for d in ai_excluded_top_dirs}
        self.extra_excluded_abs = tuple(Path(os.path.realpath(p)) for p in extra_excluded_abs)

    # -- 상태 갱신 헬퍼
    def _set_status(self, vault_id: str, status: str) -> None:
        conn = connect(self.db_path)
        try:
            conn.execute("UPDATE vaults SET status=?, updated_at=? WHERE vault_id=?", (status, utc_now(), vault_id))
        finally:
            conn.close()

    def _is_excluded_dir(self, name: str, abs_path: Path, rel_parts: tuple[str, ...]) -> bool:
        nf = unicodedata.normalize("NFC", name).casefold()
        if name.startswith("."):
            return True
        if nf in self.system_excluded:
            return True
        if not rel_parts and nf in self.blocked_top:      # 최상위 BLOCKED
            return True
        real = Path(os.path.realpath(abs_path))
        return any(real == e or e in real.parents for e in self.extra_excluded_abs)

    def connect_and_scan(self, vault_id: str, name: str, root_path_str: str) -> dict:
        now = utc_now()
        root = Path(os.path.realpath(root_path_str))
        conn = connect(self.db_path)
        try:
            with tx(conn):
                conn.execute(
                    """INSERT INTO vaults (vault_id,name,root_path,status,created_at,updated_at)
                       VALUES (?,?,?,'SCANNING',?,?)
                       ON CONFLICT(vault_id) DO UPDATE SET name=excluded.name, root_path=excluded.root_path,
                         status='SCANNING', updated_at=excluded.updated_at""",
                    (vault_id, name, str(root), now, now))
        finally:
            conn.close()

        def result(status, f=0, d=0, m=0, w=0):
            return {"vault_id": vault_id, "status": status, "folder_count": f, "document_count": d,
                    "missing_count": m, "warning_count": w}

        if not root.exists() or not root.is_dir():
            self._set_status(vault_id, "PATH_NOT_FOUND")
            return result("PATH_NOT_FOUND")
        if not os.access(root, os.R_OK | os.X_OK):
            self._set_status(vault_id, "ACCESS_DENIED")
            return result("ACCESS_DENIED")

        warnings: list[tuple[str, str | None, str]] = []
        folders: list[dict] = []          # 발견 순서(부모 먼저)
        docs: list[dict] = []
        seen_doc_keys: dict[str, str] = {}
        seen_folder_keys: set[str] = set()

        for cur_root, dirnames, filenames in os.walk(root, topdown=True):
            cur = Path(cur_root)
            rel_dir = cur.relative_to(root)
            rel_parts = rel_dir.parts
            keep = []
            for d in sorted(dirnames):
                p = cur / d
                if p.is_symlink() or self._is_excluded_dir(d, p, rel_parts):
                    continue
                keep.append(d)
            dirnames[:] = keep

            if rel_parts:
                rel_str = unicodedata.normalize("NFC", rel_dir.as_posix())
                key = make_path_key(rel_str)
                if key in seen_folder_keys:
                    warnings.append(("PATH_KEY_COLLISION", rel_str, "대소문자만 다른 폴더가 있어 하나만 인덱싱했습니다."))
                    dirnames[:] = []
                    continue
                seen_folder_keys.add(key)
                folders.append({"rel": rel_str, "key": key, "name": cur.name,
                                "parent_key": make_path_key(rel_dir.parent.as_posix()) if len(rel_parts) > 1 else None,
                                "top": rel_parts[0]})

            for fname in sorted(filenames):
                if not fname.lower().endswith(".md") or fname.startswith(".") or fname.startswith(TEMP_PREFIX):
                    continue
                fpath = cur / fname
                try:
                    if fpath.is_symlink() or not fpath.is_file():
                        continue
                    st = fpath.stat()
                    rel_file = unicodedata.normalize("NFC", fpath.relative_to(root).as_posix())
                    dkey = make_path_key(rel_file)
                    if dkey in seen_doc_keys:
                        warnings.append(("PATH_KEY_COLLISION", rel_file,
                                         f"{seen_doc_keys[dkey]} 와 대소문자만 달라 인덱싱하지 않았습니다."))
                        continue
                    title, ko_id = extract_title_and_ko_id(fpath)
                    seen_doc_keys[dkey] = rel_file
                    docs.append({
                        "rel": rel_file, "key": dkey, "title": title, "ko_id": ko_id, "path": fpath,
                        "size": st.st_size,
                        "modified": datetime.fromtimestamp(st.st_mtime, tz=timezone.utc).isoformat(),
                        "folder_key": make_path_key(rel_dir.as_posix()) if rel_parts else None,
                    })
                except OSError as exc:
                    warnings.append(("READ_ERROR", str(fpath.relative_to(root)), f"{type(exc).__name__}"))

        # ko_id 중복 표시
        by_id: dict[str, list[dict]] = {}
        for d in docs:
            if d["ko_id"]:
                by_id.setdefault(d["ko_id"], []).append(d)
        conflict_keys: set[str] = set()
        for kid, group in by_id.items():
            if len(group) > 1:
                for g in group:
                    conflict_keys.add(g["key"])
                warnings.append(("ID_CONFLICT", None,
                                 f"ko_id={kid} 가 {len(group)}개 문서에 있습니다: " + ", ".join(g["rel"] for g in group[:5])))

        conn = connect(self.db_path)
        try:
            with tx(conn):
                existing_f = {r["path_key"]: r for r in conn.execute(
                    "SELECT folder_id, path_key, ai_excluded FROM folders WHERE vault_id=?", (vault_id,))}
                fid_by_key: dict[str, str] = {}
                excl_by_key: dict[str, int] = {}
                for f in folders:
                    prev = existing_f.get(f["key"])
                    default_ex = 1 if unicodedata.normalize("NFC", f["top"]).casefold() in self.ai_excluded_top else 0
                    ex = prev["ai_excluded"] if prev is not None else default_ex
                    if f["parent_key"] and excl_by_key.get(f["parent_key"]):
                        ex = 1  # 부모 제외 상속
                    fid = prev["folder_id"] if prev is not None else str(uuid.uuid4())
                    parent_id = fid_by_key.get(f["parent_key"]) if f["parent_key"] else None
                    conn.execute(
                        """INSERT INTO folders (folder_id,vault_id,parent_id,name,path,path_key,ai_excluded,doc_count,is_deleted,indexed_at)
                           VALUES (?,?,?,?,?,?,?,0,0,?)
                           ON CONFLICT(vault_id,path_key) DO UPDATE SET parent_id=excluded.parent_id, name=excluded.name,
                             path=excluded.path, ai_excluded=excluded.ai_excluded, is_deleted=0, indexed_at=excluded.indexed_at""",
                        (fid, vault_id, parent_id, f["name"], f["rel"], f["key"], ex, now))
                    fid_by_key[f["key"]] = fid
                    excl_by_key[f["key"]] = ex

                prev_docs = {r["path_key"]: r for r in conn.execute(
                    "SELECT path_key, document_id, content_hash, file_size, modified_at FROM documents WHERE vault_id=?", (vault_id,))}
                doc_count = 0
                for d in docs:
                    prev = prev_docs.get(d["key"])
                    try:
                        if prev and prev["file_size"] == d["size"] and prev["modified_at"] == d["modified"]:
                            h = prev["content_hash"]
                        else:
                            h = sha256_file(d["path"])
                    except OSError as exc:
                        warnings.append(("READ_ERROR", d["rel"], type(exc).__name__))
                        continue
                    conn.execute(
                        """INSERT INTO documents (document_id,vault_id,folder_id,ko_id,id_conflict,title,path,path_key,
                              content_hash,file_size,modified_at,indexed_at,status)
                           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,'ACTIVE')
                           ON CONFLICT(vault_id,path_key) DO UPDATE SET folder_id=excluded.folder_id, ko_id=excluded.ko_id,
                             id_conflict=excluded.id_conflict, title=excluded.title, path=excluded.path,
                             content_hash=excluded.content_hash, file_size=excluded.file_size,
                             modified_at=excluded.modified_at, indexed_at=excluded.indexed_at, status='ACTIVE'""",
                        (prev["document_id"] if prev else str(uuid.uuid4()), vault_id,
                         fid_by_key.get(d["folder_key"]) if d["folder_key"] else None, d["ko_id"],
                         1 if d["key"] in conflict_keys else 0, d["title"], d["rel"], d["key"], h,
                         d["size"], d["modified"], now))
                    doc_count += 1

                seen_d = set(seen_doc_keys.keys())
                missing = 0
                for r in conn.execute("SELECT path_key FROM documents WHERE vault_id=? AND status='ACTIVE'", (vault_id,)).fetchall():
                    if r["path_key"] not in seen_d:
                        conn.execute("UPDATE documents SET status='MISSING', indexed_at=? WHERE vault_id=? AND path_key=?",
                                     (now, vault_id, r["path_key"]))
                        missing += 1
                for r in conn.execute("SELECT path_key FROM folders WHERE vault_id=? AND is_deleted=0", (vault_id,)).fetchall():
                    if r["path_key"] not in seen_folder_keys:
                        conn.execute("UPDATE folders SET is_deleted=1, indexed_at=? WHERE vault_id=? AND path_key=?",
                                     (now, vault_id, r["path_key"]))
                conn.execute(
                    """UPDATE folders SET doc_count=(SELECT COUNT(*) FROM documents d
                         WHERE d.folder_id=folders.folder_id AND d.status='ACTIVE') WHERE vault_id=?""", (vault_id,))

                conn.execute("DELETE FROM scan_warnings WHERE vault_id=?", (vault_id,))
                for code, path, detail in warnings:
                    conn.execute("INSERT INTO scan_warnings (warning_id,vault_id,code,path,detail,created_at) VALUES (?,?,?,?,?,?)",
                                 (str(uuid.uuid4()), vault_id, code, path, detail, now))
                done = utc_now()
                conn.execute("UPDATE vaults SET status='CONNECTED', last_scanned_at=?, updated_at=? WHERE vault_id=?",
                             (done, done, vault_id))
        finally:
            conn.close()
        return result("CONNECTED", len(folders), doc_count, missing, len(warnings))
