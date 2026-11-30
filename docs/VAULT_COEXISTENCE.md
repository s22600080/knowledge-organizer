# Digital Self(OpenCode) 와 Knowledge Organizer 를 같은 Vault 에서 쓰기

두 시스템은 **서로 다른 일**을 합니다. Digital Self 는 OpenCode 가 `Digital Self/` 폴더 안에서 개인 모델을 만들고, Organizer 는 웹 화면에서
승인한 새 노트를 Vault 의 **그 밖의** 폴더에 만듭니다. 충돌 지점과 이 프로젝트가 취한 조치입니다.

| 충돌 지점 | 위험 | 조치 (코드로 강제 / 사용자 설정) |
| --- | --- | --- |
| Frontmatter 키 | 둘 다 `id`, `type`, `status`, `created_at` 를 씀. Digital Self 의 `status`(`AI Inferred` 등)는 Organizer 와 의미가 다름 | Organizer 노트는 `title`, `ko_id`, `ko_source`, `ko_created_at`, `ko_origin`, `tags: [ko/ai-draft]` 만 사용. 스캐너는 `ko_id` 만 읽음. (테스트: `test_coexistence`) |
| Organizer 가 Digital Self 를 읽음/인덱싱 | 개인 모델이 외부 LLM 으로 나갈 수 있음 | `Digital Self` 는 **BLOCKED**: 스캔에서 제외(인덱스에 없음), CREATE 대상 차단(대소문자 변형 포함), LLM 입력(폴더 후보·유사 문서)에서 제외. UI 의 `ai_excluded` 플래그에 의존하지 않음 |
| Organizer 가 Digital Self 안에 씀 | OpenCode 의 "기존 파일 수정 금지" 규칙 위반 | 승인 단계와 저장 단계 모두에서 `PATH_BLOCKED`. 생성은 항상 "없는 경로에 새 파일"이라 기존 파일을 바꾸지 않음 |
| OpenCode 가 Organizer 노트를 수정 | 해시·인덱스 불일치 | 아래 AGENTS.md 규칙 |
| 코드/DB 가 Vault 안에 있음 | Obsidian 이 코드·README 를 노트로 취급, 스캐너가 DB 폴더를 봄 | **Organizer 폴더는 Vault 밖에 두세요.** 안에 있으면 절대경로로 스캔에서 제외하고 화면에 경고. 데이터 위치는 `KO_HOME` 으로 지정 |
| 일반 이름 폴더 제외 | 이전 코드는 `Obsidian` 이라는 이름의 폴더를 어느 깊이에서든 제외해 사용자 노트가 사라질 수 있었음 | 제외 이름은 `.obsidian`, `.trash`, `.git`, `__pycache__`, `node_modules`(정확한 이름)뿐 |
| 태그 | Digital Self 는 `digital-self`, `personal-model` | Organizer 는 `ko/` 계층 태그만 |

## OpenCode 쪽 AGENTS.md 에 넣을 문구
`6-3. 원본 보호` 아래에 추가하세요.

> **외부 시스템 노트 보호:** Frontmatter 에 `ko_id` 키가 있는 노트는 Knowledge Organizer 가 관리한다. 읽기만 하고 수정·이동·삭제하지 않는다.
> 개인 모델의 근거로 쓰려면 `0-원본데이터-Raw-Data/` 아래로 **복사**한 뒤 복사본을 사용한다.

반대 방향(Organizer → Digital Self)은 코드가 막으므로 별도 문구가 필요 없습니다.

## 마스터 프롬프트에서 발견한 문제 (OpenCode 에 넣기 전에 고치길 권장)
1. **7장 YAML 예시 코드블록이 깨져 있음.** 예시는 ```` ```yaml ```` 로 열고 frontmatter 만 닫은 뒤, 본문 템플릿에 해당하는 부분이 코드블록 밖에 있고 끝에 닫는 ```` ``` ```` 가 하나 더 남아 있습니다. 템플릿 전체를 하나의 ```` ````markdown ```` (백틱 4개) 블록으로 감싸거나, frontmatter 와 본문 템플릿을 별도 블록으로 나누세요. 그렇지 않으면 이후 모든 장이 코드로 해석될 수 있습니다.
2. **Phase 정의가 두 곳에서 다름.** 4장은 Phase A~E(설계 문서 B-1~B-4 포함), 24장은 A~G(구조 생성 / 설계 문서 / 개인 모델 / 인지·시뮬레이션 / 무결성 / 데이터 안내). 하나로 통일하지 않으면 OpenCode 가 어느 쪽을 따를지 불확실합니다. 24장(A~G)을 기준으로 4장을 맞추는 것을 권장합니다.
3. **Organizer 노트와의 경계가 프롬프트에 없음** — 위 AGENTS.md 문구로 보완.

이 프롬프트의 내용(Digital Self 설계)에 대해서는 평가하지 않았습니다. 이 문서는 두 시스템의 충돌 방지만 다룹니다.
