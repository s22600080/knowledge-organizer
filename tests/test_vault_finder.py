import json
import tempfile
import unittest
from pathlib import Path

from backend.services.vault_finder import find_vaults


class VaultFinderTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.config = self.dir / "obsidian.json"

    def test_recent_first_and_missing_folders_skipped(self):
        for name in ("오래된", "최근"):
            (self.dir / name).mkdir()
        self.config.write_text(json.dumps({"vaults": {
            "a": {"path": str(self.dir / "오래된"), "ts": 1}, "b": {"path": str(self.dir / "최근"), "ts": 2},
            "c": {"path": str(self.dir / "없음"), "ts": 3}, "d": {"ts": 4}, "e": "x"}}), encoding="utf-8")
        self.assertEqual([v["name"] for v in find_vaults(self.config)], ["최근", "오래된"])

    def test_missing_or_broken_config_is_empty(self):
        self.assertEqual(find_vaults(self.config), [])
        for text in ("{", "[]", "{}", '{"vaults": []}', '{"vaults": null}'):
            self.config.write_text(text, encoding="utf-8")
            self.assertEqual(find_vaults(self.config), [], text)
