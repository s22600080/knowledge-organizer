import json

from backend.ai.client import LLMClient, LLMError, LLMRequest, LLMResponse


class RecordingFake(LLMClient):
    """프롬프트를 기록하고, 단계별로 정해진 JSON 을 돌려주는 가짜 클라이언트."""
    name = "fake"
    is_llm = True

    def __init__(self, folders_pick=None, bad_stage=None, fail_stage=None, fixed_title="가짜 제목"):
        self.calls: list[LLMRequest] = []
        self.batch_calls = 0
        self.folders_pick = folders_pick
        self.bad_stage = bad_stage
        self.fail_stage = fail_stage
        self.fixed_title = fixed_title

    def _answer(self, r: LLMRequest) -> str:
        if r.stage == self.bad_stage:
            return "이건 JSON 이 아닙니다"
        if r.stage == "understanding":
            return json.dumps({"title": self.fixed_title, "topic": "t", "summary": "요약 문장입니다.", "concepts": ["회의", "결정"],
                               "definitions": [], "procedures": [], "conclusions": ["결론"]}, ensure_ascii=False)
        if r.stage == "classification":
            return "```json\n" + json.dumps({"recommended": self.folders_pick, "alternatives": [], "confidence": "medium", "reason": "r"}) + "\n```"
        return json.dumps({"title": self.fixed_title, "sections": [
            {"heading": "핵심", "bullets": [{"text": "원문 내용", "origin": "SOURCE"}, {"text": "추론 내용", "origin": "INFERRED"}]}]}, ensure_ascii=False)

    def complete(self, r):
        self.calls.append(r)
        if r.stage == self.fail_stage:
            raise LLMError("일시적 오류", retryable=True)
        return LLMResponse(r.custom_id, self._answer(r), 100, 50, r.model)

    def complete_batch(self, reqs):
        self.batch_calls += 1
        self.calls.extend(reqs)
        return [LLMResponse(r.custom_id, self._answer(r), 100, 50, r.model) for r in reqs]
