import tempfile
import unittest
from pathlib import Path

from backend.core.path_guard import (
    PathValidationError,
    make_path_key,
    normalize_relative_path,
    resolve_inside_vault,
)


class NormalizeRelativePathTests(unittest.TestCase):
    def test_normalizes_unicode_to_nfc_and_keeps_nested_paths(self):
        self.assertEqual(
            normalize_relative_path("자료/가나.md"),
            "자료/가나.md",
        )

    def test_rejects_windows_device_names_even_with_extensions(self):
        for value in ("CON", "con.txt", "NUL.md", "COM1.log", "LPT9.csv", "AUX.jpeg"):
            with self.subTest(value=value), self.assertRaises(PathValidationError):
                normalize_relative_path(value)

    def test_rejects_ambiguous_or_unsafe_segments(self):
        for value in ("", "/절대.md", "C:/절대.md", "../밖.md", "안/../밖.md",
                      "안//빈칸.md", "폴더/이름.", "폴더/이름 ", "a:b.md", "a\\b.md"):
            with self.subTest(value=value), self.assertRaises(PathValidationError):
                normalize_relative_path(value)

    def test_path_key_is_case_and_unicode_normalization_insensitive(self):
        self.assertEqual(make_path_key("Notes/가.md"), make_path_key("notes/가.md"))

    def test_resolve_rejects_symlink_components(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            vault = base / "vault"
            outside = base / "outside"
            vault.mkdir()
            outside.mkdir()
            (outside / "secret.md").write_text("keep", encoding="utf-8")
            link = vault / "linked"
            try:
                link.symlink_to(outside, target_is_directory=True)
            except (OSError, NotImplementedError):
                self.skipTest("symlink creation is unavailable on this runner")
            with self.assertRaises(PathValidationError) as caught:
                resolve_inside_vault(vault, "linked/secret.md")
            self.assertEqual(caught.exception.code, "PATH_SYMLINK")
            self.assertEqual((outside / "secret.md").read_text(encoding="utf-8"), "keep")


if __name__ == "__main__":
    unittest.main()
