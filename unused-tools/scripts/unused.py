#!/usr/bin/env python3
"""이 프로젝트에서 쓰지 않은 MCP 서버를 세션 기록으로 찾고, 서버별 컨텍스트 크기를 /context 기록에서 정확히 더한다.

서버별 호출 수 · 컨텍스트에 올라간 토큰 · 지연 로드 도구 수 · 이 프로젝트에서 꺼짐 여부를 표로 보여 준다.
설정 파일은 읽기만 한다. 끄기는 사용자가 /mcp에서 한다 (Claude Code가 ~/.claude.json에 프로젝트별로 기록).

표준 라이브러리만 쓴다. 네트워크와 LLM 호출은 없다.
"""
import argparse
import json
import os
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
CONNECTOR_NAME_RE = re.compile(r'## ([0-9a-f-]{36})\\n(?:\\n)?This connector is named \\"([^"\\]+)\\"')


def claude_dir():
    return Path(os.environ.get("CLAUDE_CONFIG_DIR", Path.home() / ".claude"))


def claude_json():
    # CLAUDE_CONFIG_DIR가 있으면 그 안의 .claude.json, 없으면 ~/.claude.json
    if os.environ.get("CLAUDE_CONFIG_DIR"):
        return claude_dir() / ".claude.json"
    return Path.home() / ".claude.json"


def sessions_dir_for(project):
    return claude_dir() / "projects" / re.sub(r"[^A-Za-z0-9]", "-", str(project))


def server_of(tool_name):
    """mcp__<server>__<tool> → server. 서버 이름에 __가 들어갈 수 있어 마지막 __ 앞까지."""
    if not tool_name.startswith("mcp__"):
        return None
    rest = tool_name[5:]
    i = rest.rfind("__")
    return rest[:i] if i > 0 else rest


def normalize(name):
    """설정 파일의 서버 이름 → 도구 이름에 쓰이는 형태 (영숫자·_·- 외는 _)."""
    return re.sub(r"[^A-Za-z0-9_-]", "_", name)


# ---------- 기록 읽기 ----------

def scan_logs(sdir):
    """(서버별 호출 수, 서버별 마지막 사용일, 최신 /context 스냅샷, 그 시점 지연 로드 이름, 커넥터 이름, 상태,
    가장 최근 세션의 마지막 지연 로드 이름)."""
    calls, last_used = Counter(), {}
    snapshot, snap_ts, snap_deferred, snap_file = None, "", set(), None
    names, status = {}, {"needs_auth": set(), "failed": set()}
    files = sorted(sdir.glob("*.jsonl"), key=lambda p: p.stat().st_mtime)
    sub = sorted(sdir.glob("*/subagents/*.jsonl"))
    latest_deferred = set()
    for f in files + sub:
        deferred = set()
        with open(f, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if "This connector is named" in line:
                    for uid, nm in CONNECTOR_NAME_RE.findall(line):
                        names[uid] = nm
                if '"mcp__' not in line and '"deferred_tools_delta"' not in line and '"contextUsage"' not in line:
                    continue
                try:
                    r = json.loads(line)
                except json.JSONDecodeError:
                    continue
                t = r.get("type")
                if t == "assistant":
                    content = (r.get("message") or {}).get("content")
                    for b in content if isinstance(content, list) else []:
                        if b.get("type") == "tool_use":
                            s = server_of(b.get("name", ""))
                            if s:
                                calls[s] += 1
                                ts = r.get("timestamp", "")
                                if ts > last_used.get(s, ""):
                                    last_used[s] = ts
                elif t == "attachment":
                    a = r.get("attachment") or {}
                    if a.get("type") == "deferred_tools_delta":
                        deferred |= set(a.get("addedNames") or [])
                        deferred -= set(a.get("removedNames") or [])
                        if a.get("needsAuthMcpServers") is not None:
                            status["needs_auth"] = set(a["needsAuthMcpServers"])
                        if a.get("failedMcpServers") is not None:
                            status["failed"] = {x.get("name") for x in a["failedMcpServers"]}
                elif t == "system" and r.get("subtype") == "local_command" and r.get("contextUsage"):
                    cu = r["contextUsage"]
                    if isinstance(cu, str):
                        try:
                            cu = json.loads(cu)
                        except json.JSONDecodeError:
                            continue
                    ts = r.get("timestamp", "")
                    if ts >= snap_ts:
                        snapshot, snap_ts, snap_deferred, snap_file = cu, ts, set(deferred), f.name
        if files and f == files[-1]:
            latest_deferred = set(deferred)
    return calls, last_used, snapshot, snap_ts, snap_deferred, snap_file, names, status, latest_deferred


# ---------- 설정 읽기 ----------

def load_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def project_entry(cj, root):
    """~/.claude.json projects에서 이 프로젝트 항목. 심볼릭 링크(/var → /private/var)도 같은 경로로 본다."""
    target = Path(root).resolve()
    for key, val in (cj.get("projects") or {}).items():
        if Path(key).resolve() == target:
            return val or {}
    return {}


def disabled_servers(root):
    """/mcp에서 이 프로젝트에 대해 끈 서버 이름 (~/.claude.json projects[<경로>].disabledMcpServers)."""
    return set(project_entry(load_json(claude_json()), root).get("disabledMcpServers") or [])


def configured_servers(root):
    """설정 파일에 있는 MCP 서버 → 종류. 키는 도구 이름 형태로 정규화."""
    cj = load_json(claude_json())
    kinds = {}
    for name in (cj.get("mcpServers") or {}):
        kinds[normalize(name)] = ("user", name)
    for name in (project_entry(cj, root).get("mcpServers") or {}):
        kinds[normalize(name)] = ("local", name)
    for name in (load_json(root / ".mcp.json").get("mcpServers") or {}):
        kinds[normalize(name)] = ("project", name)
    return kinds


def kind_of(server, kinds):
    if server in kinds:
        return kinds[server][0]
    if server.startswith("plugin_"):
        return "plugin"
    if UUID_RE.match(server):
        return "connector"
    return "app"


KIND_LABEL = {
    "user": "사용자 MCP",
    "local": "이 프로젝트 전용 MCP",
    "project": ".mcp.json MCP",
    "plugin": "플러그인 MCP",
    "connector": "claude.ai 커넥터",
    "app": "앱·기타 제공",
}


# ---------- scan ----------

def build(root, sdir):
    calls, last_used, snap, snap_ts, deferred, snap_file, names, status, latest_deferred = scan_logs(sdir)
    kinds = configured_servers(root)
    off = {normalize(x) for x in disabled_servers(root)}
    rows = defaultdict(lambda: {"loaded_tokens": 0, "loaded_tools": 0, "deferred_tools": 0, "deferred_def_tokens": 0})
    if snap:
        for t in snap.get("mcp_tools") or []:
            s = server_of(t.get("name", "")) or t.get("server_name")
            r = rows[s]
            if t.get("name") in deferred:
                r["deferred_tools"] += 1
                r["deferred_def_tokens"] += t.get("tokens", 0) or 0
            else:
                r["loaded_tools"] += 1
                r["loaded_tokens"] += t.get("tokens", 0) or 0
    else:  # /context 기록이 없으면 지연 로드 도구 수만 가장 최근 세션 기록에서 센다
        for n in latest_deferred:
            if server_of(n):  # 지연 목록에는 CronCreate 같은 기본 도구도 있다
                rows[server_of(n)]["deferred_tools"] += 1
    for s in list(calls) + [k for k in kinds]:
        rows[s]  # 기록이나 설정에만 있는 서버도 표에 넣는다
    out = []
    for s, r in rows.items():
        k = kind_of(s, kinds)
        st = []
        raw = kinds.get(s, (None, s))[1]
        if raw in status["failed"] or s in status["failed"]:
            st.append("연결 실패")
        if s in off or (names.get(s) and normalize("claude.ai " + names[s]) in off):
            st.append("이 프로젝트에서 꺼짐")
        out.append({
            "server": s,
            "name": names.get(s, ""),
            "kind": k,
            "calls": calls.get(s, 0),
            "last_used": last_used.get(s, "")[:10],
            "status": ", ".join(st),
            **r,
        })
    out.sort(key=lambda x: (x["calls"] > 0, -x["loaded_tokens"], -x["deferred_tools"], x["server"]))
    cats = {c["name"]: c["tokens"] for c in (snap or {}).get("categories", [])}
    return {
        "project": str(root),
        "sessions_dir": str(sdir),
        "snapshot": {"time": snap_ts, "file": snap_file, "categories": cats} if snap else None,
        "needs_auth": sorted(status["needs_auth"]),
        "servers": out,
    }


def fmt(n):
    return f"{n:,}"


def print_report(d):
    snap = d["snapshot"]
    print(f"프로젝트: {d['project']}")
    print(f"기록: {d['sessions_dir']}")
    if snap:
        c = snap["categories"]
        print(f"/context 기준: {snap['time'][:16].replace('T', ' ')} UTC ({snap['file']})"
              f" · MCP tools {fmt(c.get('MCP tools', 0))} · MCP tools (deferred) {fmt(c.get('MCP tools (deferred)', 0))}"
              f" · MCP server instructions {fmt(c.get('MCP server instructions', 0))}")
    else:
        print("/context 기록 없음: 이 프로젝트에서 /context를 한 번 실행한 뒤 다시 돌리면 토큰 칸이 채워진다.")
    print()
    print("| 서버 | 종류 | 이 프로젝트 호출 | 마지막 사용 | 컨텍스트에 올라간 도구 | 지연 로드 도구 | 상태 |")
    print("|---|---|--:|---|--:|--:|---|")
    for s in d["servers"]:
        label = s["server"] + (f" ({s['name']})" if s["name"] else "")
        loaded = f"{fmt(s['loaded_tokens'])} 토큰 ({s['loaded_tools']}개)" if s["loaded_tools"] else "0"
        print(f"| {label} | {KIND_LABEL[s['kind']]} | {fmt(s['calls'])} | {s['last_used'] or '-'} | {loaded}"
              f" | {s['deferred_tools']}개 | {s['status'] or '-'} |")
    unused = [s for s in d["servers"] if s["calls"] == 0]
    print()
    if snap:
        tok = sum(s["loaded_tokens"] for s in unused)
        dfr = sum(s["deferred_tools"] for s in unused)
        print(f"호출 0회 서버 {len(unused)}개: 컨텍스트에 올라간 도구 {fmt(tok)} 토큰, 지연 로드 도구 이름 {dfr}개.")
        print("  - 올라간 도구 토큰은 끄면 매 호출에서 빠지는 양이다 (/context 값 그대로).")
        print("  - 지연 로드 도구는 정의가 컨텍스트에 없고 이름만 목록에 들어간다. 이름 목록의 토큰 수는 기록에 없다.")
        print("  - MCP server instructions는 서버별로 나뉘어 기록되지 않는다.")
        gap = snap["categories"].get("MCP tools", 0) - sum(s["loaded_tokens"] for s in d["servers"])
        if gap:
            print(f"  - 서버별 합과 /context MCP tools의 차이 {fmt(gap)} 토큰: 기록에서 지연 로드로 남아 있지만"
                  " 실제로는 올라간 도구(ToolSearch로 불러온 도구 등)다. 어느 서버인지 기록으로는 나눌 수 없다.")
    else:
        print(f"호출 0회 서버 {len(unused)}개.")
    if d["needs_auth"]:
        print(f"인증이 필요해 도구가 없는 서버: {', '.join(d['needs_auth'])}")


def cmd_scan(args):
    root = Path(args.project).resolve()
    if args.sessions_dir:
        sdir = Path(args.sessions_dir)
    else:  # Claude Code는 실행한 경로 그대로 폴더 이름을 만든다. 링크를 푼 경로도 시도
        sdir = next((p for p in (sessions_dir_for(Path(args.project).absolute()), sessions_dir_for(root))
                     if p.is_dir()), sessions_dir_for(root))
    if not sdir.is_dir() or not any(sdir.glob("*.jsonl")):
        print(f"[error] 세션 기록이 없다: {sdir}")
        return 2
    d = build(root, sdir)
    if args.json:
        Path(args.json).write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")
    print_report(d)
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--project", default=".")
    ap.add_argument("--sessions-dir", help="세션 기록 폴더 (기본: ~/.claude/projects/<프로젝트>)")
    ap.add_argument("--json", help="결과를 JSON으로도 저장할 경로")
    return cmd_scan(ap.parse_args())


if __name__ == "__main__":
    sys.exit(main())
