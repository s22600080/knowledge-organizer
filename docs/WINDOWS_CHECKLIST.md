# Windows / 실제 환경 확인 체크리스트 (개발 환경에서 검증하지 못한 것들)

이 프로젝트는 Linux 개발 환경에서 테스트했습니다. 아래는 **사용자 PC 에서 직접 확인해야** 하는 항목입니다. 실제 Vault 를 쓰기 전에 **복사본 Vault** 로 먼저 해 보세요.

## 0. 설치·실행
- [ ] Python 3.10+ 설치 확인 → `pip install -r requirements.txt`
- [ ] `python scripts/run_tests.py` → 전부 통과 (Windows 에서 일부 테스트는 symlink 권한 때문에 건너뜁니다. 건너뜀 개수를 확인)
- [ ] `set KO_HOME=C:\ko_data` (Vault 밖) → `python scripts/run.py` → 브라우저에서 `http://127.0.0.1:8000`
- [ ] 다른 터미널에서 `python scripts/verify_http.py` → 38건 모두 PASS (임시 Vault 사용. 끝나면 UI 에서 실제 Vault 를 다시 연결)

## 1. 파일 시스템 (Windows 고유)
- [ ] **덮어쓰기 방지**: 복사본 Vault 에서 이미 있는 이름으로 저장 시도 → `PATH_OCCUPIED` / 기존 파일 내용 불변. (NTFS 에서는 `os.link` 가 동작하고, 안 되는 드라이브(exFAT, 일부 네트워크 드라이브)에서는 `os.rename` 폴백 — 이때도 기존 파일이 있으면 실패해야 함)
- [ ] **대소문자**: `Note.md` 가 있을 때 `note.md` 저장 시도 → 충돌로 막히는지
- [ ] **한글 파일명 / 이모지 / 긴 경로**(경로 길이 200자 제한 메시지) 생성
- [ ] **동기화 폴더**(OneDrive, Dropbox 등)에 Vault 가 있을 때: 저장 직후 `.tmp_ko_*` 가 남지 않는지, 동기화 충돌 사본이 생기지 않는지
- [ ] **파일 잠금**: Obsidian 이 열고 있는 폴더에 저장 → 정상 동작 / 안티바이러스가 임시 파일을 잡을 때 `IO_ERROR` 후 재시도 가능한지
- [ ] **강제 종료**: 저장 중(승인 직후) 작업 관리자로 서버 프로세스 종료 → 재시작 → 복구 화면/자동 복구 결과가 `docs/DESIGN_v1.5.md` 6장과 맞는지 (파일 중복·유실 없음)
- [ ] **TXT 인코딩**: 메모장으로 저장한 한글 TXT(ANSI=CP949)가 업로드되고 `인코딩 감지: cp949` 로 표시되는지

## 2. 스캔
- [ ] 실제 Vault(복사본) 스캔 시간(노트 수 대비), `.obsidian` 제외, `Digital Self` 가 폴더 목록에 **없는지**
- [ ] 노트를 복제(Obsidian 에서 "파일 복사")한 뒤 스캔 → `ID_CONFLICT` 경고가 보이고 스캔이 죽지 않는지 (`ko_id` 가 있는 노트만 해당)

## 3. 실제 LLM (API 키 필요)
- [ ] `set ANTHROPIC_API_KEY=...` → `python scripts/verify_llm.py` (필요하면 `--batch`)
- [ ] `set KO_LLM_PROVIDER=anthropic` 로 서버 실행 → 화면 상단에 "AI 모드" 표시
- [ ] 한 건 분석 → 폴더 추천이 **허용 폴더 목록 안에서만** 나오는지, `Digital Self`·AI 제외 폴더가 추천되지 않는지
- [ ] 토큰 사용량(이력·설정 화면)이 API 콘솔의 사용량과 대략 일치하는지
- [ ] 모델 이름이 계정에서 유효한지(기본값 claude-haiku-5-5 / claude-sonnet-5-5 는 시스템 정보 기준 이름이며 API 로 확인하지 못했음). 다르면 `KO_MODEL_SMALL/STRONG` 로 지정
- [ ] (선택) `KO_BATCH_MODE=1` → 여러 건 입력 후 "일괄 분석" → 결과 도착까지 시간 확인

## 4. 브라우저
- [ ] Chrome/Edge 에서 승인 → 저장 완료 → Obsidian 에서 해당 노트가 바로 보이는지
- [ ] 세션 만료(`KO_SESSION_TTL=60` 으로 시험) 후 동작: 자동 갱신 후 요청이 재시도되는지
- [ ] 같은 승인 버튼을 빠르게 두 번 클릭 → 파일이 하나만 생기는지
