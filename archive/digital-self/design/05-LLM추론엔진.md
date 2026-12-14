---
id: "doc-05-llm-reasoning-engine"
type: "design-document"
document_no: 5
status: "User Stated"
approval_status: "approved"
created_at: "2026-11-27"
updated_at: "2026-11-30"
implementation_status: "Designed"
source_refs:
  - "[[01-시스템아키텍처]]"
  - "[[04-인지엔진]]"
related_models:
  - "[[03-개인모델]]"
tags:
  - digital-self
  - design
  - llm
---

# 05. LLM 추론 엔진 — LLM Reasoning Engine

> **상태:** `Planned` (파이프라인과 구성 요소 설계만 존재, API 연결 미구현).
> **핵심:** LLM은 Digital Self가 아닙니다. LLM은 Layer 5의 교체 가능한 구성 요소입니다.

---

## 1. 원칙

1. **개인 정보 전체를 매번 LLM에 입력하지 않습니다.** 요청에 필요한 모델·기억·증거만 조회해 조립합니다.
2. **LLM은 교체 가능해야 합니다.** 제공자 종속을 피합니다.
3. **여러 모델을 함께 활용하는 구조**를 고려합니다 (예: 문체는 소형 모델, 판단은 대형 모델).
4. **개인 데이터의 외부 전송은 사용자가 승인한 범위에서만** 수행합니다.
5. **LLM이 생성한 판단을 개인 모델의 새 사실로 자동 저장하지 않습니다** → 반드시 승인 절차.
6. 초기 실험에서 **API 연결을 무리하게 구현하지 않습니다.**
   먼저 Markdown 기반 개인 모델을 읽고 분석하는 과정이 작동하는지 확인합니다.

---

## 2. 파이프라인

```text
User Input
   │
   ▼
① Request Interpreter        요청 유형·범위·제약 해석
   │
   ▼
② Cognitive Router           필요한 인지 모듈 선택 (실행 매트릭스 적용)
   │
   ▼
③ Personal Model Retriever   관련 개인 모델 항목 조회 (전체 주입 금지)
   │
   ▼
④ Memory Retriever           관련 기억·증거 조회 (부족 시 명시)
   │
   ▼
⑤ Evidence & Context Assembly근거 묶음 조립 — 출처·상태값 포함
   │
   ▼
⑥ LLM Reasoning Engine       추론 수행 (Model Gateway → Provider Adapter)
   │
   ▼
⑦ Cognitive Result Integration결과 통합 (개인 기준 / 일반 논리 분리 표기)
   │
   ▼
⑧ Consistency & Uncertainty Check 일관성·불확실성 점검
   │
   ▼
⑨ Digital Self Output        출력 (+ 출처, 예측 보류 여부, 검증 항목)
```

### 각 단계의 입출력

| # | 단계 | 입력 | 출력 | 실패 시 |
|---|---|---|---|---|
| ① | Request Interpreter | 사용자 요청 원문 | 요청 유형, 범위, 누락 정보 | 누락 명시 → 질문 |
| ② | Cognitive Router | 요청 유형 | 실행 모듈 목록 | 규칙 미적용 시 Perception 단일 실행 |
| ③ | Model Retriever | 상황 기술 | 관련 모델 항목 + `evidence_refs` | 0건 → "개인 모델 근거 없음" |
| ④ | Memory Retriever | 상황 기술 | 관련 기억 목록 | 0건 → "관련 기억 없음" |
| ⑤ | Context Assembly | ③④ 결과 | 근거 패키지 (출처 포함) | 출처 없는 항목 제외 |
| ⑥ | LLM Reasoning | 근거 패키지 + 프롬프트 | 후보 결론 | 응답 실패 → 재시도 후 실패 보고 |
| ⑦ | Result Integrator | 후보 결론 | 통합 결과 | 모듈 간 충돌 → 충돌 보존 |
| ⑧ | Consistency Check | 통합 결과 | 일관성/불확실성 판정 | 충돌 → `Contradicted` 표기 |
| ⑨ | Output | 검증된 결과 | 최종 출력 | 검증 실패 → 출력 보류 + 사유 |

---

## 3. 구성 요소

| 구성 요소 | 역할 | 입력 | 출력 | 상태 |
|---|---|---|---|---|
| **Model Gateway** | 모델 선택·라우팅의 단접 접점. 요청 성격(판단/문체/요약)에 따라 모델 선택 | 요청 메타데이터 | 사용할 모델 결정 | Planned |
| **LLM Provider Adapter** | 제공자별 API·인증·형식 차이 흡수 | Gateway 결정 | 통일된 호출 인터페이스 | Planned |
| **Prompt Management** | 프롬프트 템플릿 저장·버전 관리 | 템플릿 ID + 변수 | 완성 프롬프트 | Planned (버전은 `version` 속성) |
| **Context Builder** | 모델+기억+증거를 요청별로 조립 | ③④⑤ 결과 | 최적화된 컨텍스트 | Planned |
| **Personal Model Retriever** | 관련 모델 항목 선별 (전체 주입 금지) | 상황 기술 | 항목 목록 | Planned |
| **Memory Retriever** | 관련 기억 선별 | 상황 기술 | 기억 목록 | Planned |
| **Reasoning Orchestrator** | 인지 모듈 실행 순제 제어 | ② 결과 | 모듈 실행 결과들 | Planned |
| **Result Integrator** | 산출물 통합, 개인/일반 분리 표기 | 모듈 결과 | 통합 결과 | Planned |
| **Output Validator** | 상태값·출처·형식 검증 | 최종 결과 | 통과/차단 + 사유 | Planned |

### 3-1. Model Gateway 라우팅 규칙 (설계)

| 요청 성격 | 후보 모델 | 근거 |
|---|---|---|
| 판단·예측 (simulate) | 개인 근거가 많이 필요한 모델 | 판단 재현이 최우선 |
| 문체 재현 (사용자 글쓰기) | 문체 특화/소형 모델 | 문체 학습과 판단 학습 **구분** (금지 9번) |
| 요약·정리 | 저비용 모델 | 판단 개입 최소화 |
| 증거 추출 | 구조화 출력이 강한 모델 | 추출 정확도 |

> 실제 모델 목록은 **환경 확인 후 결정**합니다. (`12-미결정사항`에 등록)

---

## 4. 컨텍스트 조립 규칙

1. **전체 주입 금지:** 모든 모델·기억을 넣지 않습니다. 요청 관련 항목만.
2. **출처 동반:** 각 근거에는 `source_file` + `source_location` + `status`를 붙입니다.
3. **상태 구분:** `User Stated` / `AI Inferred`를 시각적으로 구분해 전달합니다.
4. **시간 표기:** `valid_from`/`valid_until`을 함께 전달해 과거/현재를 구분합니다.
5. **부족함 명시:** 근거 0건이면 "근거 없음"이라고 시스템이 먼저 말합니다.
6. **전송 범위:** 외부 API 전송 시 마스킹할 민감 정보 목록을 사용자 승인 범위에 따라 적용합니다.

---

## 5. 출력 검증 (Output Validator)

출력은 다음을 통과해야 합니다.

- [ ] 모든 주장에 `status` 값이 붙어 있는가 (사실/추론 구분)
- [ ] 개인 기준이 모델 문서로 추적 가능한가
- [ ] 출처 없는 확정 표현이 없는가
- [ ] 예측 근거 부족 시 보류가 표시되었는가
- [ ] 충돌(`Contradicted`)이 누락되지 않았는가
- [ ] 금지 14항 위반이 없는가
- [ ] 구현하지 않은 기능을 구현됐다고 주장하지 않았는가

**검증 실패 시:** 출력을 내보내지 않고 사유와 함께 보고합니다.

---

## 6. 초기 실험에서의 실제 동작

최초 실행은 API 없이 규칙 기반으로 검증할 수 있으며 실제 API 경로는 보류입니다.

```text
사용자 요청
  → OpenCode(=현재 LLM)가 5-설계문서 + 2-개인모델 폴더를 직접 읽음
  → 위 파이프라인의 ①~⑤,⑦~⑨를 사람이/에이전트가 단계적으로 수행
  → ⑥의 LLM 추론은 현재 에이전트 자체가 수행
  → 결과를 4-시뮬레이션/에 문서로 저장
```

즉, **파이프라인이 문서로 정의된 상태로 먼저 검증**하고,
이후 Model Gateway/Provider Adapter를 구현합니다. (금지 12번: 미구현을 구현이라고 하지 않음)

---

## 7. 보안 · 전송

| 규칙 | 내용 |
|---|---|
| 로컬 우선 | 원본·모델은 로컬 저장 |
| 전송 전 확인 | 외부 API 전송 전 전송 범위를 사용자에게 확인 |
| 최소 전송 | 요청에 필요한 근거만 전송 |
| 키 보관 | API 키는 코드·문서에 절대 포함하지 않음 |
| 자동 저장 금지 | LLM 출력을 모델에 자동 반영하지 않음 |

---

## 8. 구현 상태

| 항목 | 상태 |
|---|---|
| 파이프라인 설계 | `Designed` |
| 구성 요소 9종 규격 | `Designed` |
| Markdown 기반 수동 추론 | `Planned` (Phase G에서 First Proof로 최초 수행) |
| Model Gateway / Provider Adapter | `Planned` |
| Prompt Management | `Planned` |
| Output Validator 자동화 | `Planned` |
| API 연결 | `Planned` |

---

## 9. 관련 문서

[[01-시스템아키텍처]] · [[04-인지엔진]] ·
[[03-개인모델]] · [[10-보안개인정보]] ·
[[12-미결정사항]]

## 10. 변경 이력

- 2026-11-27: 최초 작성 (Phase B-3). 9단계 파이프라인, 구성 요소 9종, Gateway 라우팅 규칙,
  컨텍스트 조립 6규칙, 출력 검증 체크리스트 7종, 초기 실험의 API 미사용 방침 정의.
