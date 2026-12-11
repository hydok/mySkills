# unused-tools

이 프로젝트에서 켜져 있지만 한 번도 쓰지 않은 MCP 서버를 세션 기록으로 찾고, 서버별로 컨텍스트를 얼마나 차지하는지 `/context` 기록에서 정확히 더해 보여 줍니다. 고른 서버는 이 프로젝트의 `.claude/settings.local.json` 차단 규칙으로 끕니다.

- **호출 수:** 이 프로젝트 세션과 하위 에이전트 기록에서 서버별로 셉니다
- **컨텍스트 크기:** 가장 최근 `/context` 기록의 도구별 토큰을 "컨텍스트에 올라간 것"과 "지연 로드"로 나눠 더합니다. 합계가 `/context`의 `MCP tools`와 다르면 그 차이를 따로 보여 줍니다
- **종류:** 사용자 MCP, 플러그인 MCP, claude.ai 커넥터(이름 포함), 앱 제공 서버로 나눕니다
- **끄기:** 승인한 서버만 `.claude/settings.local.json`의 `permissions.deny`에 넣습니다. 이 프로젝트에만 적용됩니다

## 설치

```bash
npx skills add hydok/mySkills --skill unused-tools -a claude-code -g
```

## 사용

```
> 이 프로젝트에서 안 쓰는 MCP 찾아줘
```

`/context 기록 없음`이 나오면 `/context`를 한 번 실행한 뒤 다시 요청합니다. 스크립트만 쓸 수도 있습니다.

```bash
python3 -I scripts/unused.py --project .
python3 -I scripts/unused.py --project . --json unused.json   # JSON도 저장
```

## 출력 예 (이 저장소)

```
/context 기준: 2026-12-11 02:08 UTC · MCP tools 26,166 · MCP tools (deferred) 281,349

| 서버 | 종류 | 이 프로젝트 호출 | 마지막 사용 | 컨텍스트에 올라간 도구 | 지연 로드 도구 | 상태 |
| claude-artifacts | 앱·기타 제공 | 0 | - | 6,827 토큰 (7개) | 34개 | - |
| Claude_Code_iOS_Simulator | 앱·기타 제공 | 0 | - | 3,968 토큰 (1개) | 1개 | - |
| rea | 사용자 MCP | 0 | - | 0 | 229개 | - |
| 965d19fc-… (Gmail) | claude.ai 커넥터 | 0 | - | 0 | 31개 | - |
| Claude_Browser | 앱·기타 제공 | 15 | 2026-12-10 | 8,415 토큰 (20개) | 0개 | - |

호출 0회 서버 27개: 컨텍스트에 올라간 도구 14,781 토큰, 지연 로드 도구 이름 514개.
```

읽는 법:

| 칸 | 뜻 |
|---|---|
| 컨텍스트에 올라간 도구 | 매 API 호출에 실리는 도구 정의. 끄면 이만큼 줄어듭니다 |
| 지연 로드 도구 | 정의는 컨텍스트에 없고 이름만 목록에 들어갑니다. 도구가 많아도 절감은 작습니다 |

## 끄는 방법

이 프로젝트의 `.claude/settings.local.json`에 서버마다 차단 규칙을 넣습니다. 스킬이 승인을 받은 뒤 씁니다.

```json
{
  "permissions": {
    "deny": ["mcp__claude-artifacts__*", "mcp__Claude_Code_iOS_Simulator__*", "mcp__visualize__*"]
  }
}
```

저장하는 즉시 지금 세션에서도 그 도구가 빠집니다. 되돌리려면 줄을 지웁니다.

이 저장소에서 실제로 적용한 결과 (`/context` 전후):

| | 전 | 후 |
|---|--:|--:|
| MCP tools (매 호출) | 26,166 | 13,900 |

데스크톱 앱이 쓰는 `ccd_turn`, `ccd_session` 같은 서버는 호출이 0회여도 끄지 마세요.

## 파일

```
unused-tools/
├── SKILL.md
├── README.md
├── scripts/
│   └── unused.py        # 기록·설정 읽기 → 표
└── tests/
    └── test_unused.py   # 가짜 기록·설정으로 31개 검증
```
