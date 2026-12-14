---
name: pr-review-process
description: 저장소에 자율형 PR 리뷰 프로세스(GitHub Actions 워크플로우, 정적·AI 하이브리드 Risk Score 산정 스크립트, Auto-Merge 라우팅 게이트, REVIEW.md 및 learn.py 암묵지 학습 파이프라인, 배포 후 관제 스크립트)를 언어 무관 범용 구조로 설치·셋업하는 스킬. 사용자가 pr review process 구축, 레포지토리에 PR 리뷰 자동화 셋업, GitHub Actions 리뷰 파이프라인 설치, 또는 REVIEW.md / learn.py / Auto-Merge 설정 파일 생성을 요청할 때 사용한다.
---
# PR Review Process

저장소에 AI 에이전트 기반 코드 리뷰 프로세스(로컬 게이트, GitHub Actions 리뷰 및 Risk Score 라우팅, Auto-Merge, `REVIEW.md` 지속 학습, 배포 후 자가 복구)를 언어 무관 범용 구조로 즉시 설치하고 구성한다.

## When to Use

- 사용자가 새로운 레포지토리나 기존 프로젝트에 PR 리뷰 자동화 프로세스 전체를 셋업해 달라고 요청할 때
- GitHub Actions 기반 위험도 게이트(`risk-gated-merge.yml`), 리뷰 스크립트(`pr_reviewer.py`), 학습 스크립트(`learn.py`) 등 설치 파일 묶음을 생성할 때
- 팀의 코드 리뷰 프로세스(로컬 리뷰 → PR 리뷰 → 위험도 기반 머지 → 사후 학습) 표준 파이프라인을 프로젝트에 이식할 때

## Setup Workflow

사용자가 셋업을 요청하면 대상 프로젝트의 언어·디렉토리 구조를 파악한 뒤, 아래 5단계 구성 요소를 범용 구조로 생성하고 GitHub 저장소 설정 체크리스트를 안내한다.

### 1. 디렉토리 구조 생성

프로젝트 루트 기준으로 다음 파일 트리를 구성한다.

```text
project-root/
├── .github/
│   ├── workflows/
│   │   ├── risk-gated-merge.yml     # PR 이벤트 기반 위험도 평가, AI 리뷰, Auto-Merge 분기
│   │   ├── learn-review-rules.yml   # PR 머지 시 REVIEW.md 자동 학습 워크플로우
│   │   └── post-deploy-guard.yml    # 배포 후 관제 및 Rollback / Forward Fix 트리거 (선택)
│   ├── scripts/
│   │   ├── pr_reviewer.py           # 정적 Risk Score + LLM 리뷰 + 라벨/리뷰 이벤트 등록
│   │   ├── learn.py                 # risk:medium 이상 PR의 리뷰(사람·AI) 및 핫픽스 분석 후 REVIEW.md 갱신
│   │   └── post_deploy_guard.py     # 배포 후 에러 급증 감지 및 자동 롤백/패치 PR 생성 (선택)
│   ├── CODEOWNERS                   # 고위험 경로별 필수 시니어 리뷰어 지정
│   └── pull_request_template.md     # 변경 의도(Summary) 및 검증 커맨드(Test Plan) 양식
└── REVIEW.md                        # 팀 암묵지, 아키텍처 규칙, 장애 패턴 컨텍스트 문서
```

아래 파일은 이 스킬에 완성본이 있다. 새로 작성하지 말고 복사한 뒤 민감 경로(`SENSITIVE_PATHS`) 등 상수만 프로젝트에 맞게 조정한다.

| 스킬 내 파일 | 대상 프로젝트 위치 |
|---|---|
| `scripts/common.py`, `scripts/pr_reviewer.py`, `scripts/learn.py` | `.github/scripts/` |
| `templates/workflows/risk-gated-merge.yml`, `templates/workflows/learn-review-rules.yml` | `.github/workflows/` |

스크립트는 표준 라이브러리와 `gh` CLI만 사용하며, 필요한 환경변수는 각 파일 상단 docstring에 있다. 자동 머지와 봇 APPROVE는 저장소 변수 `PR_REVIEW_DRY_RUN`을 `false`로 설정해야 켜진다(기본 dry-run). 모델은 저장소 변수 `LLM_MODEL`로 바꿀 수 있다.

### 2. 범용 Risk Score 산정 및 라우팅 규칙 적용

언어에 종속되지 않도록 파일 경로 패턴, 변경 라인 수(`LOC`), 테스트 파일 동반 여부를 기준으로 1차 정적 점수를 산출하고 LLM이 정적 점수가 놓친 위험만큼 0~+20점을 더한다. LLM은 점수를 내리지 않는다(PR 본문·diff·`REVIEW.md` 문구로 자동 머지를 유도하지 못하게). AI 리뷰 설정이 없거나 실패하면 최소 31점(`risk:medium`)으로 올려 자동 머지하지 않는다.

- **민감 경로 (기본 70점 이상 강제 상향):** `auth/`, `payment/`, `billing/`, `security/`, `migrations/`, `infra/`, `.github/workflows/`
- **변경 규모:** 총 변경 라인 500줄 초과 또는 파일 15개 초과 시 `+30점` (150줄 초과 시 `+15점`). lock 파일·`project.pbxproj` 같은 생성 파일은 제외
- **테스트 누락:** 프로덕션 소스 파일(문서·설정·생성 파일 제외) 변경 대비 테스트 파일(테스트 폴더 또는 언어별 테스트 파일명 관례) 변경이 없으면 `+20점`
- **3-Tier 병합 라우팅:**
  - `risk:low` (0~30점): 봇 `APPROVE` 리뷰 등록 후 `gh pr merge --auto --squash --delete-branch` 실행
  - `risk:medium` (31~65점): `gh pr merge --disable-auto` 실행, AI 인라인 코멘트 수정 또는 1인 경량 확인 대기
  - `risk:high` (66~100점): `gh pr merge --disable-auto` 실행 및 `CODEOWNERS` 시니어 리뷰어 할당

### 3. 지속 학습 루프 (`REVIEW.md` & `learn.py`) 셋업

- `REVIEW.md` 초기 템플릿을 `아키텍처 및 설계 규칙`, `위험 경로 및 필수 테스트`, `과거 장애 및 주의 패턴` 3개 섹션으로 생성한다.
- `learn.py`는 `pull_request`의 `closed` 이벤트 중 `merged == true`인 경우에 실행된다. `risk:medium`/`risk:high` 라벨이 붙은 PR에서 사람 리뷰어 피드백, `pr_reviewer.py`의 마지막 AI 리뷰(요약과 인라인 지적), `hotfix`/`revert` 커밋을 모아 반복 가능한 규칙만 `REVIEW.md`의 섹션 끝에 덧붙인다. `risk:low` PR은 `hotfix`/`revert` 신호가 있을 때만 학습하고, 다른 봇의 코멘트는 제외한다.

### 4. GitHub 저장소 필수 수동 설정 안내

파일 생성 후 사용자가 GitHub 웹 UI에서 직접 활성화해야 할 항목을 반드시 함께 안내한다.

1. **Auto-merge 활성화:** `Settings > General > Pull Requests`에서 **Allow auto-merge** 체크
2. **Actions 쓰기 권한 부여:** `Settings > Actions > General > Workflow permissions`에서 **Read and write permissions** 선택, 봇 APPROVE를 쓰려면 **Allow GitHub Actions to create and approve pull requests**도 체크
3. **API 키 등록:** `Settings > Secrets and variables > Actions`에 LLM API 키(`OPENAI_API_KEY` 또는 `ANTHROPIC_API_KEY`) 등록. API 키가 없으면 `claude setup-token`으로 만든 Claude 구독 토큰을 `CLAUDE_CODE_OAUTH_TOKEN`으로 등록해도 된다 (스크립트가 `claude -p`를 도구 없이 호출). 내 PC에서 `PR_NUMBER=<번호> python3 .github/scripts/pr_reviewer.py`로 직접 실행하면 로그인된 Claude Code를 그대로 쓴다
4. **브랜치 보호 규칙:** `Settings > Rules > Rulesets`(또는 `Branches`)에서 필수 CI 상태 체크 통과 조건 등록

## Gotchas

- **드라이런(Dry-Run) 우선 권장:** 최초 설치 직후에는 `PR_REVIEW_DRY_RUN` 변수를 설정하지 않은 채(기본 dry-run) 두고, 1~2주간 라벨 분류 정확도를 검증한 뒤 자동 병합을 켜도록 유도한다.
- **커밋 추가(`synchronize`) 시 등급 상승 방어:** PR에 새 커밋이 푸시될 때마다 기존 `risk:*` 라벨을 제거하고 재평가하며, `risk:low`가 아닐 때는 반드시 `gh pr merge --disable-auto`를 실행해 예약된 자동 머지를 취소한다.
- **설치는 base 브랜치에 먼저:** `risk-gated-merge.yml`은 PR 조작을 막기 위해 base 브랜치의 스크립트와 `REVIEW.md`로 리뷰한다. 설치 파일이 base에 들어가기 전의 PR(설치 PR 자신 포함)에서는 스크립트가 없어 실패한다.
- **`GITHUB_TOKEN` 머지는 후속 워크플로우를 깨우지 않는다:** 봇이 자동 머지한 커밋은 `push` 기반 CI/배포와 `learn-review-rules.yml`을 트리거하지 않는다. 필요하면 GitHub App 토큰이나 PAT를 `GH_TOKEN`으로 쓴다.
- **보호된 base 브랜치:** `learn.py`는 base 브랜치에 직접 푸시한다. 브랜치 보호가 직접 푸시를 막으면 `github-actions`를 우회 대상에 추가하거나 학습 결과를 PR로 올리도록 바꾼다.
- **무한 루프 차단:** `learn.py`의 자동 커밋 메시지에는 `[skip ci]`를 포함하고, 워크플로우 트리거 조건에서 자동 생성 커밋/PR 접두사(`docs(review):`)를 제외한다.
