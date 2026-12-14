# pr-review-process

저장소에 **위험도 기반 PR 리뷰 자동화**를 설치하는 Claude Code 스킬입니다.

PR마다 위험 점수를 매겨 `risk:low / medium / high` 라벨을 붙이고, 낮은 위험은 자동 머지, 높은 위험은 시니어 리뷰로 보냅니다. 머지된 PR의 사람 리뷰는 `REVIEW.md`에 규칙으로 쌓여 다음 AI 리뷰에 반영됩니다.

- 언어 무관: 파일 경로·변경 라인 수·테스트 동반 여부만으로 1차 판단
- 의존성 없음: Python 표준 라이브러리 + `gh` CLI
- LLM: Claude API, OpenAI API, 또는 API 키 없이 **Claude Code 구독** (`claude` CLI). 모두 없으면 AI 리뷰 없이 최소 `risk:medium` (자동 머지 안 함)
- 안전한 기본값: 설치 직후에는 dry-run (자동 머지 꺼짐)

---

## 동작 흐름

```
PR 열림/커밋 추가 ──► risk-gated-merge ──► 점수 → 라벨 → 리뷰 → 머지 여부
                                                       │
PR 머지됨 ─────────► learn-review-rules ──► REVIEW.md에 규칙 추가
                                                       │
           다음 PR 리뷰 때 AI가 이 규칙을 참고 ◄────────┘
```

### 1. 위험 점수 산정 (`pr_reviewer.py`)

| 조건 | 점수 |
|---|---|
| 변경 150줄 초과 | +15 |
| 변경 500줄 초과 또는 파일 15개 초과 | +30 (+15 대신) |
| 소스 변경에 테스트 파일 변경 없음 | +20 |
| 민감 경로 (`auth/`, `payment/`, `billing/`, `security/`, `migrations/`, `infra/`, `.github/workflows/`) | 최소 70점 |
| AI 문맥 보정 (diff + `REVIEW.md` 기반) | 0~+20 (올리기만 함) |
| AI 리뷰 설정 없음 또는 실패 | 최소 31점 (`risk:medium`) |

파일 분류 기준:

- **테스트 파일:** `tests/`·`spec/`·`__tests__/` 폴더 안의 파일, 또는 이름이 언어별 관례를 따르는 파일 (`test_x.py`, `x_test.go`, `x.spec.ts`, `FooTest.java`, `FooTests.swift`, `user_spec.rb`). `latest.py`처럼 단어 안에 test가 들어간 파일은 테스트가 아닙니다.
- **생성 파일 (줄 수·파일 수에서 제외):** lock 파일(`package-lock.json`, `*.lock`, `go.sum` 등), `project.pbxproj`, `*.snap`, `*.min.js`, `*.map`
- **소스가 아닌 파일 (테스트 누락 판정에서 제외):** 문서·이미지, 설정 파일(`.json`, `.yml`, `.toml`, `.xml` 등), `Dockerfile`, `Makefile`, 점(.)으로 시작하는 파일

AI 보정이 점수를 내리지 못하게 한 이유: PR 본문·diff·`REVIEW.md`의 문구로 점수를 낮춰 자동 머지를 유도할 수 없게 하기 위함입니다. 그래서 `REVIEW.md`에는 출처를 가리지 않고 다양한 규칙을 쌓아도 리뷰가 더 엄격해질 뿐입니다.

언어별 한계: Rust처럼 테스트를 소스 파일 안에 함께 쓰는 경우는 파일 이름으로 구분할 수 없어 "테스트 누락"으로 판정될 수 있습니다. AI 보정은 점수를 올리기만 하므로 이 +20은 상쇄되지 않습니다.

### 2. 등급별 라우팅

| 등급 | 점수 | 봇 리뷰 | 머지 |
|---|---|---|---|
| `risk:low` | 0~30 | APPROVE | `gh pr merge --auto --squash --delete-branch` |
| `risk:medium` | 31~65 | COMMENT | 자동 머지 취소, 사람 확인 대기 |
| `risk:high` | 66~100 | COMMENT | 자동 머지 취소, CODEOWNERS 리뷰 필요 |

새 커밋이 푸시되면 기존 `risk:*` 라벨을 지우고 다시 평가합니다. 등급이 올라가면 예약된 자동 머지를 즉시 취소합니다.

### 3. 리뷰 규칙 학습 (`learn.py`)

`risk:medium` 이상으로 머지된 PR에서 사람 리뷰어의 코멘트, AI 리뷰(마지막 리뷰의 요약과 인라인 지적), `hotfix`/`revert` 커밋을 모아, 다른 PR에도 적용할 수 있는 규칙만 `REVIEW.md`의 해당 섹션에 한 줄씩 추가합니다. `risk:low` PR은 `hotfix`/`revert` 신호가 있을 때만 학습합니다.

```markdown
## 과거 장애 및 주의 패턴
- 결제 금액 계산에 float를 쓰지 말고 Decimal을 쓴다 (#142)
```

다른 봇의 코멘트는 제외하고, 학습할 내용이 없으면 아무것도 커밋하지 않습니다.

---

## 파일 구성

```
pr-review-process/
├── SKILL.md                         # Claude가 읽는 설치 지침
├── README.md
├── scripts/                         → 대상 레포 .github/scripts/
│   ├── common.py                    # gh CLI · LLM 호출 공통 함수
│   ├── pr_reviewer.py               # 위험 점수 · AI 리뷰 · 라벨 · 머지 라우팅
│   └── learn.py                     # REVIEW.md 규칙 학습 · 커밋
└── templates/workflows/             → 대상 레포 .github/workflows/
    ├── risk-gated-merge.yml         # PR 열림/커밋 추가 시 실행
    └── learn-review-rules.yml       # PR 머지 시 실행
```

`REVIEW.md`, `CODEOWNERS`, `pull_request_template.md`는 대상 프로젝트에 맞춰 설치 시 새로 생성합니다.

---

## 설치

### 스킬로 설치 (권장)

1. 스킬을 설치합니다 (Node.js 22.20 이상).
   ```bash
   npx skills add hydok/mySkills --skill pr-review-process -a claude-code -g
   ```
   스킬을 직접 고치면서 쓰는 방법은 [저장소 README](../README.md#스킬을-직접-고치면서-쓰기)를 참고하세요.
2. 대상 저장소에서 Claude Code에게 요청합니다.
   > 이 레포에 PR 리뷰 프로세스 셋업해줘

### 수동 설치

```bash
mkdir -p .github/scripts .github/workflows
cp pr-review-process/scripts/*.py .github/scripts/
cp pr-review-process/templates/workflows/*.yml .github/workflows/
```

그다음 `pr_reviewer.py`의 `SENSITIVE_PATHS`를 프로젝트 폴더 구조에 맞게 수정하고, `REVIEW.md`를 아래 3개 섹션으로 만듭니다.

```markdown
# REVIEW.md

## 아키텍처 및 설계 규칙

## 위험 경로 및 필수 테스트

## 과거 장애 및 주의 패턴
```

> 설치 파일은 **base 브랜치(main)에 먼저** 들어가야 합니다. 리뷰 워크플로우는 PR 조작을 막기 위해 base 브랜치의 스크립트로 실행되므로, 설치 PR 자신의 리뷰는 실패합니다.

---

## GitHub 설정

| # | 위치 | 설정 |
|---|---|---|
| 1 | Settings › General › Pull Requests | **Allow auto-merge** 체크 |
| 2 | Settings › Actions › General › Workflow permissions | **Read and write permissions** 선택, **Allow GitHub Actions to create and approve pull requests** 체크 |
| 3 | Settings › Secrets and variables › Actions › Secrets | `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `CLAUDE_CODE_OAUTH_TOKEN` 중 하나 ([API 키 없이 쓰기](#api-키-없이-쓰기-claude-code-구독) 참고) |
| 4 | Settings › Rules › Rulesets (또는 Branches) | 필수 CI 상태 체크, Code Owners 리뷰 필수 |

### 저장소 변수 (Settings › Secrets and variables › Actions › Variables)

| 변수 | 기본값 | 설명 |
|---|---|---|
| `PR_REVIEW_DRY_RUN` | `true` | `false`로 바꾸면 자동 머지와 봇 APPROVE가 켜집니다 |
| `LLM_MODEL` | `claude-sonnet-5-5` | 사용할 모델. OpenAI 키를 쓰면 **필수** |

---

## API 키 없이 쓰기 (Claude Code 구독)

API 키가 없으면 스크립트는 `claude -p`(Claude Code CLI)로 리뷰합니다. 사용 순서: `ANTHROPIC_API_KEY` → `OPENAI_API_KEY` → `claude` CLI.

리뷰 대상 diff에 숨은 지시문이 실행되지 않도록, CLI는 **도구·MCP·스킬을 모두 끈 상태**로 임시 폴더에서 실행됩니다. 사용량은 본인 Claude 구독 한도에서 차감됩니다.

### A. 내 PC에서 직접 실행

Claude Code에 로그인되어 있으면 추가 설정이 필요 없습니다. 대상 저장소 루트에서 실행합니다.

```bash
PR_NUMBER=12 python3 .github/scripts/pr_reviewer.py
```

머지된 PR의 학습은 `learn.py`로 실행합니다. base 브랜치에 커밋·푸시하므로 base 브랜치를 체크아웃한 상태에서 실행하세요.

```bash
PR_NUMBER=12 python3 .github/scripts/learn.py
```

### B. GitHub Actions에서 자동 실행

1. 내 PC에서 장기 토큰을 만듭니다.
   ```bash
   claude setup-token
   ```
2. 출력된 토큰을 저장소 시크릿 `CLAUDE_CODE_OAUTH_TOKEN`에 등록합니다.

시크릿이 있으면 워크플로우가 Claude Code CLI를 설치해 사용하고, 없으면 설치 단계를 건너뜁니다.

---

## 도입 순서

1. **설치 직후 (1~2주):** dry-run 상태로 둡니다. 라벨과 COMMENT 리뷰만 달리므로 분류가 적절한지 확인합니다.
2. **분류가 믿을 만하면:** `PR_REVIEW_DRY_RUN=false`로 바꿔 `risk:low` 자동 머지를 켭니다.
3. **운영 중:** `REVIEW.md`에 쌓이는 규칙을 가끔 검토해 잘못된 규칙을 지웁니다.

---

## 주의사항

- **`GITHUB_TOKEN`으로 머지한 커밋은 다른 워크플로우를 실행하지 않습니다.** 봇이 자동 머지하면 main의 `push` 기반 CI/배포와 `learn-review-rules`가 돌지 않습니다. 필요하면 GitHub App 토큰이나 PAT를 `GH_TOKEN`으로 쓰세요.
- **보호된 main 브랜치:** `learn.py`는 main에 직접 푸시합니다. 브랜치 보호가 직접 푸시를 막으면 `github-actions`를 우회 대상에 추가해야 합니다.
- **포크 PR은 지원하지 않습니다:** 포크에서 온 PR은 시크릿에 접근할 수 없고 `GITHUB_TOKEN`도 읽기 전용이라, 라벨·리뷰 등록 단계에서 실패합니다. 같은 저장소의 브랜치에서 연 PR만 대상입니다.
- **무한 루프 방지:** 학습 커밋은 `docs(review): ... [skip ci]` 형식이며, `docs(review):`로 시작하는 PR은 학습 대상에서 제외됩니다.

---

## 미포함 항목

`SKILL.md`에 선택 항목으로 적힌 배포 후 관제(`post-deploy-guard.yml`, `post_deploy_guard.py`)는 아직 이 스킬에 완성본이 없습니다.
