# CHANGELOG — Knowledge Organizer

## [2026-11-30] 프론트엔드 스모크 차단 해소

- **유형**: Verified
- **내용**: Node.js 26.13.1 설치 후 `scripts/run_tests.py` 재실행 → `frontend smoke OK: 16 requests`. 전체 89건 실패 0.
- **이유**: 이전에는 node 미설치로 프론트 스모크를 건너뛰었음.

## [2026-11-30] Phase H 검증: 실제 서버 기동 + HTTP 38/38

- **유형**: Fixed / Verified
- **수정**: `tests/test_verify_http_script.py` — Windows(cp949)에서 subprocess 출력 디코딩 실패로 테스트 1건이 오류였음. `encoding="utf-8", errors="replace"` 지정.
- **결과**:
  - `python scripts/run_tests.py` → **89건 실행, 실패 0, 오류 0, 스킵 4** (스킵은 Windows 전용/노드 등 환경 조건)
  - `KO_HOME=임시폴더 KO_PORT=8123 python scripts/run.py` → `GET /` **200**
  - `python scripts/verify_http.py --base http://127.0.0.1:8123` → **38/38 통과**
- **범위**: 임시 KO_HOME·임시 Vault 만 사용. 실제 Vault `C:\ai` 는 읽지도 쓰지도 않음.
- **남은 것**: 프론트엔드 node 스모크(node 미설치), 실제 Anthropic API, 실제 Vault 첫 노트 생성(사용자 확인).

## [2026-11-30] 프로젝트 위치 이전 (Vault 밖)

- **유형**: Changed
- **내용**: `C:\ai\knowledge-organizer` → `C:\ai-projects\knowledge-organizer`
- **이유**: 마스터 프롬프트 §1-2(12), §3 — 코드·DB·로그를 Vault 안에 두지 않는다.
  기존 위치는 Vault(`C:\ai`) 내부여서 규칙 위반이었다.
- **영향**: 95개 파일 이동, `ko_data/db/organizer.db` 포함. 파일 내용 변경 없음.
- **승인**: 사용자 확정 (프로젝트 폴더 `C:\ai-projects\knowledge-organizer`, Vault `C:\ai`).

## [2026-11-30] Phase A 문서 생성

- **유형**: Added
- **내용**: `AGENTS.md`, `TODO.md`, `CHANGELOG.md` 신규 생성.
- **이유**: Phase A 완료 기준(환경 확인 + 골격 + 기본 문서).
- **환경 확인 결과**:
  - Python 3.14.7
  - node: 미설치
  - fastapi / uvicorn / pydantic / PyYAML / python-multipart: 설치됨
  - Vault `C:\ai` 존재, `Digital Self/AGENTS.md` 존재
  - 기존 프로젝트 존재 → 덮어쓰지 않고 위치만 이전

## 스키마 버전 관리 · lifespan (2026-12-14)
- `init_db`: `NNN_*.sql` 순번 마이그레이션 + `schema_version` 표. 기존 DB는 001 적용으로 간주, 더 새로운 DB는 거부.
- `@app.on_event("startup")` → `lifespan`. `main.py` 의 오래된 "실행해 보지 못했다" 주석 정리.
- 테스트 4건 추가 (총 93건 통과).
