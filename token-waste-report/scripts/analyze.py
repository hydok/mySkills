#!/usr/bin/env python3
"""Claude Code 세션 기록(JSONL)을 읽어 토큰·컨텍스트 낭비 지표를 계산한다.

토큰 수는 API가 응답마다 돌려준 usage 값만 쓴다. 도구 결과·훅 주입처럼 usage가 따로
없는 것은 토큰으로 바꾸지 않고 문자 수로만 센다(추정하지 않는다).

사용:
  python3 analyze.py [--project <프로젝트 경로>] [--sessions-dir <기록 폴더>] [--out <결과 폴더>]
결과: <out>/token-waste.json, <out>/token-waste-report.html
"""
import argparse
import json
import os
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

LOOKUP_TOOLS = {"Read", "Grep", "Glob", "LS", "Bash", "WebFetch", "WebSearch"}
# 파일을 바꿀 수 있는 도구. 이 도구가 사이에 있으면 같은 조회를 다시 해도 중복으로 세지 않는다.
MODIFY_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit", "Bash"}
REJECT_PREFIXES = ("The user doesn't want to proceed", "[Request interrupted by user for tool use]")
INTERRUPT_PREFIX = "[Request interrupted by user"
NOT_PROMPT_PREFIXES = ("<local-command-stdout>", "<local-command-stderr>", "<local-command-caveat>",
                       "<bash-input>", "<bash-stdout>", "<bash-stderr>")
COMMAND_PREFIXES = ("<command-name>", "<command-message>")
TOP_N = 15


def sessions_dir_for(project):
    base = Path(os.environ.get("CLAUDE_CONFIG_DIR", Path.home() / ".claude")) / "projects"
    return base / re.sub(r"[^A-Za-z0-9]", "-", str(Path(project).resolve()))


def text_of(content):
    """tool_result/메시지 content → (텍스트, 이미지 수)."""
    if isinstance(content, str):
        return content, 0
    if not isinstance(content, list):
        return "", 0
    texts, images = [], 0
    for b in content:
        if isinstance(b, dict):
            if b.get("type") == "text":
                texts.append(b.get("text", ""))
            elif b.get("type") == "image":
                images += 1
        elif isinstance(b, str):
            texts.append(b)
    return "\n".join(texts), images


def usage_of(u):
    cc = u.get("cache_creation") or {}
    return {
        "input": u.get("input_tokens", 0) or 0,
        "cache_write": u.get("cache_creation_input_tokens", 0) or 0,
        "cache_write_1h": cc.get("ephemeral_1h_input_tokens", 0) or 0,
        "cache_read": u.get("cache_read_input_tokens", 0) or 0,
        "output": u.get("output_tokens", 0) or 0,
    }


def target_of(name, inp):
    """도구 호출을 사람이 읽을 한 줄로."""
    for k in ("file_path", "command", "pattern", "url", "query", "path", "skill", "description"):
        if isinstance(inp.get(k), str):
            return inp[k].replace("\n", " ")[:160]
    return json.dumps(inp, ensure_ascii=False)[:160]


def read_jsonl(path):
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            try:
                yield json.loads(line)
            except json.JSONDecodeError:
                continue


class Collector:
    def __init__(self):
        self.seen_msgs = {}      # (msg id, request id) → 파일 (이어하기로 복사된 기록 중복 제거)
        self.seen_tool_ids = set()
        self.seen_uuids = set()
        self.sessions = []
        self.subagents = defaultdict(lambda: {"runs": 0, "calls": 0, "input": 0, "cache_write": 0,
                                               "cache_read": 0, "output": 0})
        self.dup_lines = 0
        self.copied_msgs = 0

    def _new_call(self, key, path):
        """처음 보는 응답이면 True. 다른 파일에서 이미 셌으면 False."""
        owner = self.seen_msgs.get(key)
        if owner is None:
            self.seen_msgs[key] = path
            return True
        if owner != path:
            self.copied_msgs += 1
        else:
            self.dup_lines += 1
        return False

    def session(self, path):
        sid = path.stem
        s = {"id": sid, "file": path.name, "title": None, "first_prompt": None, "start": None, "end": None,
             "calls": [], "prompts": [], "tools": [], "hooks": [], "compactions": [],
             "interrupts": 0, "rejections": 0, "sidechain_calls": 0, "resumed": False}
        last = None
        cur_call = None
        prompt_idx = None
        segment = 0
        pending = {}
        call_keys = {}
        for d in read_jsonl(path):
            t = d.get("type")
            ts = d.get("timestamp")
            if ts:
                s["start"] = s["start"] or ts
                s["end"] = ts
            if t == "custom-title" and d.get("customTitle"):
                s["title"] = d["customTitle"]
            uid = d.get("uuid")
            if uid:
                if uid in self.seen_uuids and t not in ("assistant",):
                    continue
                self.seen_uuids.add(uid)
            if d.get("isSidechain"):
                if t == "assistant":
                    m = d.get("message") or {}
                    if m.get("usage") and self._new_call((m.get("id"), d.get("requestId")), path):
                        s["sidechain_calls"] += 1
                        agg = self.subagents["(기록 안 사이드체인)"]
                        agg["calls"] += 1
                        for k, v in usage_of(m["usage"]).items():
                            if k in agg:
                                agg[k] += v
                continue
            if t == "assistant":
                m = d.get("message") or {}
                u = m.get("usage")
                if not u or m.get("model") == "<synthetic>":  # API 호출이 아닌 로컬 생성 메시지
                    continue
                key = (m.get("id"), d.get("requestId"))
                if key in call_keys:
                    cur_call = call_keys[key]  # 한 응답이 블록마다 여러 줄로 기록된 경우
                    self.dup_lines += 1
                elif self._new_call(key, path):
                    us = usage_of(u)
                    cur_call = {"i": len(s["calls"]), "ts": ts, "model": m.get("model"), "segment": segment,
                                "prompt": prompt_idx, "ctx": us["input"] + us["cache_write"] + us["cache_read"],
                                **us, "tools": [], "added": []}
                    s["calls"].append(cur_call)
                    call_keys[key] = cur_call
                    if prompt_idx is not None:
                        s["prompts"][prompt_idx]["calls"] += 1
                else:
                    if not s["calls"] and self.seen_msgs.get(key) != path:
                        s["resumed"] = True  # 이어하기: 앞 세션 기록이 복사되어 시작
                    cur_call = None
                    continue
                for b in m.get("content") or []:
                    if b.get("type") == "tool_use" and b.get("id") not in self.seen_tool_ids:
                        self.seen_tool_ids.add(b.get("id"))
                        inp = b.get("input") or {}
                        tool = {"id": b.get("id"), "name": b.get("name"), "input": inp,
                                "target": target_of(b.get("name") or "", inp), "segment": segment,
                                "chars": 0, "images": 0, "error": False, "rejected": False, "result": None}
                        cur_call["tools"].append(tool)
                        s["tools"].append(tool)
                        pending[b.get("id")] = tool
                last = cur_call
            elif t == "user":
                m = d.get("message") or {}
                c = m.get("content")
                if d.get("isCompactSummary") or d.get("isMeta"):
                    continue
                blocks = c if isinstance(c, list) else [{"type": "text", "text": c or ""}]
                for b in blocks:
                    if not isinstance(b, dict):
                        continue
                    if b.get("type") == "tool_result":
                        tool = pending.pop(b.get("tool_use_id"), None)
                        if tool is None:
                            continue
                        txt, imgs = text_of(b.get("content"))
                        tool.update(chars=len(txt), images=imgs, result=txt)
                        if txt.startswith(REJECT_PREFIXES):
                            tool["rejected"] = True
                            s["rejections"] += 1
                        elif b.get("is_error"):
                            tool["error"] = True
                        if last is not None:
                            last["added"].append({"kind": "tool", "name": tool["name"], "target": tool["target"],
                                                  "chars": len(txt)})
                    elif b.get("type") == "text":
                        txt = (b.get("text") or "").strip()
                        if not txt or txt.startswith(NOT_PROMPT_PREFIXES):
                            continue
                        if txt.startswith(INTERRUPT_PREFIX):
                            if not txt.startswith(REJECT_PREFIXES):
                                s["interrupts"] += 1
                            continue
                        if txt.startswith("<system-reminder>"):
                            continue
                        prompt_idx = len(s["prompts"])
                        s["prompts"].append({"i": prompt_idx, "ts": ts, "text": txt, "chars": len(txt), "calls": 0})
                        s["first_prompt"] = s["first_prompt"] or txt
                        if last is not None:
                            last["added"].append({"kind": "prompt", "name": "사용자 요청", "target": txt[:160],
                                                  "chars": len(txt)})
            elif t == "attachment":
                a = d.get("attachment") or {}
                if a.get("type") == "hook_additional_context":
                    c = a.get("content")
                    txt = "\n".join(map(str, c)) if isinstance(c, list) else str(c or "")
                    h = {"event": a.get("hookEvent") or "?", "name": a.get("hookName") or "?", "text": txt,
                         "chars": len(txt)}
                    s["hooks"].append(h)
                    if last is not None:
                        last["added"].append({"kind": "hook", "name": f"훅 {h['name']}", "target": txt[:160],
                                              "chars": len(txt)})
            elif t == "system" and d.get("subtype") == "compact_boundary":
                meta = d.get("compactMetadata") or {}
                s["compactions"].append({"ts": ts, "trigger": meta.get("trigger"), "pre": meta.get("preTokens"),
                                         "post": meta.get("postTokens"), "after_call": len(s["calls"])})
                segment += 1
                last = None
        if s["calls"] or s["prompts"]:
            self.sessions.append(s)

    def subagent(self, path):
        meta = path.with_suffix(".meta.json")
        kind = "(종류 모름)"
        if meta.exists():
            try:
                kind = json.loads(meta.read_text()).get("agentType") or kind
            except (OSError, json.JSONDecodeError):
                pass
        agg = self.subagents[kind]
        counted = False
        for d in read_jsonl(path):
            if d.get("type") != "assistant":
                continue
            m = d.get("message") or {}
            if not m.get("usage") or not self._new_call((m.get("id"), d.get("requestId")), path):
                continue
            counted = True
            agg["calls"] += 1
            for k, v in usage_of(m["usage"]).items():
                if k in agg:
                    agg[k] += v
        if counted:
            agg["runs"] += 1


def tok_sum(rows):
    keys = ("input", "cache_write", "cache_read", "output")
    return {k: sum(r[k] for r in rows) for k in keys}


def build(col, sessions_dir):
    S = col.sessions
    all_calls = [c for s in S for c in s["calls"]]
    tot = tok_sum(all_calls)
    sub_tot = tok_sum(col.subagents.values()) if col.subagents else {k: 0 for k in tot}
    ctx_in = tot["input"] + tot["cache_write"] + tot["cache_read"]
    sessions_out, steps, prompts, first_ctx = [], [], [], []

    for s in S:
        calls = s["calls"]
        st = tok_sum(calls)
        if calls and not s["resumed"]:
            first_ctx.append({"session": s["id"], "ctx": calls[0]["ctx"]})
        sessions_out.append({
            "id": s["id"], "title": s["title"] or (s["first_prompt"] or "")[:60], "start": s["start"], "end": s["end"],
            "calls": len(calls), "prompts": len(s["prompts"]), "tokens": st, "total": sum(st.values()),
            "peak_ctx": max((c["ctx"] for c in calls), default=0),
            "first_ctx": calls[0]["ctx"] if calls else 0, "resumed": s["resumed"],
            "compactions": s["compactions"],
            "ctx_series": [c["ctx"] for c in calls],
        })
        # 직전 호출 → 다음 호출 사이 컨텍스트 증가 (압축 경계는 건너뜀)
        seg_last = {}
        for c in calls:
            seg_last[c["segment"]] = c["i"]
        for a, b in zip(calls, calls[1:]):
            if a["segment"] != b["segment"]:
                continue
            steps.append({"session": s["id"], "call": a["i"], "delta": b["ctx"] - a["ctx"],
                          "prev_output": a["output"], "added": a["added"],
                          "remaining_calls": seg_last[a["segment"]] - a["i"]})
        for p in s["prompts"]:
            pc = [c for c in calls if c["prompt"] == p["i"]]
            t = tok_sum(pc)
            prompts.append({"session": s["id"], "text": p["text"][:200], "chars": p["chars"], "calls": len(pc),
                            "tokens": sum(t.values()), "output": t["output"], "ts": p["ts"]})

    steps.sort(key=lambda x: -x["delta"])
    prompts_sorted = sorted(prompts, key=lambda x: -x["tokens"])

    # 도구
    tools_all = [t for s in S for t in s["tools"]]
    by_tool = defaultdict(lambda: {"calls": 0, "errors": 0, "rejected": 0, "chars": 0, "max_chars": 0, "images": 0})
    for t in tools_all:
        b = by_tool[t["name"]]
        b["calls"] += 1
        b["errors"] += t["error"]
        b["rejected"] += t["rejected"]
        b["chars"] += t["chars"]
        b["images"] += t["images"]
        b["max_chars"] = max(b["max_chars"], t["chars"])
    tool_rows = sorted(({"name": k, **v} for k, v in by_tool.items()), key=lambda x: -x["chars"])
    large = sorted((t for t in tools_all if t["result"] is not None), key=lambda t: -t["chars"])[:TOP_N]
    large_rows = [{"name": t["name"], "target": t["target"], "chars": t["chars"],
                   "has_limit": ("limit" in t["input"] or "offset" in t["input"]) if t["name"] == "Read" else None}
                  for t in large]

    # 중복 조회: 같은 세션·같은 압축 구간에서 같은 도구 + 같은 입력 + 같은 결과이고,
    # 두 호출 사이에 파일을 바꿀 수 있는 도구(MODIFY_TOOLS)가 한 번도 없었던 경우만 센다.
    dups = defaultdict(lambda: {"count": 0, "chars": 0})
    for s in S:
        seen, last_mod = {}, -1
        for i, t in enumerate(s["tools"]):
            ok = (t["name"] in LOOKUP_TOOLS and t["result"] is not None and not t["error"] and not t["rejected"])
            if ok:
                k = (t["segment"], t["name"], json.dumps(t["input"], sort_keys=True, ensure_ascii=False), t["result"])
                prev = seen.get(k)
                if prev is not None and last_mod <= prev:
                    d = dups[(s["id"], t["name"], t["target"])]
                    d["count"] += 1
                    d["chars"] += t["chars"]
                seen[k] = i
            if t["name"] in MODIFY_TOOLS:
                last_mod = i
    dup_rows = sorted(({"session": k[0], "name": k[1], "target": k[2], **v} for k, v in dups.items()),
                      key=lambda x: (-x["count"], -x["chars"]))

    # 실패
    err_rows = Counter(t["name"] for t in tools_all if t["error"])
    err_examples = {}
    for t in tools_all:
        if t["error"] and t["name"] not in err_examples:
            err_examples[t["name"]] = (t["result"] or "").strip().splitlines()[0][:160] if t["result"] else ""

    # 훅
    hk = defaultdict(lambda: {"count": 0, "chars": 0, "texts": set()})
    for s in S:
        for h in s["hooks"]:
            b = hk[(h["event"], h["name"])]
            b["count"] += 1
            b["chars"] += h["chars"]
            b["texts"].add(h["text"])
    hook_rows = sorted(({"event": k[0], "name": k[1], "count": v["count"], "chars": v["chars"],
                         "distinct": len(v["texts"]), "sample": next(iter(v["texts"]))[:200]} for k, v in hk.items()),
                       key=lambda x: -x["chars"])

    # 반복 요청·명령 (스킬 후보)
    pc = Counter(p["text"].strip() for s in S for p in s["prompts"] if not p["text"].startswith(COMMAND_PREFIXES))
    psess = defaultdict(set)
    for s in S:
        for p in s["prompts"]:
            psess[p["text"].strip()].add(s["id"])
    rep_prompts = [{"text": k[:200], "count": v, "sessions": len(psess[k])} for k, v in pc.most_common() if v >= 2]
    bc = Counter(t["input"].get("command", "").strip() for t in tools_all if t["name"] == "Bash")
    bsess = defaultdict(set)
    for s in S:
        for t in s["tools"]:
            if t["name"] == "Bash":
                bsess[t["input"].get("command", "").strip()].add(s["id"])
    rep_cmds = [{"command": k[:200], "count": v, "sessions": len(bsess[k])}
                for k, v in bc.most_common() if v >= 3 and k][:TOP_N]
    skills = Counter(t["input"].get("skill") for t in tools_all if t["name"] == "Skill" and t["input"].get("skill"))
    slash = Counter(m.group(1) for s in S for p in s["prompts"]
                    for m in [re.search(r"<command-name>/?([^<]+)</command-name>", p["text"])] if m)

    comps = [c for s in S for c in s["compactions"]]
    sub_rows = sorted(({"type": k, **v, "total": v["input"] + v["cache_write"] + v["cache_read"] + v["output"]}
                       for k, v in col.subagents.items() if v["calls"]), key=lambda x: -x["total"])
    prompt_tokens = sorted(p["tokens"] for p in prompts)

    data = {
        "sessions_dir": str(sessions_dir),
        "notes": {"duplicate_lines": col.dup_lines, "copied_messages": col.copied_msgs},
        "overview": {
            "sessions": len(S), "calls": len(all_calls), "prompts": len(prompts),
            "start": min((s["start"] for s in S if s["start"]), default=None),
            "end": max((s["end"] for s in S if s["end"]), default=None),
            "tokens": tot, "total": sum(tot.values()),
            "subagent_tokens": sub_tot, "subagent_total": sum(sub_tot.values()),
            "cache_hit_rate": round(tot["cache_read"] / ctx_in, 4) if ctx_in else None,
            "compactions": len(comps),
            "compaction_pre_avg": round(sum(c["pre"] or 0 for c in comps) / len(comps)) if comps else None,
            "first_ctx_avg": round(sum(f["ctx"] for f in first_ctx) / len(first_ctx)) if first_ctx else None,
            "first_ctx_min": min((f["ctx"] for f in first_ctx), default=None),
            "first_ctx_max": max((f["ctx"] for f in first_ctx), default=None), "first_ctx_n": len(first_ctx),
            "peak_ctx": max((c["ctx"] for c in all_calls), default=0),
            "interrupts": sum(s["interrupts"] for s in S),
            "rejections": sum(s["rejections"] for s in S),
            "tool_calls": len(tools_all), "tool_errors": sum(err_rows.values()),
            "tool_result_chars": sum(t["chars"] for t in tools_all),
            "hook_chars": sum(h["chars"] for h in hook_rows), "hook_count": sum(h["count"] for h in hook_rows),
            "prompt_tokens_median": prompt_tokens[len(prompt_tokens) // 2] if prompt_tokens else None,
            "calls_per_prompt_avg": round(sum(p["calls"] for p in prompts) / len(prompts), 1) if prompts else None,
        },
        "sessions": sorted(sessions_out, key=lambda x: x["start"] or ""),
        "top_steps": steps[:TOP_N],
        "top_prompts": prompts_sorted[:TOP_N],
        "tools": tool_rows,
        "large_results": large_rows,
        "duplicates": dup_rows[:TOP_N],
        "duplicate_total": {"count": sum(d["count"] for d in dup_rows), "chars": sum(d["chars"] for d in dup_rows)},
        "errors": [{"name": k, "count": v, "example": err_examples.get(k, "")} for k, v in err_rows.most_common()],
        "hooks": hook_rows,
        "repeated_prompts": rep_prompts[:TOP_N],
        "repeated_commands": rep_cmds,
        "skills_used": dict(skills.most_common()),
        "slash_commands": dict(slash.most_common()),
        "subagents": sub_rows,
    }
    lookups = sum(1 for t in tools_all if t["name"] in LOOKUP_TOOLS and t["result"] is not None
                  and not t["error"] and not t["rejected"])
    data["score"] = score(data, lookups)
    data["recommendations"] = recommend(data)
    return data


def score(d, lookups):
    """총점 = 아래 비율(0~100)들의 단순 평균. 분모가 0인 항목은 빼고 평균한다. 임계값·가중치 없음."""
    o, tk = d["overview"], d["overview"]["tokens"]
    ctx_in = tk["input"] + tk["cache_write"] + tk["cache_read"]
    calls = o["tool_calls"]
    dup = d["duplicate_total"]["count"]
    hook_den = o["hook_chars"] + o["tool_result_chars"]
    defs = [
        ("캐시 적중률", "캐시 읽기 ÷ (입력 + 캐시 쓰기 + 캐시 읽기)", tk["cache_read"], ctx_in),
        ("도구 성공률", "1 − (실패 + 거부) ÷ 도구 호출", calls - o["tool_errors"] - o["rejections"], calls),
        ("조회 중복 없음", "1 − 중복 조회 ÷ 조회 도구 호출", lookups - dup, lookups),
        ("훅 주입 적음", "1 − 훅 텍스트 ÷ (훅 텍스트 + 도구 결과) [문자]", o["tool_result_chars"], hook_den),
        ("요청 완주율", "1 − 사용자 중단 ÷ 사용자 요청", o["prompts"] - o["interrupts"], o["prompts"]),
    ]
    parts = [{"name": nm, "formula": f, "num": num, "den": den,
              "value": round(max(num, 0) / den * 100, 1) if den else None} for nm, f, num, den in defs]
    vals = [p["value"] for p in parts if p["value"] is not None]
    return {"total": round(sum(vals) / len(vals), 1) if vals else None, "parts": parts}


def fmt(n):
    return f"{n:,}"


def recommend(d):
    """규칙 기반 추천. 모든 항목은 근거 숫자가 있을 때만 만든다."""
    o, out = d["overview"], []
    if d["duplicate_total"]["count"]:
        top = d["duplicates"][0]
        out.append({"area": "조회", "title": "같은 조회를 반복했다",
                    "evidence": f"같은 도구·같은 입력·같은 결과 {fmt(d['duplicate_total']['count'])}회, "
                                f"결과 {fmt(d['duplicate_total']['chars'])}자. 최다: {top['name']} {top['target'][:60]} "
                                f"({top['count']}회)",
                    "action": "결과가 바뀌지 않았으면 다시 실행하지 않는다. 자주 다시 보는 내용은 CLAUDE.md나 메모로 남긴다."})
    by_kind = {}
    for r in d["large_results"]:
        by_kind.setdefault(r["name"], r)
    tips = {"Bash": "출력을 줄인다: `| head -n 50`, `| tail`, `--quiet`, 필요한 열만 고르기.",
            "Read": "파일 전체 대신 `offset`/`limit`로 필요한 줄만 읽거나, Grep으로 위치부터 찾는다.",
            "Grep": "`output_mode: files_with_matches`나 `head_limit`으로 결과 수를 묶는다.",
            "Glob": "패턴을 좁혀 경로 목록을 줄인다."}
    for name, r in list(by_kind.items())[:3]:
        if r["chars"] < 10000:
            continue
        extra = " (offset/limit 없이 전체를 읽음)" if r.get("has_limit") is False else ""
        out.append({"area": "도구 출력", "title": f"{name} 출력이 크다",
                    "evidence": f"가장 큰 {name} 결과 {fmt(r['chars'])}자: {r['target'][:80]}{extra}",
                    "action": tips.get(name, "도구에 범위나 개수 제한을 준다.")})
    for h in d["hooks"][:3]:
        if h["count"] >= 10:
            out.append({"area": "훅", "title": f"훅이 같은 문구를 반복해서 넣는다 ({h['event']})",
                        "evidence": f"{h['name']}: {fmt(h['count'])}회, {fmt(h['chars'])}자, 서로 다른 문구 {h['distinct']}개",
                        "action": "훅의 matcher를 좁히거나, 매번 필요 없는 안내면 훅을 끈다 (settings.json의 hooks)."})
    if o["compactions"]:
        out.append({"area": "컨텍스트", "title": "자동 압축이 일어났다",
                    "evidence": f"압축 {o['compactions']}회, 압축 직전 평균 {fmt(o['compaction_pre_avg'] or 0)}토큰",
                    "action": "작업 하나가 끝나면 `/clear`로 새로 시작한다. 넓게 찾아보는 일은 하위 에이전트에 맡겨 본 대화에 결과만 남긴다."})
    if o["first_ctx_avg"]:
        out.append({"area": "시작 비용", "title": "세션 시작 컨텍스트",
                    "evidence": f"새로 시작한 세션 {o['first_ctx_n']}개의 첫 호출 컨텍스트 평균 {fmt(o['first_ctx_avg'])}토큰 "
                                f"(최소 {fmt(o['first_ctx_min'])}, 최대 {fmt(o['first_ctx_max'])}). 시스템 프롬프트·도구 정의·CLAUDE.md·MCP 설명이 들어 있다.",
                    "action": "`/context`로 내역을 보고, 이 프로젝트에서 안 쓰는 MCP 서버·플러그인을 끈다."})
    if o["tool_errors"]:
        e = d["errors"][0]
        out.append({"area": "실패", "title": "실패한 도구 호출",
                    "evidence": f"{fmt(o['tool_errors'])}회 / 전체 {fmt(o['tool_calls'])}회. 최다 {e['name']} {e['count']}회: {e['example'][:80]}",
                    "action": "같은 원인(권한, 경로, 문법)이 반복되면 CLAUDE.md에 올바른 방법을 적어 둔다."})
    for p in [p for p in d["repeated_prompts"] if p["sessions"] >= 2][:3]:  # 여러 세션에 걸친 반복만
        out.append({"area": "스킬 후보", "title": "같은 요청을 여러 번 했다",
                    "evidence": f"\"{p['text'][:60]}\" {p['count']}회 (세션 {p['sessions']}개)",
                    "action": "반복 절차라면 스킬이나 슬래시 명령으로 만든다 (`~/.claude/skills/<이름>/SKILL.md`)."})
    for c in d["repeated_commands"][:3]:
        if c["sessions"] >= 2:
            out.append({"area": "스킬 후보", "title": "같은 명령을 여러 세션에서 실행했다",
                        "evidence": f"`{c['command'][:60]}` {c['count']}회 (세션 {c['sessions']}개)",
                        "action": "자주 쓰는 명령이면 CLAUDE.md에 적거나 스킬로 묶어 매번 찾지 않게 한다."})
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--project", default=".", help="분석할 프로젝트 경로 (기본: 현재 폴더)")
    ap.add_argument("--sessions-dir", help="세션 기록 폴더를 직접 지정")
    ap.add_argument("--out", default="./token-waste-report", help="결과 폴더")
    a = ap.parse_args()
    sd = Path(a.sessions_dir) if a.sessions_dir else sessions_dir_for(a.project)
    files = sorted(sd.glob("*.jsonl")) if sd.is_dir() else []
    if not files:
        print(f"[error] 세션 기록이 없다: {sd}", file=sys.stderr)
        sys.exit(2)
    col = Collector()
    for f in sorted(files, key=lambda p: p.stat().st_mtime):
        col.session(f)
    for f in sorted(sd.glob("*/subagents/*.jsonl")):
        col.subagent(f)
    data = build(col, sd)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "token-waste.json").write_text(json.dumps(data, ensure_ascii=False, indent=1))
    sys.path.insert(0, str(Path(__file__).parent))
    from report import render
    (out / "token-waste-report.html").write_text(render(data))
    o = data["overview"]
    print(f"[ok] 세션 {o['sessions']}개, API 호출 {o['calls']}회, 총 {o['total']:,}토큰 → {out}/token-waste-report.html")


if __name__ == "__main__":
    main()
