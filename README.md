> **이 저장소는 보관되었습니다.** 같은 내용과 커밋 기록은 [knowledge-organizer](https://github.com/s22600080/knowledge-organizer)의 [`archive/digital-self`](https://github.com/s22600080/knowledge-organizer/tree/master/archive/digital-self)로 옮겨졌고, 이후 작업은 그쪽에서 합니다.

# Digital Self

**개인의 인지 구조를 근거 기반으로 모델링·재현**하는 E형 독립 인지 시스템을 위한 **Obsidian 지식 볼트 + 설계 문서** 저장소입니다.

> 한 줄 소개: 개인 모델의 정체성·가치·사고·판단·시뮬레이션을, **검증된 근거와 사용자 승인** 위에 쌓아가는 개인 AI의 설계/운영 지침.

이 저장소는 **정제(sanitized)된 공개 사본**입니다. 원본 볼트·개인 근거·민감자료는 별도로 **로컬/private**로 보관합니다. (자세한 내용은 아래 *공개 범위 / 민감자료*.)

---

## 이 프로젝트가 무엇인가

- **Digital Self**는 개인의 인지 구조를 모델링하고 재현하는 **E형 독립 인지 시스템**의 설계입니다.
- **일반 AI 비서·일정/할 일 관리 앱이 아닙니다.** Obsidian은 자료와 모델을 확인·관리하는 인터페이스이고, **LLM은 추론 엔진이지 Digital Self 자체가 아닙니다.**
- **예측은 사용자의 실제 의사나 인격으로 취급하지 않습니다.**
- **실행형 앱 코드는 없습니다.** 현재는 **제품/아키텍처/보안 설계 + 운영 거버넌스 + 빈 양식** 문서이며, 선택적 **VitePress 문서사이트 빌드 설정**(`package.json`, `.vitepress`, `vercel.json`, `index.md`)만 더해져 있습니다.

---

## 주요 기능 / 구조

### 데이터 층 (Raw → Design)

| 층 | 경로 | 역할 | 이 공개 사본에 포함? |
|---|---|---|---|
| Raw | `1-원본/` | 원문·원본·수집 스냅샷 (읽기전용, 수정/이동/삭제 금지) | **제외** |
| Evidence | `2-근거/` | 원본에서 확인된 근거 | **제외** |
| Model | `3-모델/` | 승인된 개인 모델 | **제외** |
| Memory | `4-기억/` | 승인된 사건·의미·절차·작업 기억 (현재 승인 기억 0건, 안내문만) | **제외** |
| Simulation | `5-검증/` | 검증·예측 실험 (Test 홀드아웃은 Vault 밖 격리) | **제외** |
| Design | `design/` | 설계·정책 | **일부 포함**(민감정보 제외한 설계문서) |
| Templates | `templates/` | 빈 양식 | **포함** |

### 사실 · 추론 · 승인 분리 (AGENTS §3)

- `status`: `User Stated` · `User Confirmed` · `AI Inferred` · `Uncertain` · `Contradicted` · `Deprecated`
- `approval_status`: `pending` · `approved` · `rejected` · `superseded`
- `implementation_status`: `Planned` · `Designed` · `Implemented` · `Tested` · `Operational`
- `status`와 `approval_status`는 서로 대체하지 않음. 사용자 승인만으로 `AI Inferred`/`Uncertain`/`Contradicted`를 사실로 승격하지 않음. `Contradicted`·High 위험은 즉시 `pending`.
- **설계(`Designed`) ≠ 구현(`Implemented`) ≠ 검증 통과(`Tested`) ≠ 실제 운영(`Operational`).** `Tested`는 재현 가능한 테스트 통과, `Operational`은 실제 운영 확인까지 있어야 함.

### 모델 업데이트 파이프라인 (AGENTS §7)

`원본 확인 → 작성 주체·시점·맥락 확인 → Evidence 추출 → 기존 모델 비교 → 일치·변화·모순 판정 → 제안 → 위험도 분류 → 사용자 승인 → 모델 반영 → 변경 이력`

- 원본이 없으면 모델 업데이트를 만들지 않음. 승인 전 제안은 Model에 반영하지 않음.
- `Evidence → 승인된 Model → 실제 선택 사례로 검증` 연결이 없으면 "모델에 반영 완료"로 보고하지 않음. **실제 선택 사례가 없으면 First Proof 성공으로 보지 않음**(`06-의사결정` 항목 0건, 수집 중; `07-언어` 미완).

### 시뮬레이션 (AGENTS §8)

- `/simulate` 또는 "내 관점에서 판단해 봐" 요청이 있을 때만 예측. 출력 순서: 상황 이해 → 조회 모델 → 근거 → 기준 → 선택지 → 예상 선택 → 근거 → 불확실성 → 실제 선택 비교.
- 근거가 부족하면 예측을 보류. 삭제·전송·공개·계정 변경·메시지 발송은 **실행 전 승인**.

### 보안 · 개인정보 (AGENTS §5 + `design/10-보안개인정보.md`)

- **원본 로컬 우선**, 외부 전송 전 확인, 사용자 통제권. 원본 읽기전용. **API 키·인증정보는 문서/코드에 복사 금지**(환경변수/별도 보관; `service.json` 등 자격증명 복사 금지).
- **민감 정보 최소화**, 전송 전 마스킹 목록(이름·연락처·계정·위치 등)은 사용자와 협의(OD-D4; **마스킹 목록 `Planned`**, **외부 전송 금지 기본**).
- **민감 평가 원문·임상 서술은 Evidence에만**, 모델/시뮬레이션은 검증된 수치·경향 요약 + `evidence_refs`만.
- **검사·임상 보고서 등 민감 평가 자료는 원본/Evidence 보관만 허용**, Identity·Value·Thinking·Decision 예측·판정 근거로 **사용 금지**(사용자 지시 2026-12-01). 기존 유래 항목은 삭제하지 않고 `Deprecated`/`superseded`. 점술·자가검사류도 모델 미연결.
- 생년월일·학교·가족·계정 식별자·대화 원문 최소 노출. **비밀번호·토큰·쿠키·API 키 저장/공개 금지.** 외부 전송·공개 업로드·계정 변경은 별도 승인.
- **세션 연속성(§10)**: 메모리 공유가 아니라 **파일**(`0-시작하기/시작안내·할일·변경기록·운영지침`, `2-근거/원본-모델-연결표`, `4-기억/`)로 유지; 승인 기억 0건이면 "관련 기억 없음", 지어내지 않음. `AGENTS.md`는 프로젝트 지침이지 안전·정직·승인 원칙을 바꾸지 않음.

---

## 기술 스택

- **Obsidian**(Vault), **Markdown**, YAML frontmatter(`id/type/status/approval_status/implementation_status/created_at/updated_at/source_refs|evidence_refs/...`).
- **LLM은 추론 엔진**으로만 사용. 실행형 앱 코드 없음; 문서 + 선택적 VitePress 빌드 설정(`vitepress` devDependency).
- 공개 데모 사이트는 **VitePress**로 정적 빌드(별도; 아래 *Vercel 배포*).

---

## 설치 방법 / 실행 방법

실행형 앱이 아니라 **문서/지식 볼트**입니다. 코드 설치·실행 명령이 없습니다.

1. [Obsidian](https://obsidian.md) 설치
2. 이 저장소를 클론하거나 내려받기
   ```bash
   git clone https://github.com/s22600080/digital-self.git
   cd digital-self
   ```
3. Obsidian에서 **Open folder as vault**로 이 폴더 열기
4. `design/00-제품정의.md` → `AGENTS.md` → `design/10-보안개인정보.md` 순으로 읽기; `templates/`의 빈 양식으로 새 분석 문서 작성

---

## 설계 문서

| 문서 | 내용 |
|---|---|
| [00 제품 정의](design/00-제품정의.md) | 무엇을 만들고 무엇을 만들지 않는지, 14개 금지 사항 |
| [01 시스템 아키텍처](design/01-시스템아키텍처.md) | 전체 구조와 계층 |
| [02 데이터 아키텍처](design/02-데이터아키텍처.md) | 원본 → 근거 → 모델 흐름과 파일 규칙 |
| [04 인지 엔진](design/04-인지엔진.md) | 모델을 써서 판단을 만드는 방식 |
| [05 LLM 추론 엔진](design/05-LLM추론엔진.md) | 언어 모델을 어디까지 맡기는지 |
| [06 기억 아키텍처](design/06-기억아키텍처.md) | 의미·일화·절차·작업 기억 4종 |
| [07 학습 전략](design/07-학습전략.md) | 새 기록이 들어올 때 모델을 고치는 방법 |
| [08 시뮬레이션 평가](design/08-시뮬레이션평가.md) | 블라인드 테스트와 유사도 평가 |
| [09 자율성 아키텍처](design/09-자율성아키텍처.md) | AI가 혼자 해도 되는 일과 안 되는 일 |
| [10 보안·개인정보](design/10-보안개인정보.md) | 로컬 보관, 외부 전송 제한 |
| [11 개발 로드맵](design/11-개발로드맵.md) | 단계별 진행 상황 |
| [12 미결정 사항](design/12-미결정사항.md) | 아직 정하지 못한 것 |

작업 양식은 [templates](templates/README.md)에 있습니다. 문서 안의 `[[문서명]]` 표기는 Obsidian 링크이고, 개인 자료를 다루는 문서(03 개인 모델 등)는 공개하지 않았습니다.

이 과정에서 만든 학습·생활 도구들: [커리큘럼 루틴](https://github.com/s22600080/curriculum-routine-v3), [뾱알림](https://github.com/s22600080/bbok-alarm)

## 프로젝트 구조

```text
digital-self/
├── AGENTS.md            # 단일 운영 기준(거버넌스): 정체성·데이터 층·사실/추론/승인·원본/삭제·민감자료·수집·모델 업데이트·시뮬레이션/외부 행동·감사/문서·세션 연속성(§10)
├── README.md            # 이 문서
├── CONTRIBUTING.md      # 기여 절차
├── SECURITY.md          # 민감정보·비밀 정책, 신고 방법
├── LICENSE              # MIT (아래 라이선스; 당신이 바꾸거나 제거 가능)
├── .gitignore           # 시크릿·개인 데이터 층 차단
├── .vercelignore        # Vercel 배포에서 민감/비공개 항목 제외(방어용)
├── package.json         # VitePress 빌드 스크립트 (docs:dev / docs:build / docs:preview)
├── package-lock.json
├── vercel.json          # VitePress 빌드/출력 설정(Vercel 연동용 예시)
├── index.md             # 문서사이트 첫 페이지
├── .vitepress/
│   └── config.mjs       # 문서사이트 메뉴·사이드바
├── public/
│   └── vercel.json      # 정적 산출물용 cleanUrls 설정
├── design/              # 제품정의·시스템/데이터 아키텍처·인지엔진·LLM추론·기억·학습·시뮬레이션·자율성·보안개인정보·로드맵·미결정사항
│   ├── 00-제품정의.md
│   ├── 01-시스템아키텍처.md
│   ├── 02-데이터아키텍처.md
│   ├── 04-인지엔진.md
│   ├── 05-LLM추론엔진.md
│   ├── 06-기억아키텍처.md
│   ├── 07-학습전략.md
│   ├── 08-시뮬레이션평가.md
│   ├── 09-자율성아키텍처.md
│   ├── 10-보안개인정보.md
│   ├── 11-개발로드맵.md
│   └── 12-미결정사항.md
└── templates/           # 빈 양식: 원본등록·증거추출·모델업데이트·판단시뮬레이션·평가기록 (+ README)
```

> **이 공개 사본에서 의도적으로 제외**: `1-원본`, `2-근거`, `3-모델`, `4-기억`, `5-검증`, `7-일일`, `0-시작하기/변경기록`, `design/03-개인모델`, `design/99-설계참고`, `design/이전-기록`, 검사·임상 보고서 등 민감 평가 자료, 대화 원문, 계정 식별자, 비밀정보, `.obsidian`, `opencode.db*`, `service.json`, `.env*`, 원본 볼트·중복·Out of Scope.

---

## 개발 진행 상황 (정직하게)

- 현재 단계: **설계·운영 규칙 정리 중. 실행형 앱 코드 없음.** `implementation_status`는 `Planned/Designed` 위주이며, **`Operational`·`Tested` 항목이 아직 없습니다.** `status`/`approval_status`와 무관하게 "모델에 반영 완료"로 과장하지 않음.
- **예측 정확도·First Proof(실제 선택 사례 검증)·Decision 모델(`06-의사결정` 항목 0건)·`07-언어` 미완.** `templates/판단시뮬레이션` 결과를 실제 선택과 비교하는 파이프라인은 설계 단계.
- 알려진 미해결: `design/12-미결정사항.md`, `design/10-보안개인정보.md`(마스킹 `Planned`, 백업/복구 `Planned`, 전송 전 자동확인 `Planned`, OD-D4, `.obsidian` 설정/잔존 혼동, 백업 부재 등).
- **설계·목업·폴백은 구현 완료로 보고하지 않습니다.**

---

## Vercel 배포 (데모 사이트) — **임시·정제본 한정**

이 repo(**실행형 앱 코드 없음**)는 그대로 올리면 Markdown이 렌더링되지 않습니다. **VitePress로 빌드한 `dist`** 또는 단일 `index.html`을 올립니다.

- **`vercel.json`**(예): `{ "buildCommand": "npm run docs:build", "outputDirectory": ".vitepress/dist", "cleanUrls": true }`. **`.vercelignore`**로 민감/비공개 제외. **Vercel 기본 = 공개 URL**; **Deployment Protection**(유료/옵션)으로 비공개. 환경변수/시크릿은 **Vercel 설정**(커밋 금지).
- **임시·익명 배포**: `vercel deploy --temporary`(로그인 불필요) → **60분 만료** + **claim URL**. **영구 보관**: `vercel login` → claim. **자동 sync 아님**(내용 바꾸면 재빌드/재배포). 
- **이 repo와 자동 연동 아님**(정제본에서 빌드한 정적 산출물 직접 업로드한 예). **배포 주소는 배포 후 정확한 값으로 채우기**(거짓/임시 URL을 미리 적지 않음).
- **정제본만 + 빌드 출력 민감정보 0 확인 + `gitleaks`/`trufflehog` + 수동 검토** 후 공개. (내가 만든 임시 데모 URL은 본 README에 영구 기록하지 않음; 별도 정제 VitePress 폴더에서 배포.)

---

## 공개 범위 / 민감자료

**포함(정제된 공개 사본):** `AGENTS.md`, `README`, `LICENSE`, `.gitignore`, `.vercelignore`, `vercel.json`, `6-설계`의 비개인 설계문서, `8-양식` 빈 양식.

**제외(비공개 유지):** Raw 원본, 개인 Evidence/Model/Memory/Simulation, 변경이력, **검사·임상 보고서 등 민감 평가 자료**(원문·유래 요약 포함), 대화 원문, 실명·생년월일·학교·가족·계정 식별자, **비밀번호·토큰·쿠키·API 키·자격증명**, 기타 별도 프로젝트/백업(Out of Scope).

원본 볼트는 본 저장소와 **분리된 private/로컬** 위치에 둡니다. `.gitignore`/`.vercelignore`로 차단(방어용; 보장 아님). **공개 전 시크릿 스캐너 + 수동 검토.** **키워드/정규식 스캔은 100% 유출 부재를 증명 못 함.**

---

## 기여 방법

1. 이슈 확인 → 새 브랜치 → `AGENTS.md` 규칙(원본 불변·사실/추론/승인 분리·민감자료 최소화·비밀정보 금지·변경 전 사용자 승인·**실제 실행/검증한 것만 보고**) 준수 → PR.
2. 새 분석 문서는 `id/type/status/approval_status/created_at/updated_at/source_refs|evidence_refs` + `8-양식`. 변경 이유·영향·승인·검증은 `0-시작하기/변경기록.md`(원본 볼트) 기록; **과거 기록 보존**.
3. **민감정보·비밀정보·개인 데이터를 포함한 PR은 받지 않습니다.**

---

## 라이선스

**MIT License** — `LICENSE` 파일. (정제된 비개인 콘텐츠 기준. 당신의 개인 자료는 미포함. 변경/제거 자유.) **공개 repo지만 민감정보는 미포함**; MIT는 *포함된* 내용의 재사용 조건일 뿐, 제외된 비공개 자료를 부여하지 않음.

---

## 문의

궁금한 점·버그·과장 여부 지적은 **GitHub Issues**에. (민감정보는 절대 이슈/공개에 넣지 마세요.)

---

## 보안 · 기여

- **`SECURITY.md`**: 민감정보·비밀·원본 비공개, 심리/임상/검사 자료 제외, 외부 전송 전 승인, 정제본만 Vercel, `gitleaks`/`trufflehog`+수동, 100% 보장 못 함, 신고. 
- **`CONTRIBUTING.md`**: 이슈→브랜치→PR, `AGENTS.md` 준수, 원본 불변·사실/추론/승인 분리·모델 승인·변경기록(원본 볼트), 민감정보·비밀 금지, 정직·과장 금지. 
