"""가짜 세션 기록으로 집계 숫자를 손으로 계산한 값과 맞춰 본다.  실행: python3 -I tests/test_analyze.py"""
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import analyze  # noqa: E402
import report  # noqa: E402


def asst(mid, ctx_read, out, tools=(), model="claude-x", side=False):
    content = [{"type": "tool_use", "id": t[0], "name": t[1], "input": t[2]} for t in tools] or [{"type": "text", "text": "ok"}]
    return {"type": "assistant", "isSidechain": side, "requestId": "r" + mid, "timestamp": "2026-01-01T00:00:00Z",
            "message": {"id": mid, "model": model, "content": content,
                        "usage": {"input_tokens": 10, "cache_creation_input_tokens": 100,
                                  "cache_read_input_tokens": ctx_read, "output_tokens": out}}}


def result(tid, text, err=False):
    return {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": tid, "content": text, "is_error": err}]}}


def prompt(text):
    return {"type": "user", "message": {"content": text}}


def hook(text):
    return {"type": "attachment", "attachment": {"type": "hook_additional_context", "content": [text],
                                                 "hookName": "PreToolUse:Bash", "hookEvent": "PreToolUse"}}


rd = {"file_path": "/a.py"}
A = [
    prompt("푸시해"),
    asst("m1", 1000, 50, [("t1", "Read", rd)]),
    asst("m1", 1000, 50, [("t1", "Read", rd)]),            # 같은 응답의 중복 줄 → 한 번만
    result("t1", "x" * 300),
    asst("m2", 1500, 20, [("t2", "Read", rd)]),
    result("t2", "x" * 300),                                 # 같은 입력·같은 결과, 사이에 수정 없음 → 중복 1
    asst("m3", 1900, 30, [("t3", "Bash", {"command": "ls"})]),
    hook("Use parallel"),
    result("t3", "a b"),
    asst("m4", 2100, 10, [("t4", "Read", rd)]),
    result("t4", "x" * 300),                                 # 사이에 Bash(수정 가능) → 중복 아님
    asst("m5", 2300, 10, [("t5", "Bash", {"command": "bad"})]),
    result("t5", "Exit code 1", err=True),
    asst("m6", 2400, 10, [("t6", "Edit", {"file_path": "/a.py"})]),
    result("t6", "The user doesn't want to proceed with this tool use.", err=True),
    prompt("[Request interrupted by user]"),
    {"type": "system", "subtype": "compact_boundary", "compactMetadata": {"trigger": "auto", "preTokens": 2500, "postTokens": 300}},
    {"type": "user", "isCompactSummary": True, "message": {"content": "summary"}},
    asst("m7", 200, 5),
    {"type": "assistant", "requestId": "rs", "message": {"id": "s1", "model": "<synthetic>", "content": [],
                                                           "usage": {"input_tokens": 0, "output_tokens": 0}}},
    asst("x1", 999, 9, side=True),                          # 사이드체인 → 하위 에이전트로
    prompt("푸시해"),
    asst("m8", 300, 5),
]
B = [asst("m7", 200, 5), prompt("새 세션"), asst("n1", 500, 7)]   # m7은 이어하기로 복사된 응답 → 제외
SUB = [asst("g1", 400, 40, side=True)]


def main():
    with tempfile.TemporaryDirectory() as tmp:
        sd = Path(tmp)
        for name, rows in (("a.jsonl", A), ("b.jsonl", B)):
            (sd / name).write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows))
        import os
        os.utime(sd / "a.jsonl", (1, 1))
        (sd / "a" / "subagents").mkdir(parents=True)
        (sd / "a" / "subagents" / "agent-1.jsonl").write_text(json.dumps(SUB[0]))
        (sd / "a" / "subagents" / "agent-1.meta.json").write_text('{"agentType": "Explore"}')

        col = analyze.Collector()
        for f in sorted(sd.glob("*.jsonl"), key=lambda p: p.stat().st_mtime):
            col.session(f)
        for f in sd.glob("*/subagents/*.jsonl"):
            col.subagent(f)
        d = analyze.build(col, sd)
        o = d["overview"]
        reads = [1000, 1500, 1900, 2100, 2300, 2400, 200, 300]
        checks = {
            "calls": (o["calls"], 9),
            "dup_lines": (d["notes"]["duplicate_lines"], 1),
            "copied": (d["notes"]["copied_messages"], 1),
            "cache_read": (o["tokens"]["cache_read"], sum(reads) + 500),
            "output": (o["tokens"]["output"], 50 + 20 + 30 + 10 + 10 + 10 + 5 + 5 + 7),
            "input": (o["tokens"]["input"], 90),
            "hit_rate": (o["cache_hit_rate"], round((sum(reads) + 500) / (90 + 900 + sum(reads) + 500), 4)),
            "prompts": (o["prompts"], 3),
            "interrupts": (o["interrupts"], 1),
            "rejections": (o["rejections"], 1),
            "tool_errors": (o["tool_errors"], 1),
            "compactions": (o["compactions"], 1),
            "duplicates": (d["duplicate_total"], {"count": 1, "chars": 300}),
            "hooks": ((o["hook_count"], o["hook_chars"]), (1, len("Use parallel"))),
            "first_ctx": ((o["first_ctx_n"], o["first_ctx_min"]), (1, 1110)),  # b.jsonl은 이어하기라 제외
            "top_step": (d["top_steps"][0]["delta"], 500),  # m1→m2
            "remaining": (d["top_steps"][0]["remaining_calls"], 5),
            "repeated": (d["repeated_prompts"][0]["count"], 2),
            "sub_explore": (next(s["total"] for s in d["subagents"] if s["type"] == "Explore"), 10 + 100 + 400 + 40),
            "sub_side": (next(s["calls"] for s in d["subagents"] if s["type"].startswith("(기록")), 1),
            "prompt1_tokens": (next(p["tokens"] for p in d["top_prompts"] if p["text"] == "푸시해" and p["calls"] == 7),
                               sum(110 + r for r in reads[:7]) + 135),  # 압축 뒤 m7도 같은 요청
        }
        sc = {x["name"]: x["value"] for x in d["score"]["parts"]}
        hit = round((sum(reads) + 500) / (90 + 900 + sum(reads) + 500) * 100, 1)
        trc = o["tool_result_chars"]
        hookp = round(trc / (trc + len("Use parallel")) * 100, 1)
        want = {"캐시 적중률": hit, "도구 성공률": round(4 / 6 * 100, 1), "조회 중복 없음": 75.0,
                "훅 주입 적음": hookp, "요청 완주율": round(2 / 3 * 100, 1)}
        checks["score_parts"] = (sc, want)
        checks["score_total"] = (d["score"]["total"], round(sum(want.values()) / 5, 1))
        bad = {k: v for k, v in checks.items() if v[0] != v[1]}
        html = report.render(d)
        assert "<svg" in html and "토큰·컨텍스트 효율 보고서" in html
        if bad:
            for k, (got, want) in bad.items():
                print(f"FAIL {k}: got {got}, want {want}")
            sys.exit(1)
        print(f"PASS {len(checks)} checks")


main()
