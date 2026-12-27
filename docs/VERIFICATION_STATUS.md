# 무엇을 실제로 검증했고, 무엇은 못 했는가

## 이 환경에서 실행해 검증한 것 (`docs/TEST_LOG.txt`)
- 상태 전이: 허용 전이 34개 전부 + 허용되지 않은 모든 조합(100개 이상)이 거부되는지, Job 상태 계산표 전 케이스
- 스캐너: 읽기 전용(파일 바이트 불변), ko_id 중복, 대소문자 충돌, Digital Self·시스템 폴더·앱 폴더 제외, 심볼릭 링크, NFD 파일명, 누락 감지, 문서 ID 안정성
- CREATE 저장: 정상 생성(승인 해시 = 파일 해시), 기존 파일 불변, 점유 시 CONFLICT(덮어쓰기 없음, 대소문자 변형 포함), 같은 경로 동시 저장 경쟁(스레드), 저장 직전 파일이 생기는 경쟁, fsync 실패 후 재시도, 경로 traversal·절대경로·보호 폴더·새 폴더·심볼릭 링크 차단
- **단계별 강제 종료 시뮬레이션**: 저널 7개 지점에서 프로세스가 죽었다고 가정하고 복구 → 파일 정확히 1개·내용 일치·임시 파일 없음·DB 1건·저널 완료. 복구 재실행(멱등), 해시 불일치 시 덮어쓰기 없음, 변조된 저널의 임시 경로는 삭제하지 않음
- **변이 테스트**: 안전장치(덮어쓰기 방지, 점유 검사, 해시 검증, 임시 경로 제한)를 일부러 망가뜨리면 테스트가 실패함을 확인
- AI 파이프라인(가짜 클라이언트): 단계별 모델 분리, 프라이버시 경계(제외 폴더·Digital Self 본문/제목이 프롬프트에 없음), 환각 폴더 폐기, 잘못된 JSON 처리, 취소, 재시도, Batch(단계별 1회 호출, 한 건 실패 격리), 토큰 기록/월 한도, 규칙 기반 모드
- API 계층(HTTP 없이): 전체 흐름, Idempotency 재생·키 재사용 거부, 세션 TTL/갱신/Host/Origin, 시작 시 복구, 백업(무결성+보존), API 키 비노출
- `main.py` 어댑터: 가짜 fastapi 로 import 해 라우트 표·핸들러 시그니처·세션 의존성·미들웨어 확인
- `scripts/verify_http.py` 38개 항목을 표준 라이브러리 기반 shim 서버로 실제 소켓 통신으로 통과 (`main.py` 의 라우트·핸들러·미들웨어를 그대로 호출)
- **실제 FastAPI/uvicorn 서버 기동 + 실제 HTTP 검증 (2026-11-30)**: `KO_HOME=임시폴더`, `KO_PORT=8123` 으로 `python scripts/run.py` 실행 → `GET /` 200 → `python scripts/verify_http.py --base http://127.0.0.1:8123` **38/38 통과**. 임시 Vault 만 사용해 실제 Vault 는 건드리지 않았습니다.
- 전체 자동 테스트 **89건 실행, 실패 0, 오류 0, 건너뜀 4** (`python scripts/run_tests.py`)
- **프론트엔드 스모크 통과 (2026-11-30)**: Node.js 26.13.1 설치 후 `scripts/run_tests.py` 재실행 → `frontend smoke OK: 16 requests` (이전의 node 미설치 차단 해소)

## 검증하지 못한 것 (사용자 PC 에서 확인 필요 → `docs/WINDOWS_CHECKLIST.md`)
1. **프론트엔드 브라우저 실사용**: `node --check`·가짜 DOM 스모크는 통과했지만, 실제 브라우저에서 화면 배치·UX 는 확인하지 못했습니다.
2. **실제 Anthropic API.** 요청/응답 형식은 문서 기준으로 작성했고 실제 호출은 한 번도 해 보지 못했습니다. 모델 이름(claude-haiku-5-5 / claude-sonnet-5-5)도 API 로 확인하지 못했습니다. `scripts/verify_llm.py` 를 먼저 돌리세요. Message Batches 의 응답 필드(`processing_status`, `results_url`, JSONL 결과)도 같은 상태입니다.
3. **Windows 동작**: hard link/rename 기반 무덮어쓰기 확정, 파일 잠금, OneDrive 동기화, 긴 경로, 안티바이러스. (테스트는 Windows 에서 돌았지만 실제 OneDrive 동기화 폴더에서는 미확인)
4. **규모**: 대형 Vault(수만 노트) 스캔 시간·메모리, 200건 처리 시간은 측정하지 않았습니다.
5. **AI 결과 품질**: 폴더 추천 정확도, 구조화 품질은 평가할 수 없습니다(실제 모델·실제 자료 필요).
6. **실제 Vault(`C:\ai`) 쓰기**: 검증은 전부 임시 Vault 에서만 했습니다. 실제 Vault 에 첫 노트를 만들기 전에 사용자가 직접 승인 흐름을 한 번 확인해야 합니다.

## 정정 (이전 대화에서의 제 발언)
- "zip 의 `escapeHtml` 이 아무것도 안 한다"고 한 것은 **틀렸습니다.** 채팅에 붙여넣어진 텍스트에서 엔티티가 풀려서 그렇게 보였던 것이고, zip 의 원본 코드는 `&amp;`, `&lt;` 등으로 올바르게 치환합니다. (같은 일이 코드를 채팅에 붙여넣을 때의 위험을 보여줍니다.) 이 프로젝트의 프론트엔드는 아예 `innerHTML` 을 쓰지 않습니다.
- 확인된 사실: zip 은 6개 파일(+README)뿐이고 `path_guard`, `hashing`, `create_journal_service`, `ai_pipeline_service`, DB 마이그레이션 SQL 이 없어 **그대로는 실행할 수 없습니다.** `config.py` 가 어느 깊이에서든 `Obsidian` 이름의 폴더를 제외하고, `asyncio.create_task` 결과를 보관하지 않으며, 스캐너가 Frontmatter `id` 중복을 처리하지 않습니다. 이 프로젝트에서는 모두 다르게 구현했습니다.
- 앞선 다른 세션의 평가문("직접 돌려서 확인했다" 등)은 이 대화에서 제가 확인한 내용이 아니므로 근거로 쓰지 않았고, 위 목록은 이 세션에서 파일을 직접 읽고 실행한 결과입니다.

## 이전 코드(zip) 대비 무엇이 달라졌나
| 항목 | 이전(zip) | 이 프로젝트 |
| --- | --- | --- |
| 실행 가능 여부 | 핵심 모듈 누락 | 서비스 계층 전체 + 89개 자동 테스트 |
| 상태 변경 | 여러 파일에서 직접 `UPDATE ... status` | `transition()` 하나, 표에 없으면 예외, CAS |
| AI | 없음(규칙 기반 초안 표시) | 단계별 모델 분리 + Batch + 토큰 기록 + 규칙 모드 폴백 |
| 최종 파일 생성 | (모듈 없음) | 임시→검증→무덮어쓰기 확정, 저널 6단계, 강제 종료 시뮬레이션 테스트 |
| Frontmatter | `id` 읽음 / 중복 시 스캔 실패 가능 | `ko_id`, 중복은 경고로 처리 |
| Digital Self | 플래그(`ai_excluded`)에 의존 | 서버 코드가 스캔·생성·AI 입력에서 하드 차단 |
| 승인 화면 | 승인만 | 승인·거절·보류·보류 해제·편집·리비전 이력·안전 검사 표시 |
| TXT | UTF-8 만 | UTF-8(BOM)/CP949 |
| 세션 | 토큰 | 토큰+TTL+자동 갱신+모든 요청 Host 검사+Origin 필수 |

## 추가 (2026-12-25, 1.6 화면)
- 실행해 본 것: 리눅스에서 실제 서버와 Chromium으로 보관함 연결, 붙여 넣기, 정리, 이름·폴더·내용 고치기, 저장, 같은 이름 막기, 목록, 설정, 어두운 화면, 폭 420px. 저장 전에는 보관함에 파일이 생기지 않았다. 자동 테스트 95건 통과.
- 못 해 본 것: 사용자의 Windows PC와 실제 옵시디언 보관함, 실제 AI 호출.

## 추가 (2026-12-27, 그래파이트 UI 개편)

- Linux에서 `python scripts/run_tests.py`: 기존 자동 테스트 **95건, 실패 0·오류 0·건너뜀 0**, Node 프런트엔드 스모크 통과. `python -m pytest -q`: **95 passed, 7 subtests passed**. `node --check frontend/app.js` 통과.
- 실제 FastAPI/uvicorn 서버(127.0.0.1:8765)에서 `scripts/verify_http.py`: **38/38 통과**. `python packaging/build_windows.py`: Windows ZIP 빌드 성공. Windows에서 ZIP을 실행한 것은 아니다.
- 실제 Chromium에서 임시 보관함 연결, 붙여넣기, 초안 보기, 내용·이름 고치기, 승인 저장, 정리한 목록, 설정, TXT 업로드를 확인했다. 승인 전 파일이 생기지 않고 승인한 편집 내용만 저장되는지 확인했다.
- 작성 화면 320·390·700·768·1024·1440px, 검토 화면 320·390·768·1024·1440px에서 가로 넘침이 없음을 확인했다. 데스크톱·모바일 스크린샷을 검수했고 모션 감소 설정과 브라우저 오류 없음도 확인했다.
- 기본 브랜치와 비교해 기존 DOM ID·ID 선택자·이벤트 핸들러·API URL 보존을 확인했다. 외부 리소스는 없으며 SVG 파비콘도 동일 출처에서 제공한다.
- 범위 밖: 실제 Anthropic 호출, 실제 사용자 Vault, Windows 실행·OneDrive·잠금 동작, Safari/Firefox. 기존 분석의 초단기 완료 시 첫 결과 조회 타이밍 문제와 매우 짧은 원문에서의 규칙 기반 초안 실패는 이번 표현 계층 개편에서 수정하지 않았다. 브라우저 성공 흐름은 충분한 길이의 자료를 사용하고 Job 응답에 300ms 지연을 둔 조건에서 검증했다.

## 추가 (2026-12-27, 2세대 아카이브 카드 서랍)

- 환경: Linux ARM64, Python 3.12.3, Node 22.23.4, 실제 Chromium. 임시 KO_HOME·가짜 Vault만 사용했다.
- `python scripts/run_tests.py`: **95건 통과, 실패 0·오류 0·건너뜀 0**, Node DOM 스모크 통과. `npm ci` 감사 취약점 0, `npm run lint` JS 구문·CSS 검사, `python -m compileall -q backend scripts packaging tests` 통과.
- `npm run test:e2e`: **16/16 통과**. 데스크톱 및 Pixel 7의 Android 사용자 에이전트·터치·모바일 뷰포트 Chromium에서 보관함 연결, 붙여넣기, 승인 전 파일 미생성, 내용·이름 편집, 승인 저장, 기존 노트 바이트 불변, 같은 이름 충돌, TXT 업로드, 보류·해제, 검색·분류, 백업·복구, 키보드 건너뛰기, 모션 감소, 테마 저장을 확인했다. 작성·목록·보관함·설정과 검토 화면 320·390·700·768·1024·1440px에서 가로 넘침이 없었다. 밝은/어두운 네 화면의 axe WCAG A/AA 자동 위반 0, 브라우저 JS 오류 0. 추가 모바일·다크 스크린샷 검사 2/2 통과.
- 첫 결과 조회가 비어 있고 다음 Job 조회가 AWAITING_APPROVAL이면 결과를 다시 폴링하도록 경합을 수정했다. 이전 검증의 인위적인 Job 응답 지연 없이 정상 흐름을 통과했고, 두 조회 사이에 완료되는 상황도 회귀 검증했다.
- 실제 FastAPI/uvicorn 서버의 `scripts/verify_http.py`: **38/38 통과**. 기존 DOM ID 보존과 `git diff --check` 통과. API·DB·승인 규칙·CSP·127.0.0.1 바인딩은 변경하지 않았다.
- `python packaging/build_windows.py`: **19.3MB Windows ZIP 생성 성공**. 새 CSS·테마 스크립트와 기존 앱 파일·uv.exe·start.bat 포함, 배치 파일 CRLF를 확인했다. 기존 Windows workflow는 변경하지 않았다.
- CI에 고정 npm 의존성, 구문/CSS 검사, 격리된 데스크톱·Android 터치 브라우저 E2E와 실패 추적 아티팩트를 추가했다. 최초 접근성 검사는 30초 제한을 넘겼으므로 90초로 조정했고 최종 전체 실행은 모두 통과했다.
- **검증하지 않은 것:** 실제 Android 기기/네이티브 에뮬레이터, 실제 Windows start.bat 실행·OneDrive·파일 잠금, 실제 Anthropic 호출, Safari/Firefox, 사용자 Vault. 이 저장소에는 Android 앱/패키징/에뮬레이터 스크립트, 서비스 워커, TypeScript 타입 검사 또는 정적 export 빌드가 없다. 모바일 검사는 Android OS 실행을 의미하지 않는다. PR의 Windows CI 및 새 브라우저 CI 결과는 병합 전에 별도로 확인해야 한다.
