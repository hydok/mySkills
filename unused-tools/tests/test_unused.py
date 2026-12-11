#!/usr/bin/env python3
"""가짜 세션 기록과 가짜 설정으로 unused.py의 숫자를 확인한다.

실행: python3 -I tests/test_unused.py
"""
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPT = HERE.parent / "scripts" / "unused.py"
sys.path.insert(0, str(SCRIPT.parent))
import unused  # noqa: E402

checks = 0


def eq(name, got, want):
    global checks
    checks += 1
    if got != want:
        print(f"FAIL {name}: got {got!r}, want {want!r}")
        sys.exit(1)


def use(name, ts):
    return {"type": "assistant", "timestamp": ts,
            "message": {"content": [{"type": "tool_use", "name": name, "input": {}}]}}


def delta(added, removed=(), failed=None):
    a = {"type": "deferred_tools_delta", "addedNames": list(added), "removedNames": list(removed)}
    if failed is not None:
        a["failedMcpServers"] = [{"name": n} for n in failed]
        a["needsAuthMcpServers"] = ["plugin:x:y"]
    return {"type": "attachment", "attachment": a}


def snapshot(ts, tools, mcp_loaded, mcp_deferred, as_string=False):
    cu = {"categories": [{"name": "MCP tools", "tokens": mcp_loaded},
                         {"name": "MCP tools (deferred)", "tokens": mcp_deferred}],
          "mcp_tools": [{"name": n, "server_name": n.split("__")[1], "tokens": t} for n, t in tools]}
    return {"type": "system", "subtype": "local_command", "timestamp": ts,
            "contextUsage": json.dumps(cu) if as_string else cu}


def write(path, records, mtime):
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [r if isinstance(r, str) else json.dumps(r) for r in records]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.utime(path, (mtime, mtime))


with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp)
    cfg = tmp / "cfg"
    root = tmp / "proj"
    root.mkdir()
    os.environ["CLAUDE_CONFIG_DIR"] = str(cfg)
    sd = unused.sessions_dir_for(root.resolve())
    t = time.time()

    # 설정: 사용자 MCP my.server(이 프로젝트에서 꺼짐), 프로젝트 전용 local1, .mcp.json의 shared
    cfg.mkdir()
    (cfg / ".claude.json").write_text(json.dumps({
        "mcpServers": {"my.server": {}},
        "projects": {str(root): {"mcpServers": {"local1": {}},
                                 "disabledMcpServers": ["my.server", "claude.ai Gmail"]}},
    }))
    (root / ".mcp.json").write_text(json.dumps({"mcpServers": {"shared": {}}}))

    uid = "965d19fc-726c-49ec-a603-d1142f7bdb18"
    # 오래된 세션: 오래된 스냅샷 (무시돼야 함)
    write(sd / "old.jsonl", [
        snapshot("2026-01-01T00:00:00Z", [("mcp__alpha__x", 999)], 999, 0),
        use("mcp__alpha__x", "2026-01-01T00:00:01Z"),
    ], t - 100)
    # 최근 세션
    write(sd / "cur.jsonl", [
        delta(["mcp__gamma__a", "mcp__gamma__b", f"mcp__{uid}__send"], failed=["local1"]),
        delta([], removed=["mcp__gamma__b"]),            # gamma__b는 다시 컨텍스트에 올라감
        use("mcp__alpha__x", "2026-03-02T00:00:00Z"),
        use("mcp__alpha__y", "2026-03-01T00:00:00Z"),
        use("Bash", "2026-03-01T00:00:00Z"),            # MCP 아님 → 무시
        json.dumps({"type": "user", "message": {"content": "## " + uid + "\nThis connector is named \"Gmail\".\n"}}),
        snapshot("2026-03-03T00:00:00Z", [
            ("mcp__alpha__x", 100), ("mcp__alpha__y", 50),
            ("mcp__gamma__a", 700), ("mcp__gamma__b", 30),
            ("mcp__delta__z", 400),
            (f"mcp__{uid}__send", 2000),
            ("mcp__my_server__q", 80),
        ], 660, 2700, as_string=True),
        "{broken",
    ], t)
    # 하위 에이전트 기록도 센다
    write(sd / "cur" / "subagents" / "agent-1.jsonl", [use("mcp__gamma__a", "2026-03-04T00:00:00Z")], t)

    d = unused.build(root, sd)
    S = {s["server"]: s for s in d["servers"]}

    eq("스냅샷은 가장 최근 것", d["snapshot"]["time"], "2026-03-03T00:00:00Z")
    eq("스냅샷 카테고리", d["snapshot"]["categories"], {"MCP tools": 660, "MCP tools (deferred)": 2700})
    eq("alpha 호출 (두 파일 합)", S["alpha"]["calls"], 3)
    eq("alpha 마지막 사용", S["alpha"]["last_used"], "2026-03-02")
    eq("gamma 호출 (하위 에이전트)", S["gamma"]["calls"], 1)
    eq("alpha 올라간 토큰", (S["alpha"]["loaded_tokens"], S["alpha"]["loaded_tools"]), (150, 2))
    eq("gamma 지연/올라감 분리", (S["gamma"]["deferred_tools"], S["gamma"]["loaded_tokens"]), (1, 30))
    eq("delta 미사용 올라감", (S["delta"]["calls"], S["delta"]["loaded_tokens"]), (0, 400))
    eq("커넥터 이름", S[uid]["name"], "Gmail")
    eq("커넥터 종류", S[uid]["kind"], "connector")
    eq("커넥터 지연 도구", (S[uid]["deferred_tools"], S[uid]["loaded_tokens"]), (1, 0))
    eq("사용자 MCP 정규화 (my.server → my_server)", S["my_server"]["kind"], "user")
    eq("프로젝트 전용 MCP", S["local1"]["kind"], "local")
    eq(".mcp.json MCP", S["shared"]["kind"], "project")
    eq("앱·기타", S["alpha"]["kind"], "app")
    eq("꺼짐 표시 (사용자 MCP)", "이 프로젝트에서 꺼짐" in S["my_server"]["status"], True)
    eq("꺼짐 표시 (커넥터 claude.ai 이름)", "이 프로젝트에서 꺼짐" in S[uid]["status"], True)
    eq("연결 실패 표시", S["local1"]["status"], "연결 실패")
    eq("인증 필요 목록", d["needs_auth"], ["plugin:x:y"])
    eq("올라간 토큰 합 = /context MCP tools", sum(s["loaded_tokens"] for s in d["servers"]), 660)
    eq("지연 정의 토큰 합 = /context deferred", sum(s["deferred_def_tokens"] for s in d["servers"]), 2700)
    eq("정렬: 미사용 중 올라간 토큰 큰 순", [s["server"] for s in d["servers"]][:2], ["delta", "my_server"])

    # 스크립트 실행: 요약 줄
    r = subprocess.run([sys.executable, "-I", str(SCRIPT), "--project", str(root), "--sessions-dir", str(sd)],
                       capture_output=True, text=True, env={**os.environ})
    eq("종료 코드", r.returncode, 0)
    unused_rows = [s for s in d["servers"] if s["calls"] == 0]
    eq("차이 없으면 차이 줄 없음", "차이" in r.stdout, False)
    eq("요약 줄", f"호출 0회 서버 {len(unused_rows)}개: 컨텍스트에 올라간 도구 480 토큰" in r.stdout, True)

    # /context MCP tools가 서버별 합보다 크면 차이를 알린다 (ToolSearch로 불러온 도구)
    cur = (sd / "cur.jsonl").read_text().replace('\\"tokens\\": 660}', '\\"tokens\\": 700}')  # 문자열로 저장된 스냅샷
    assert '700}' in cur
    (sd / "cur.jsonl").write_text(cur)
    os.utime(sd / "cur.jsonl", (t, t))
    r = subprocess.run([sys.executable, "-I", str(SCRIPT), "--project", str(root), "--sessions-dir", str(sd)],
                       capture_output=True, text=True, env={**os.environ})
    eq("차이 줄", "서버별 합과 /context MCP tools의 차이 40 토큰" in r.stdout, True)

    # /context 기록이 없으면 토큰 칸 없이 안내
    write(sd / "cur.jsonl", [delta(["mcp__omega__a", "mcp__omega__b", "CronCreate"]), use("mcp__alpha__x", "2026-03-02T00:00:00Z")], t)
    (sd / "old.jsonl").unlink()
    d2 = unused.build(root, sd)
    eq("스냅샷 없음", d2["snapshot"], None)
    S2 = {s["server"]: s for s in d2["servers"]}
    eq("스냅샷 없어도 지연 로드 서버 표시", (S2["omega"]["deferred_tools"], S2["omega"]["calls"]), (2, 0))
    eq("MCP 아닌 지연 도구는 무시", None in S2, False)
    r = subprocess.run([sys.executable, "-I", str(SCRIPT), "--project", str(root), "--sessions-dir", str(sd)],
                       capture_output=True, text=True, env={**os.environ})
    eq("스냅샷 없음 안내", "/context 기록 없음" in r.stdout, True)

    # 기록 폴더 없음
    r = subprocess.run([sys.executable, "-I", str(SCRIPT), "--project", str(root), "--sessions-dir", str(tmp / "none")],
                       capture_output=True, text=True)
    eq("기록 없음 종료 코드", r.returncode, 2)

print(f"PASS {checks} checks")
