# 노트 정리함 (Knowledge Organizer 1.6)

Obsidian Vault 에 **내가 승인한 새 노트만** 안전하게 만들어 주는 로컬 도구입니다.
자료(TXT/붙여넣기) → 원본 보존 → AI 이해·폴더 추천 → 노트 초안 → 내가 편집 → 검증 → 승인 → 새 파일 생성(기존 파일은 절대 덮어쓰지 않음).

- 설계: `docs/DESIGN_v1.5.md` (v1.4 기반, 변경점 표시)
- 같은 Vault 의 Digital Self(OpenCode)와의 충돌 방지: `docs/VAULT_COEXISTENCE.md` ← **먼저 읽기**
- 검증 현황·한계: `docs/VERIFICATION_STATUS.md`, 테스트 로그 `docs/TEST_LOG.txt`
- 내 PC 에서 확인할 항목: `docs/WINDOWS_CHECKLIST.md`

## 아카이브 카드 서랍 UI

크림색 종이, 잉크 테두리와 카드 탭으로 자료 입력·검토·보관함·설정을 하나의 서재처럼 구성했습니다. 상단에서 밝은/어두운 아카이브 모드를 전환하며, 정리한 것 화면에서는 최근 30개의 노트를 제목과 상태로 찾을 수 있습니다. 외부 폰트나 CDN 없이 Windows 묶음에서도 같은 화면을 제공합니다.

개발용 브라우저 검사에는 Node 22와 Python 서버 의존성이 필요합니다. 앱 실행에는 Node가 필요하지 않습니다.

```bash
npm ci
npm run lint                         # JavaScript 구문 + CSS 검사
npx playwright install chromium
npm run test:e2e                     # 임시 데이터만 사용, 16개 데스크톱/폰 브라우저 검사
```

별도 가상환경을 사용하면 `KO_PYTHON`에 Python 실행 경로를 지정하세요. 시스템 Chromium을 사용하려면 `KO_CHROMIUM_PATH`를 지정할 수 있습니다. Android 프로젝트는 실제 OS 에뮬레이터가 아니라 Pixel 7 터치 브라우저 프로필입니다. 기존 Python 자동 테스트 및 Windows ZIP 빌드는 아래 명령을 그대로 사용합니다.

## 이 저장소가 담고 있는 것

| 부분 | 내용 | 상태 |
|---|---|---|
| **Knowledge Organizer** (이 폴더의 앱) | 승인한 노트만 Vault에 만드는 로컬 도구. FastAPI + SQLite + HTML | 동작함. 자동 테스트 100건 통과 |
| **Digital Self** (설계) | 개인 인지 모델을 근거와 승인 위에 쌓는 시스템의 설계 문서와 운영 원칙 | 문서만 있음. 실행 코드 없음 |

앱은 Digital Self의 "근거를 모델에 반영하기 전에 승인한다"는 단계를 지키는 데 쓰려고 만들었습니다. 만들면서 겪은 실패와 점수, 고친 과정은 [`history/HISTORY.md`](history/HISTORY.md)에 있습니다.

## 위치
- 프로젝트(코드·DB·로그): `C:\ai-projects\knowledge-organizer` — **Vault 밖**
- Vault: `C:\ai`
- 데이터 기본값: `KO_HOME` 미지정 시 `C:\ai-projects\knowledge-organizer\ko_data`

## 그냥 쓰기 (Windows, 설치할 것 없음)
`KnowledgeOrganizer-Windows.zip`을 풀고 `start.bat`을 두 번 누릅니다. 브라우저가 열리면 찾아 둔 옵시디언 보관함을 고릅니다. 파이썬은 처음 켤 때 저절로 준비됩니다. 기록은 `%LOCALAPPDATA%\KnowledgeOrganizer`에 남습니다.

- 묶음 만들기: `python packaging/build_windows.py`
- `v`로 시작하는 태그를 올리면 GitHub이 Windows에서 켜 본 뒤 Releases에 올립니다. (`.github/workflows/windows-package.yml`)

## 개발자용 시작
```bash
pip install -r requirements.txt
python scripts/run_tests.py                 # 전체 자동 테스트
# Windows 예시 (Vault 밖에 데이터 폴더 지정 권장)
set KO_HOME=C:\ko_data
python scripts/run.py                       # http://127.0.0.1:8000
python scripts/verify_http.py               # 다른 터미널: HTTP 수준 확인(임시 Vault 사용)
```
LLM 없이도 동작합니다(규칙 기반 초안, 화면에 표시). AI 를 쓰려면:
```bash
set ANTHROPIC_API_KEY=...
set KO_LLM_PROVIDER=anthropic
python scripts/verify_llm.py                # 먼저 연결·모델 이름 확인
python scripts/run.py
```
환경변수 전체 목록은 `scripts/run.py` 상단 설명 참고. 화면 순서: **보관함 고르기 → 새 노트(글 붙여 넣기) → 읽어 보고 "보관함에 저장"**. 저장하다 멈춘 것은 설정에서 마무리한다.

## 안전 보장 (모두 자동 테스트로 확인됨)
- 승인 전에는 Vault 에 아무 파일도 생기지 않음. 스캔은 읽기 전용.
- 저장은 새 파일만. 같은 경로(대소문자 차이 포함)에 이미 있으면 `CONFLICT` 로 멈추고 기존 파일은 그대로.
- 저장 도중 프로세스가 죽어도 재시작 시 파일 중복·유실 없이 복구. 최종 파일은 삭제하지 않음.
- `Digital Self/` 는 스캔·생성·AI 전송에서 코드로 차단. LLM 에는 원문과 허용 폴더의 폴더명·제목만 전송(기존 노트 본문 미전송).
- 생성 노트의 Frontmatter 는 `ko_` 접두어 키만 사용(다른 시스템과 충돌 없음).

## 구성
```
backend/  core/(경로·상태·검증·노트 생성)  services/(스캔·결과·저장·복구·백업)  ai/(파이프라인·클라이언트)  app.py(동작)  main.py(FastAPI)
frontend/ index.html, app.js      tests/ 95개 + 프론트 스모크      scripts/ run, run_tests, verify_http, verify_llm      docs/
```
1-A 범위 밖(미구현): 기존 노트 수정/이동, 새 폴더 생성, File Watcher, 고급 충돌 해결, 유사 문서 상세 비교 — 해당 API 는 501 을 돌려줍니다.
