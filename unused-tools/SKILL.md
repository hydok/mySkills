---
name: unused-tools
description: 이 프로젝트의 Claude Code 세션 기록으로 켜져 있지만 한 번도 쓰지 않은 MCP 서버(사용자 MCP, 플러그인 MCP, claude.ai 커넥터, 앱 제공 서버)를 찾고, /context 기록에서 서버별로 컨텍스트에 올라간 토큰을 정확히 더해 보여 준 뒤, 사용자가 고른 서버를 이 프로젝트의 .claude/settings.local.json 차단 규칙으로 끄는 스킬. '안 쓰는 MCP 찾아줘', '쓰지 않는 도구 정리', 'MCP 컨텍스트 줄이기', '이 프로젝트에서 MCP 끄기', 'unused mcp', 'unused tools'.
---

# Unused Tools

`<스킬>`은 이 `SKILL.md`가 있는 폴더다. 세션 기록(`~/.claude/projects/<프로젝트>/`)과 `~/.claude.json`, `.mcp.json`은 읽기만 한다. 쓰는 파일은 사용자가 승인한 뒤의 `.claude/settings.local.json` 하나다.

## 순서

1. **센다.**
   ```bash
   python3 -I <스킬>/scripts/unused.py --project .
   ```
   - 종료 코드 2(`[error] 세션 기록이 없다`)면 그대로 알리고 끝낸다.
   - `/context 기록 없음`이 나오면: 사용자에게 `/context`를 한 번 실행해 달라고 하고, 실행했다고 하면 다시 돌린다. `/context` 출력은 세션 기록에 숫자로 남는다.
2. **답한다.** 숫자는 출력에서만 옮긴다. 순서:
   1. `/context 기준` 줄의 시각 (그 뒤에 설정을 바꿨으면 숫자가 다를 수 있다)
   2. **호출 0회 + 컨텍스트에 올라간 도구 토큰 > 0** 서버: 끄면 매 API 호출에서 그 토큰이 빠진다. 큰 순서로.
   3. **호출 0회 + 지연 로드만** 서버: 도구 정의는 컨텍스트에 없고 이름만 목록에 들어간다. 절감이 작다고 그대로 말한다.
   4. 연결 실패·인증 필요 서버
3. **사용자가 고른 서버만 끈다.** 끌 서버 목록과 넣을 줄을 보여 주고, 사용자가 승인하면 쓴다.
   - 프로젝트의 `.claude/settings.local.json`의 `permissions.deny`에 서버마다 `mcp__<서버>__*`를 더한다. 파일이 있으면 읽고 기존 내용은 그대로 둔 채 줄만 더한다.
   - 이 프로젝트에만 적용되고, 저장하는 즉시 지금 세션에서도 그 도구들이 빠진다.
   - git 저장소이고 `.gitignore`가 이 파일을 무시하지 않으면, `.gitignore`에 넣을지 같이 묻는다.
   - 되돌리기: 그 줄을 지운다.
4. **확인한다.** 사용자에게 `/context`를 실행해 달라고 한 뒤 1단계 명령을 다시 돌려, `/context 기준` 줄의 `MCP tools`가 전보다 줄었는지 숫자로 보여 준다.
5. **끄지 말라고 권할 것.** 호출이 0회여도 아래는 그대로 둔다고 말한다.
   - `ccd_turn`, `ccd_session` 등 데스크톱 앱이 작업 목록·세션 기능에 쓰는 서버
   - 지연 로드 도구만 있는 서버: 꺼도 줄어드는 양이 작다

## 규칙

- `~/.claude.json`은 고치지 않는다. 실행 중인 Claude Code가 계속 다시 써서 덮어쓰일 수 있다.
- 사용자가 승인하지 않은 서버는 차단하지 않는다.
- "호출 0회"는 이 프로젝트의 남아 있는 기록 안에서다. Claude Code는 기본 30일 뒤 기록을 지운다. 다른 프로젝트에서 쓰는 서버도 여기서는 0회로 나오는 게 정상이다.
- 지연 로드 도구의 이름 목록 토큰 수, 서버별 MCP server instructions 크기는 기록에 없다. 어림해서 말하지 않는다.
- 이 스킬을 고친 뒤에는 `python3 -I <스킬>/tests/test_unused.py`를 돌린다.

## 숫자를 세는 방법

| 값 | 방법 |
|---|---|
| 이 프로젝트 호출 | 세션·하위 에이전트 기록의 `tool_use` 이름 `mcp__<서버>__<도구>`를 서버별로 센다 |
| 컨텍스트에 올라간 도구 | 가장 최근 `/context` 기록(`contextUsage.mcp_tools`)의 도구별 토큰 중, 그 시점 지연 로드 목록에 없는 것의 합. 전체 합이 `/context`의 `MCP tools`와 같다 |
| 지연 로드 도구 | 그 시점 `deferred_tools_delta` 기록의 추가 − 제거 목록에 있는 도구 수. `/context` 기록이 없으면 가장 최근 세션의 목록 |
| 종류 | `~/.claude.json` `mcpServers` → 사용자, `projects[경로].mcpServers` → 이 프로젝트 전용, `.mcp.json` → `.mcp.json`, `plugin_` → 플러그인, UUID → claude.ai 커넥터, 나머지 → 앱·기타 |
| 꺼짐 | `~/.claude.json` `projects[경로].disabledMcpServers` (`/mcp`로 끈 경우) |
| 차이 | `/context`의 `MCP tools` − 서버별 합. ToolSearch로 불러온 도구처럼 기록상 지연 로드로 남은 도구 몫이다 |
| 커넥터 이름 | 기록에 남은 서버 안내문 `This connector is named "…"` |

## 한계

- 세션 기록 형식은 공개 규격이 아니다. Claude Code가 바뀌면 일부 값이 빠질 수 있다.
