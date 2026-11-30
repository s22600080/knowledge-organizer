# Knowledge Organizer — 통합 설계 v1.5 (1-A 구현 기준)

이 문서는 v1.4 설계서(1-A 최소 CREATE / 1-B 보강 분리)를 **그대로 기반**으로 하고, 구현하면서 정해야 했던 부분과
v1.4 표대로면 정상 흐름이 막히는 부분을 보강한 구현 기준 문서입니다. v1.4 와 다른 곳은 모두 "v1.5 변경"으로 표시했습니다.
코드와 문서가 어긋나지 않도록 상태 전이표는 코드(`backend/core/states.py`)에서 생성했습니다.

## 1. 범위 (v1.4 와 동일)
1-A = 자료 입력 → 원본 보존 → AI 이해·폴더 추천 → CREATE 초안 → 사용자 편집 → 새 리비전 → 기본 검증 → 승인 → CREATE 저널 →
새 파일 생성 → 해시 확인 → DB 반영. UPDATE/MOVE/새 폴더 생성/File Watcher/고급 Conflict Center 는 구현하지 않습니다(API 는 `PHASE_NOT_SUPPORTED` 501).
1-B(유사 문서 상세 비교, 관계 제안, 출처 4분류, 복구 UI 고도화, 백업 정책 완성, 예외 테스트 확대)는 미구현입니다.

## 2. 구조
`frontend/`(순수 HTML/JS, 서버 데이터는 textContent 로만 표시) → `backend/main.py`(FastAPI 어댑터, 얇음) → `backend/app.py`(Api: HTTP 와 무관한 동작) →
서비스 계층(`backend/services/*`, `backend/ai/*`, `backend/core/*`) → SQLite(WAL). 서비스 계층은 표준 라이브러리 + PyYAML 만 사용합니다.

| 모듈 | 책임 |
| --- | --- |
| `core/path_guard.py` | 상대경로 정규화(NFC), 금지문자·예약명·끝의 점/공백·길이, traversal, 심볼릭 링크, 보호 폴더 판정, 임시파일 경로 제한 |
| `core/states.py` | **결과 상태 전이 단일 진입점**(CAS), Job 상태 계산표 |
| `core/markdown_validator.py` | YAML 구문, title, ko_id, 경로, 금지 문자, 빈 본문, 보호 폴더 |
| `core/note_builder.py` | AI 구조 데이터 → Markdown. Frontmatter 는 코드가 만든다(LLM 이 쓰지 않음) |
| `services/vault_scanner_service.py` | 읽기 전용 인덱싱, ko_id 중복·대소문자 충돌 경고 |
| `services/result_service.py` | AI 결과 등록, 리비전, 승인/거절/보류 |
| `services/create_journal_service.py` | CREATE 저널 6단계 |
| `services/recovery_service.py` | 저널 진단·복구 |
| `ai/pipeline.py`, `ai/client.py`, `ai/heuristic.py` | 단계별 모델 분리, Batch, 토큰 기록, LLM 없는 규칙 모드 |

## 3. 결과 상태 전이표 (T01~T34)
v1.4 3.3 은 "REVIEW_REQUIRED → APPROVED·REJECTED·DEFERRED" 로만 되어 있어, 검토 화면에서 사용자가 **편집**하는 가장 흔한 흐름이 표에 없었습니다.
또 저장 중 경로 경쟁, 복구 후 재시도 같은 경로도 빠져 있어 보강했습니다. 표에 없는 전이는 코드에서 `IllegalTransition`(HTTP 409)입니다.

| 코드 | 이전 | 이후 | 의미 | 출처 |
| --- | --- | --- | --- | --- |
| T01 | GENERATED | REVIEW_REQUIRED | AI 초안 검증 통과 | v1.4 표 |
| T02 | GENERATED | EDITED | 사용자 수정 리비전(검증 실패 상태 유지) | v1.4 표 |
| T03 | GENERATED | NEEDS_REANALYSIS | 재분석 필요 | v1.4 표 |
| T04 | EDITED | REVIEW_REQUIRED | 수정 리비전 검증 통과 | v1.4 표 |
| T05 | EDITED | EDITED | 수정 리비전 재저장(여전히 검증 실패) | **v1.5 추가** |
| T06 | EDITED | NEEDS_REANALYSIS | 재분석 필요 | v1.4 표 |
| T07 | REVIEW_REQUIRED | APPROVED | 사용자 승인 | v1.4 표 |
| T08 | REVIEW_REQUIRED | REJECTED | 사용자 거절 | v1.4 표 |
| T09 | REVIEW_REQUIRED | DEFERRED | 사용자 보류 | v1.4 표 |
| T10 | REVIEW_REQUIRED | EDITED | 검토 중 새 리비전 | **v1.5 추가** |
| T11 | APPROVED | SAVING | CREATE 저널 시작 | v1.4 표 |
| T12 | APPROVED | CONFLICT | 저장 전 경로 점유/검사 충돌 | v1.4 표 |
| T13 | APPROVED | EDITED | 승인 후 편집: 새 리비전+새 승인 필요 | **v1.5 추가** |
| T14 | SAVING | SAVED | 파일 생성·DB 반영 완료 | v1.4 표 |
| T15 | SAVING | SAVE_FAILED | 재시도 가능한 저장 실패 | v1.4 표 |
| T16 | SAVING | NEEDS_RECOVERY | 복구 필요 | v1.4 표 |
| T17 | SAVING | CONFLICT | 저장 중 경로 경쟁 패배 | **v1.5 추가** |
| T18 | DEFERRED | REVIEW_REQUIRED | 보류 해제 | v1.4 표 |
| T19 | DEFERRED | EDITED | 보류 중 편집 | **v1.5 추가** |
| T20 | DEFERRED | REJECTED | 보류 중 거절 | **v1.5 추가** |
| T21 | CONFLICT | EDITED | 경로 변경 리비전 | v1.4 표 |
| T22 | CONFLICT | NEEDS_REANALYSIS | 재분석 필요 | v1.4 표 |
| T23 | CONFLICT | REJECTED | 충돌 결과 거절 | **v1.5 추가** |
| T24 | SAVE_FAILED | SAVING | 저장 재시도 | v1.4 표 |
| T25 | SAVE_FAILED | NEEDS_RECOVERY | 복구 필요 | v1.4 표 |
| T26 | SAVE_FAILED | EDITED | 저장 실패 후 편집 | **v1.5 추가** |
| T27 | SAVE_FAILED | REJECTED | 저장 실패 결과 거절 | **v1.5 추가** |
| T28 | NEEDS_REANALYSIS | GENERATED | 재분석 결과 생성 | v1.4 표 |
| T29 | NEEDS_REANALYSIS | REJECTED | 재분석 대신 거절 | **v1.5 추가** |
| T30 | NEEDS_RECOVERY | SAVED | 복구로 완료 확인 | v1.4 표 |
| T31 | NEEDS_RECOVERY | REJECTED | 복구 대신 거절 격리 | v1.4 표 |
| T32 | NEEDS_RECOVERY | SAVE_FAILED | 안전 정리 후 재시도 가능 | **v1.5 추가** |
| T33 | GENERATED | REJECTED | 검증 실패한 초안 거절 | **v1.5 추가** |
| T34 | EDITED | REJECTED | 수정 중 거절 | **v1.5 추가** |

**v1.5 변경 (중요):** 사용자가 편집한 리비전이 검증에 실패하면 `NEEDS_REANALYSIS` 가 아니라 **`EDITED` 에 머뭅니다**(T05). 사용자는 재분석이 아니라 고쳐서 다시 저장하고 싶기 때문입니다.
검증을 통과하면 같은 트랜잭션에서 `EDITED → REVIEW_REQUIRED`(T04)로 이어집니다.

## 4. Job 상태 계산표 (결과들로부터 계산)
실행 단계(`UPLOADED`, `ANALYZING`, `FAILED`, `CANCELLED`)는 파이프라인이 정하고, 결과가 생긴 뒤에는 아래 규칙으로 **매번 다시 계산**합니다(`FAILED`/`CANCELLED` 는 건드리지 않음). 위에서 아래로 먼저 맞는 규칙 적용.

| 순위 | 조건 | Job 상태 |
| --- | --- | --- |
| 1 | NEEDS_RECOVERY 결과가 하나라도 있음 | NEEDS_RECOVERY |
| 2 | SAVING 결과가 하나라도 있음 | SAVING |
| 3 | GENERATED·EDITED·REVIEW_REQUIRED·APPROVED·CONFLICT·SAVE_FAILED·NEEDS_REANALYSIS 중 하나라도 있음 | AWAITING_APPROVAL |
| 4 | 위가 없고 DEFERRED 가 있음 | ON_HOLD |
| 5 | 모두 종료(SAVED/REJECTED), SAVED 가 하나 이상 | COMPLETED |
| 6 | 모두 REJECTED | REJECTED |

## 5. 데이터 모델 (v1.4 3.2 + 구현에 필요한 보강)
- 불변 보장: `result_revisions`, `approval_records` 는 DB 트리거로 UPDATE/DELETE 를 막습니다.
- `operation_journal`: 같은 `(vault, target_path_key)` 와 같은 `result_id` 에 **활성 저널은 하나만**(부분 UNIQUE 인덱스) → 동시 저장 경쟁을 DB 가 차단.
- `idempotency_keys`: 성공 응답만 재생. 실패한 요청의 키는 삭제해 같은 키로 재시도 가능.
- `ai_usage`: 단계·모델·모드(sync/batch)·입출력 토큰(API 응답 기준 실제값).
- `state_transitions`: 모든 상태 전이 기록(코드·사유).
- `documents.ko_id` / `id_conflict`, `scan_warnings`: Frontmatter ID 중복 처리.
- **v1.5 변경:** Frontmatter 키는 `id` 가 아니라 **`ko_id`**(접두어). Digital Self 등 다른 시스템의 `id` 와 섞이지 않게 하기 위함 — `docs/VAULT_COEXISTENCE.md`.
- `documents.path_key` 는 `(vault, path_key)` UNIQUE. 대소문자만 다른 파일이 있으면 하나만 인덱싱하고 `PATH_KEY_COLLISION` 경고.

## 6. CREATE 저장 프로토콜 (v1.4 6장 구현)
1. **PREPARED**: 사전조건(승인·리비전·해시·경로·Vault 연결·활성 저널 없음) 검증 → 저널 기록 + `APPROVED→SAVING` 을 한 트랜잭션에서.
2. **TEMP_WRITTEN**: 대상과 같은 폴더에 `.tmp_ko_<operation_id>.md` 를 `x` 모드(이미 있으면 실패)로 쓰고 flush+fsync.
3. **TARGET_VALIDATED**: 임시 파일 해시 = 승인 해시, 경로 재검사(심볼릭 링크·점유).
4. **FILE_COMMITTED**: `os.link(임시, 대상)` — 대상이 있으면 `FileExistsError`(덮어쓰기 없음). 이후 임시 파일 삭제. hard link 가 불가능한 Windows 환경에서만 `os.rename`(Windows 에서는 대상이 있으면 실패)으로 대체.
5. **DB_COMMITTED**: documents 인덱스 멱등 upsert.
6. **COMPLETED**: 저널 완료 + `SAVING→SAVED` + Job 재계산 (한 트랜잭션).
경로 점유 판정은 대소문자·NFC/NFD 차이를 같은 이름으로 봅니다. 점유 시 자동 번호를 붙이지 않고 `CONFLICT`.
**재시작 복구 표(6.3)** 는 `recovery_service.py` 에 그대로 구현했고, 시작 시 자동으로 하는 것은 "최종 파일이 있고 해시가 정확히 일치 → DB 만 맞추고 완료"뿐입니다.
임시 파일 삭제는 저널에 기록된 **Vault 내부의 `.tmp_ko_` 파일**에만 허용됩니다(저널을 변조해도 다른 파일은 지우지 않음).

## 7. AI 파이프라인
단계: Input Processing → Content Understanding → Classification → Retrieval → Structuring → Validation (진행률은 실제 완료된 단계 기준: 10/35/55/70/90/100).
- **단계별 모델 분리(v1.5):** 이해·분류 = 소형(`KO_MODEL_SMALL`, 기본 claude-haiku-5-5), 구조화(최종 초안) = 상위(`KO_MODEL_STRONG`, 기본 claude-sonnet-5-5).
- **Batch(v1.5):** `KO_BATCH_MODE=1` 이면 Job 이 `UPLOADED` 로 대기하고, "일괄 분석" 이 단계마다 모든 Job 의 요청을 Message Batches 1회로 보냅니다. 한 Job 의 실패가 다른 Job 을 막지 않습니다.
- **토큰 기록(v1.5):** 모든 호출의 입출력 토큰을 `ai_usage` 에 기록, 월 한도(`KO_MONTHLY_TOKEN_LIMIT`) 초과 시 새 Job 거부. 사전 "예상 토큰"은 구현하지 않았습니다(정확하지 않은 추정을 비용처럼 보이게 하지 않기 위해).
- **프라이버시 경계:** LLM 에는 정리할 원문 + (AI 제외·보호 폴더가 아닌) 폴더명과 문서 **제목**만 보냅니다. 기존 노트 본문은 보내지 않습니다. AI 가 추천한 폴더는 허용 목록과 대조해 환각·금지 폴더를 버립니다.
- **프롬프트 주입 방어:** 원문은 `<source>` 안의 데이터로만 취급하도록 지시하고, 노트는 코드가 렌더링합니다(LLM 이 Frontmatter 를 쓰지 않으므로 원문이 YAML 을 깨뜨릴 수 없음).
- **출처 구분(1-A 최소):** 원문 기반 `SOURCE`, AI 추론 `INFERRED`(노트에 `〔AI 추론〕` 표기). 4분류(DIRECT/PARAPHRASED/INFERRED/USER_ADDED)는 1-B.
- **유사 문서(1-A 최소):** 제목·경로 키워드 겹침. 경고 표시만 하고 기존 문서는 건드리지 않음.
- **LLM 없음 모드:** `KO_LLM_PROVIDER=heuristic`(기본). 규칙으로 원문 문장을 추려 같은 JSON 형식으로 만듭니다. 화면에 항상 표시됩니다.

## 8. 보안
127.0.0.1 바인딩, 세션 토큰(TTL, 만료 시 같은 출처 확인 후 갱신), **모든 요청(정적 파일 포함)에 Host 검사**(DNS rebinding 방어), 쓰기 요청은 Origin 필수,
CSP/nosniff/no-store, 내부 오류 상세 비노출, API 키는 환경변수에서만 읽고 응답·로그·DB 에 남기지 않음, 프론트엔드는 `innerHTML` 미사용.

## 9. 알려진 한계 (1-A)
- 새 폴더 생성 불가: 대상 폴더는 이미 있어야 함.
- 외부에서 파일을 바꾸는 것(Obsidian 에서 직접 편집)은 저장 직전 경로 재검사로만 대응. File Watcher 없음.
- 인덱스는 수동 스캔(재인덱싱 버튼). 스캔 후 생긴 외부 변경은 다음 스캔 전까지 반영되지 않음.
- Job 의 AI 단계는 1 Job = 1 결과(CREATE 1건). 한 자료에서 여러 노트를 만드는 분할은 미구현(상태·Job 계산표는 다중 결과를 지원).
