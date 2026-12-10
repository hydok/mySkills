# mySkills

직접 만들고 다듬은 [Claude Code](https://claude.com/claude-code) 스킬 보관함입니다.

## 스킬 목록

| 스킬 | 설명 |
|---|---|
| [pr-review-process](pr-review-process/) | 저장소에 위험도 기반 PR 리뷰 자동화를 설치합니다. PR마다 Risk Score를 매겨 `risk:low/medium/high` 라벨을 붙이고, 낮은 위험은 자동 머지, 높은 위험은 시니어 리뷰로 보냅니다. 머지된 PR의 사람 리뷰는 `REVIEW.md`에 규칙으로 쌓입니다. |

## 사용법

### 설치

[skills CLI](https://github.com/vercel-labs/skills)로 설치합니다. Node.js 22.20 이상이 필요합니다.

```bash
npx skills add hydok/mySkills --skill pr-review-process -a claude-code -g
```

| 옵션 | 의미 |
|---|---|
| `--skill <이름>` | 설치할 스킬. 빼면 목록에서 고릅니다 |
| `-a claude-code` | Claude Code용으로 설치 |
| `-g` | 모든 프로젝트에서 사용 (`~/.claude/skills/`). 빼면 현재 프로젝트에만 설치 |

설치한 뒤 Claude Code에서 스킬 설명에 맞는 요청을 하면 자동으로 사용됩니다.

> 이 레포에 PR 리뷰 프로세스 셋업해줘

| 작업 | 명령 |
|---|---|
| 스킬 목록 보기 | `npx skills add hydok/mySkills --list` |
| 최신 버전으로 갱신 | `npx skills update pr-review-process -g` |
| 삭제 | `npx skills remove pr-review-process -g` |

### 스킬을 직접 고치면서 쓰기

`npx`로 설치하면 복사본이 생기므로, 저장소를 고쳐도 바로 반영되지 않습니다. 직접 수정하면서 쓰려면 clone한 뒤 심볼릭 링크를 겁니다.

```bash
git clone https://github.com/hydok/mySkills.git && cd mySkills
mkdir -p ~/.claude/skills
ln -s "$PWD/pr-review-process" ~/.claude/skills/pr-review-process
```

각 스킬의 자세한 동작과 설정은 스킬 폴더의 `README.md`를 참고하세요.

## 스킬 구조

```
<skill-name>/
├── SKILL.md       # 필수: frontmatter(name, description) + Claude가 따를 지침
├── README.md      # 사람을 위한 설명
├── scripts/       # 선택: 스킬이 사용하는 스크립트
└── templates/     # 선택: 복사해서 쓰는 템플릿 파일
```
