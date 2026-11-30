import os
import sys
import unittest

from tests.helpers import EnvTestCase


def fm(ko_id=None, title=None, body="본문"):
    lines = ["---"]
    if title:
        lines.append(f"title: {title}")
    if ko_id:
        lines.append(f"ko_id: {ko_id}")
    lines += ["---", "", body]
    return "\n".join(lines)


class ScannerTests(EnvTestCase):
    def rows(self, sql, *a):
        c = self.env.conn()
        try:
            return [dict(r) for r in c.execute(sql, a)]
        finally:
            c.close()

    def test_basic_scan_is_read_only(self):
        self.env.write("강의/a.md", fm("k1", "A"))
        self.env.write("강의/b.md", "# 제목B\n본문")
        self.env.write("루트.md", "내용")
        before = self.env.snapshot()
        r = self.env.scan()
        self.assertEqual(r["status"], "CONNECTED")
        self.assertEqual(r["document_count"], 3)
        self.assertEqual(self.env.snapshot(), before)  # P1A-05: 파일 변경 없음
        titles = {d["path"]: d["title"] for d in self.rows("SELECT path,title FROM documents")}
        self.assertEqual(titles["강의/a.md"], "A")
        self.assertEqual(titles["강의/b.md"], "제목B")
        self.assertEqual(titles["루트.md"], "루트")

    def test_duplicate_ko_id_does_not_crash(self):
        self.env.write("a.md", fm("same", "원본"))
        self.env.write("복제/a 복사.md", fm("same", "원본"))
        r = self.env.scan()
        self.assertEqual(r["status"], "CONNECTED")
        self.assertEqual(r["document_count"], 2)
        self.assertTrue(all(d["id_conflict"] == 1 for d in self.rows("SELECT id_conflict FROM documents")))
        codes = [w["code"] for w in self.rows("SELECT code FROM scan_warnings")]
        self.assertIn("ID_CONFLICT", codes)

    def test_plain_id_key_is_not_read(self):
        self.env.write("ds.md", "---\nid: abc\ntitle: 다른시스템\n---\n본문")
        self.env.scan()
        self.assertIsNone(self.rows("SELECT ko_id FROM documents")[0]["ko_id"])

    def test_blocked_digital_self_not_indexed_anywhere(self):
        self.env.write("Digital Self/02-지식-Knowledge/a.md", "비밀 SECRET_MARK")
        self.env.write("일반/Digital Self/b.md", "이건 하위 폴더라 인덱싱")
        self.env.scan()
        paths = [d["path"] for d in self.rows("SELECT path FROM documents")]
        self.assertNotIn("Digital Self/02-지식-Knowledge/a.md", paths)
        self.assertIn("일반/Digital Self/b.md", paths)
        self.assertEqual([f["path"] for f in self.rows("SELECT path FROM folders WHERE path LIKE 'Digital Self%'")], [])

    def test_obsidian_named_folder_is_indexed(self):
        self.env.write("Obsidian/노트/a.md", "내용")
        self.env.scan()
        self.assertEqual([d["path"] for d in self.rows("SELECT path FROM documents")], ["Obsidian/노트/a.md"])

    def test_system_dirs_and_hidden_excluded(self):
        self.env.write(".obsidian/x.md", "x")
        self.env.write(".trash/y.md", "y")
        self.env.write("node_modules/z.md", "z")
        self.env.write(".tmp_ko_123.md", "t")
        self.env.write("ok.md", "ok")
        self.env.scan()
        self.assertEqual([d["path"] for d in self.rows("SELECT path FROM documents")], ["ok.md"])

    def test_app_inside_vault_is_excluded_by_absolute_path(self):
        app = self.env.vault / "knowledge_organizer"
        (app / "db").mkdir(parents=True)
        (app / "README.md").write_text("앱 문서", encoding="utf-8")
        self.env.write("노트.md", "n")
        self.env.scan(extra_excluded_abs=(app,))
        self.assertEqual([d["path"] for d in self.rows("SELECT path FROM documents")], ["노트.md"])

    @unittest.skipIf(sys.platform.startswith("win"), "symlink")
    def test_symlinks_skipped(self):
        outside = self.env.tmp / "outside"
        outside.mkdir()
        (outside / "leak.md").write_text("leak", encoding="utf-8")
        os.symlink(outside, self.env.vault / "link")
        os.symlink(outside / "leak.md", self.env.vault / "leaklink.md")
        self.env.write("ok.md", "ok")
        self.env.scan()
        self.assertEqual([d["path"] for d in self.rows("SELECT path FROM documents")], ["ok.md"])

    def test_case_only_collision_is_warning_not_crash(self):
        self.env.write("A.md", "1")
        try:
            self.env.write("a.md", "2")
        except OSError:
            self.skipTest("case-insensitive fs")
        if len(list(self.env.vault.glob("*.md"))) < 2:
            self.skipTest("case-insensitive fs")
        r = self.env.scan()
        self.assertEqual(r["status"], "CONNECTED")
        self.assertEqual(r["document_count"], 1)
        self.assertIn("PATH_KEY_COLLISION", [w["code"] for w in self.rows("SELECT code FROM scan_warnings")])

    def test_missing_detected_on_rescan_and_recovered(self):
        p = self.env.write("a.md", "내용")
        self.env.scan()
        p.unlink()
        r = self.env.scan()
        self.assertEqual(r["missing_count"], 1)
        self.assertEqual(self.rows("SELECT status FROM documents")[0]["status"], "MISSING")
        self.env.write("a.md", "다시")
        self.env.scan()
        self.assertEqual(self.rows("SELECT status FROM documents")[0]["status"], "ACTIVE")

    def test_document_id_stable_across_rescan(self):
        self.env.write("a.md", "내용")
        self.env.scan()
        d1 = self.rows("SELECT document_id FROM documents")[0]["document_id"]
        self.env.scan()
        self.assertEqual(d1, self.rows("SELECT document_id FROM documents")[0]["document_id"])

    def test_ai_excluded_inherited_and_persisted(self):
        self.env.write("개인/하위/a.md", "x")
        self.env.write("공개/b.md", "x")
        self.env.scan(ai_excluded_top_dirs=("개인",))
        ex = {f["path"]: f["ai_excluded"] for f in self.rows("SELECT path,ai_excluded FROM folders")}
        self.assertEqual(ex, {"개인": 1, "개인/하위": 1, "공개": 0})

    def test_path_not_found_and_not_dir(self):
        s = self.env.scanner()
        r = s.connect_and_scan("v2", "x", str(self.env.tmp / "nope"))
        self.assertEqual(r["status"], "PATH_NOT_FOUND")

    def test_nfd_filename_normalized(self):
        import unicodedata
        name = unicodedata.normalize("NFD", "한글노트.md")
        try:
            self.env.write(name, "x")
        except OSError:
            self.skipTest("fs")
        self.env.scan()
        p = self.rows("SELECT path FROM documents")[0]["path"]
        self.assertEqual(p, unicodedata.normalize("NFC", "한글노트.md"))


if __name__ == "__main__":
    unittest.main()
