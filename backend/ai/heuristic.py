"""LLM 없이 규칙으로 같은 JSON 형식을 만들어내는 클라이언트(API 키가 없을 때의 대체 경로).

품질은 낮다. '요약'이 아니라 원문 문장을 추려 보여주며, AI 추론(INFERRED) 문장은 만들지 않는다.
"""
from __future__ import annotations

import json
import re
from collections import Counter

from backend.ai.client import LLMClient, LLMRequest, LLMResponse

_SRC = re.compile(r"<source>\n?(.*?)\n?</source>", re.S)
_TOK = re.compile(r"[0-9A-Za-z가-힣]{2,}")
_STOP = set("그리고 그러나 하지만 때문에 있다 있는 하는 합니다 입니다 이다 대한 통해 위해 에서 으로 이것 그것 the and for that this with are was".split())
_DEF = re.compile(r"^(.{1,24}?)(?:은|는|란|이란)\s+(.{6,200}?(?:이다|한다|다))\.?$")


def tokens(text: str) -> list[str]:
    out = []
    for t in _TOK.findall(text.lower()):
        if t in _STOP:
            continue
        out.append(t)
        if re.fullmatch(r"[가-힣]+", t) and len(t) >= 3:
            out.extend(t[i:i + 2] for i in range(len(t) - 1))
    return out


def _sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?。])\s+|\n+", text)
    return [p.strip(" -•\t") for p in parts if len(p.strip(" -•\t")) >= 6]


class HeuristicClient(LLMClient):
    name = "heuristic"
    is_llm = False

    def complete(self, req: LLMRequest) -> LLMResponse:
        m = _SRC.search(req.user)
        src = m.group(1) if m else req.user
        fn = {"understanding": self._understand, "classification": self._classify, "structuring": self._structure}[req.stage]
        text = json.dumps(fn(req, src), ensure_ascii=False)
        return LLMResponse(req.custom_id, text, 0, 0, "heuristic")

    def _understand(self, req, src):
        lines = [l.strip() for l in src.splitlines() if l.strip()]
        title = re.sub(r"^[#>*\-\s]+", "", lines[0])[:40].strip() if lines else "제목 없음"
        sents = _sentences(src)
        cnt = Counter(tokens(src))
        concepts = [w for w, _ in cnt.most_common(8) if len(w) >= 2][:6]
        defs = []
        for s in sents:
            mm = _DEF.match(s)
            if mm and len(defs) < 5:
                defs.append({"term": mm.group(1).strip(), "definition": s})
        procs = [re.sub(r"^\d+[.)]\s*", "", l) for l in lines if re.match(r"^\d+[.)]\s+\S", l)][:8]
        concl = [s for s in sents if re.search(r"결론|따라서|요약하면|정리하면", s)][:3]
        return {"title": title, "topic": title, "summary": " ".join(sents[:2])[:300], "concepts": concepts,
                "definitions": defs, "procedures": procs, "conclusions": concl}

    def _classify(self, req, src):
        m = re.search(r"<folders>\n(.*?)\n</folders>", req.user, re.S)
        cands = json.loads(m.group(1)) if m else []
        doc_tokens = Counter(tokens(re.search(r"<understanding>\n(.*?)\n</understanding>", req.user, re.S).group(1)))
        best, best_score = None, 0
        for c in cands:
            hay = tokens(c["path"] + " " + " ".join(c.get("sample_titles", [])))
            score = sum(doc_tokens[t] for t in set(hay))
            if score > best_score:
                best, best_score = c["path"], score
        return {"recommended": best, "alternatives": [], "confidence": "low",
                "reason": "폴더명·문서 제목과 겹치는 단어 수 기준(규칙 기반, LLM 아님)" if best else "겹치는 단어가 없어 추천하지 못함"}

    def _structure(self, req, src):
        u = json.loads(re.search(r"<understanding>\n(.*?)\n</understanding>", req.user, re.S).group(1))
        sents = _sentences(src)
        sections = []
        # 제목, 정의, 절차, 결론에 따로 싣는 문장은 핵심 내용에서 되풀이하지 않는다.
        elsewhere = {u.get("title", "").strip()} | {d["definition"] for d in u.get("definitions", [])} | set(u.get("procedures", [])) | set(u.get("conclusions", []))
        sents = [s for s in sents if re.sub(r"^\d+[.)]\s*", "", s).strip() not in elsewhere]
        if sents:
            sections.append({"heading": "핵심 내용", "bullets": [{"text": s[:200], "origin": "SOURCE"} for s in sents[:12]]})
        if u.get("definitions"):
            sections.append({"heading": "정의", "bullets": [{"text": d["definition"][:200], "origin": "SOURCE"} for d in u["definitions"]]})
        if u.get("procedures"):
            sections.append({"heading": "절차", "bullets": [{"text": p[:200], "origin": "SOURCE"} for p in u["procedures"]]})
        if u.get("conclusions"):
            sections.append({"heading": "결론", "bullets": [{"text": c[:200], "origin": "SOURCE"} for c in u["conclusions"]]})
        return {"title": u.get("title") or "제목 없음", "sections": sections}
