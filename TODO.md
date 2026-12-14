# TODO — Knowledge Organizer (Phase 1-A)

프로젝트: `C:\ai-projects\knowledge-organizer` (Vault 밖)
Vault: `C:\ai`
갱신: 2026-11-30

## Phase 상태

| Phase | 내용 | 상태 | 비고 |
|---|---|---|---|
| A | 환경 확인, 프로젝트 골격, AGENTS/README/TODO/CHANGELOG | Completed | 2026-11-30 Vault 밖으로 이전 완료 |
| B | 기반(config, hashing, path_guard, frontmatter, validator, note_builder, DB, states) | Implemented | 테스트 존재 |
| C | 읽기 전용 스캐너, 원본 입력, Job 생성 | Implemented | 테스트 존재 |
| D | 결과·리비전·승인 서비스 | Implemented | 테스트 존재 |
| E | CREATE 저장 엔진, 복구, 백업 | Implemented | 강제 종료 시뮬레이션 테스트 존재 |
| F | AI 파이프라인 (client, heuristic, pipeline) | Implemented | 가짜 클라이언트 테스트 |
| G | HTTP API, 보안, 프론트엔드 | Implemented | 실서버 기동·HTTP 38/38 확인 (프론트는 node 미설치로 미검증) |
| H | 통합 검증, 문서, 최종 보고 | Completed | 2026-11-30 검증·문서 갱신 완료 |

## 검증 작업

| ID | 작업 | 상태 | 완료 기준 |
|---|---|---|---|
| V-1 | `scripts/run_tests.py` 전체 실행 | Done | 89건 실행 / 실패 0 / 오류 0 / 스킵 4 (2026-11-30) |
| V-2 | 프론트 smoke (`node`) | Done | Node.js 26.13.1 설치 후 `frontend smoke OK: 16 requests` (2026-11-30) |
| V-3 | 실제 FastAPI 서버 기동 + HTTP 검증 | Done | 8123 포트 기동, `GET /` 200, `verify_http.py` 38/38 통과 (임시 KO_HOME·임시 Vault) |
| V-4 | 실제 LLM API 검증 (`verify_llm.py`) | Requires User Decision | API 키 필요 |
| V-5 | Windows 전용 동작 확인 | Requires User Decision | `docs/WINDOWS_CHECKLIST.md` |
| V-6 | 실제 Vault(`C:\ai`)에 첫 노트 생성 | Requires User Decision | 사용자가 직접 승인 흐름 1회 확인 권장 |

## Requires User Decision

| ID | 항목 | 내용 |
|---|---|---|
| U-1 | 실제 LLM API 사용 | 유료 호출 승인 필요 |
| U-2 | Windows 실기 확인 | 덮어쓰기 방지·파일 잠금·동기화 폴더 |
| U-3 | 1-B 구현 여부 | 현재 501 응답으로 차단 |

## 완료 기준 (Phase 1-A)

- [x] Vault 밖 프로젝트 폴더
- [x] `AGENTS.md` / `README.md` / `TODO.md` / `CHANGELOG.md`
- [x] `Digital Self` 보호 규칙 문서화
- [x] 전체 테스트 통과 확인 (V-1: 89/89, 실패 0)
- [x] 실제 FastAPI 서버 기동 + HTTP 38/38 (V-3)

## 갱신 (2026-12-14)

- 테스트: py -3 scripts/run_tests.py (PYTHONUTF8=1) → 93건 통과, 실패 0, 오류 0, 건너뜀 4 (기존 89건에서 증가: DB 스키마 버전 관리 테스트 추가)
- 완료: DB 스키마 버전 관리(순번 마이그레이션), FastAPI lifespan 전환, GitHub Actions CI(.github/workflows/test.yml) 추가. 로컬 커밋 완료, 원격 push 대기
- 완료: docs/TEST_LOG.txt는 테스트 실행마다 바뀌는 로그라서 git 추적에서 제외
- 미확인: GitHub Actions 실제 실행 결과, Windows 실행 확인, 실제 LLM API 호출
- 원격 저장소 s22600080/knowledge-organizer가 GitHub에 아직 없음 (push 실패 원인)