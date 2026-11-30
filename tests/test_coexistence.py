"""Digital Self(OpenCode) 와 같은 Vault 를 쓸 때의 충돌 방지 검증."""
import unittest

from backend.app import Api
from backend.core.frontmatter import parse_frontmatter
from backend.services.errors import ServiceError
from tests.fakes import RecordingFake
from tests.helpers import EnvTestCase

DS_NOTE = """---
id: "ds-001"
type: "personal-model"
model_type: "preference"
status: "AI Inferred"
approval_status: "pending"
tags:
  - digital-self
  - personal-model
---
# 선호
DS_SECRET_PREFERENCE
"""


class Coexistence(EnvTestCase):
    def build(self):
        self.env.write("Digital Self/AGENTS.md", "규칙")
        self.env.write("Digital Self/2-개인모델-Personal-Model/04-선호-Preference/a.md", DS_NOTE)
        self.env.write("Digital Self/0-원본데이터-Raw-Data/대화-Chats/c.md", "대화 DS_RAW_SECRET")
        self.env.write("강의/기존.md", "---\ntitle: 기존\n---\n내용")

    def test_digital_self_never_touched_indexed_or_sent(self):
        self.build()
        ds_before = {k: v for k, v in self.env.snapshot().items() if k.startswith("Digital Self/")}
        fake = RecordingFake(folders_pick="Digital Self/2-개인모델-Personal-Model")
        a = Api(self.env.cfg, client=fake)
        a.vault_connect("vault-main", "t", str(self.env.vault))
        self.assertEqual([d["path"] for d in a.documents("vault-main")["documents"]], ["강의/기존.md"])
        self.assertEqual([f["path"] for f in a.folders("vault-main")["folders"]], ["강의"])
        src = a.source_create("vault-main", "PASTE", None, "새 자료 내용입니다")
        job = a.job_create(src["source_id"], "vault-main")
        res = a.job_results(job["job_id"])["results"][0]
        self.assertFalse(res["proposed_path"].lower().startswith("digital self"))   # AI 가 추천해도 버린다
        blob = "\n".join(c.system + c.user for c in fake.calls)
        for s in ("DS_SECRET_PREFERENCE", "DS_RAW_SECRET", "Digital Self", "personal-model", "AI Inferred"):
            self.assertNotIn(s, blob)
        # 사용자가 경로를 Digital Self 로 바꿔도 막힌다 (대소문자 변형 포함)
        for bad in ("Digital Self/새.md", "digital self/새.md", "DIGITAL SELF/x/새.md"):
            out = a.revision_create(res["result_id"], a.result_get(res["result_id"])["current_revision_id"], bad, res["markdown_content"])
            self.assertEqual(out["validation_status"], "FAILED", bad)
            self.assertTrue(any("PATH_BLOCKED" in e for e in out["validation_errors"]), bad)
        self.assertEqual({k: v for k, v in self.env.snapshot().items() if k.startswith("Digital Self/")}, ds_before)

    def test_generated_note_uses_ko_namespace_only(self):
        self.build()
        a = Api(self.env.cfg, client=RecordingFake(folders_pick="강의"))
        a.vault_connect("vault-main", "t", str(self.env.vault))
        src = a.source_create("vault-main", "PASTE", None, "네임스페이스 확인용")
        job = a.job_create(src["source_id"], "vault-main")
        res = a.job_results(job["job_id"])["results"][0]
        fm, _, err = parse_frontmatter(res["markdown_content"])
        self.assertIsNone(err)
        for k in ("id", "type", "status", "approval_status", "model_type", "created_at", "updated_at", "source_refs"):
            self.assertNotIn(k, fm, f"Digital Self 와 겹치는 키: {k}")
        self.assertTrue(fm["ko_id"])
        self.assertEqual(fm["tags"], ["ko/ai-draft"])
        a.approve(res["result_id"], res["current_revision_id"], res["proposed_path"], None, "k1")
        # 생성된 노트는 ko_id 로 식별된다 → AGENTS.md 규칙(읽기 전용 취급)의 근거
        a.vault_rescan("vault-main")
        self.assertEqual(sum(1 for d in a.documents("vault-main")["documents"] if d["path"].startswith("강의/")), 2)

    def test_app_data_outside_vault_not_indexed_even_if_inside(self):
        inner = self.env.vault / "ko_data"
        (inner / "db").mkdir(parents=True)
        (inner / "README.md").write_text("앱 문서", encoding="utf-8")
        from dataclasses import replace
        cfg = replace(self.env.cfg, project_root=inner)
        a = Api(cfg, client=RecordingFake())
        r = a.vault_connect("vault-main", "t", str(self.env.vault))
        self.assertTrue(r["app_inside_vault"])
        self.assertEqual(a.documents("vault-main")["documents"], [])


if __name__ == "__main__":
    unittest.main()
