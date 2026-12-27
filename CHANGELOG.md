# CHANGELOG — Knowledge Organizer

## 2026-12-27 — 옵시디언 감성 그래파이트 워크벤치

- 이유: 자료 입력과 초안 검토에 집중할 수 있도록 로컬 노트 도구에 맞는 일관된 작업 공간을 구성했다.
- 그래파이트 배경·상승 패널, 바이올렛 주요 동작, 에메랄드 저장/승인·앰버 검토 배지로 시각 체계를 바꿨다. 탐색 사이드바, 상단 경로, 작성 도구막대, 3단계 안내, 검토 분할 패널, 목록 빈 상태를 정돈했다.
- 로컬 시스템/고정폭 글꼴과 직접 작성한 SVG만 사용한다. 외부 CDN·폰트·스크립트·새 의존성을 추가하지 않았고 CSP를 완화하지 않았다.
- 모바일 탐색·단일 열 배치, 가시적 키보드 포커스, 본문 건너뛰기, 모션 감소·고대비 모드를 지원한다.
- 영향 범위: 프런트엔드의 표현 계층만 변경했다. 기존 DOM ID·이벤트 핸들러·API URL·세션 토큰·승인 저장 규칙을 유지했다. 검증 범위와 제한은 `docs/VERIFICATION_STATUS.md`에 기록했다.

## 2026-12-25 — 누구나 쓰는 화면 (1.6)

- 화면을 새로 만들었다. 이유: 서버 응답, 상태 코드, 리비전 같은 개발용 말이 그대로 보여 처음 쓰는 사람이 따라갈 수 없었다.
- 흐름이 줄었다: 보관함 고르기 → 글 붙여 넣기 → 읽어 보고 "보관함에 저장". 고친 내용은 저장할 때 새 리비전으로 남기고 서버 검증을 통과해야만 승인된다. 안전 규칙과 API는 그대로다.
- 노트를 미리보기로 보여 주고, 이름과 폴더를 따로 고른다. 노트 정보(Frontmatter)는 감추되 그대로 지킨다. 어두운 화면, 좁은 창, 끌어다 놓기를 지원한다.
- 서버 기록은 설정의 "기술 기록"으로 옮겼다.
- 규칙 기반 정리에서 같은 문장이 핵심 내용과 정의·절차·결론에 되풀이되던 것을 없앴다.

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
