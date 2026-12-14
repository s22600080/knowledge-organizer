import sqlite3, tempfile, unittest
from pathlib import Path
from backend.db.db import init_db

MIG = Path(__file__).resolve().parents[1] / "backend" / "db" / "migrations"


class SchemaVersionTest(unittest.TestCase):
    def _db(self):
        return Path(tempfile.mkdtemp()) / "t.db"

    def test_fresh_and_idempotent(self):
        p = self._db(); init_db(p, MIG); init_db(p, MIG)
        v = [r[0] for r in sqlite3.connect(p).execute("SELECT version FROM schema_version")]
        self.assertEqual(v, [1])

    def test_legacy_db_without_version_table(self):
        p = self._db(); c = sqlite3.connect(p)
        c.executescript((MIG / "001_init.sql").read_text(encoding="utf-8")); c.close()  # 예전 방식으로 생성
        init_db(p, MIG)
        self.assertEqual([r[0] for r in sqlite3.connect(p).execute("SELECT version FROM schema_version")], [1])

    def test_new_migration_applied_once(self):
        d = Path(tempfile.mkdtemp()); (d / "001_init.sql").write_text("CREATE TABLE a(x);")
        (d / "002_more.sql").write_text("CREATE TABLE b(y);")
        p = d / "t.db"; init_db(p, d); init_db(p, d)
        c = sqlite3.connect(p)
        self.assertEqual([r[0] for r in c.execute("SELECT version FROM schema_version ORDER BY 1")], [1, 2])

    def test_newer_db_refused(self):
        p = self._db(); init_db(p, MIG)
        c = sqlite3.connect(p); c.execute("INSERT INTO schema_version VALUES(99,'x')"); c.commit(); c.close()
        with self.assertRaises(RuntimeError): init_db(p, MIG)
