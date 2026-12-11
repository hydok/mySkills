"""token-waste.json → 외부 파일 없이 열리는 HTML 보고서 (SVG 도표, 다크 모드 지원)."""
from html import escape

TOKEN_KINDS = [("input", "입력"), ("cache_write", "캐시 쓰기"), ("cache_read", "캐시 읽기"), ("output", "출력")]
SERIES = ["--s1", "--s2", "--s3", "--s4"]

CSS = """
.viz-root{color-scheme:light;--surface-1:#ffffff;--surface-2:#f6f6f6;--border:#e2e2e2;--grid:#ececec;
--text-primary:#191919;--text-secondary:#666666;--s1:#257de0;--s2:#f47230;--s3:#00b894;--s4:#f2a600;--crit:#dc3c3d}
@media (prefers-color-scheme:dark){:root:where(:not([data-theme="light"])) .viz-root{color-scheme:dark;
--surface-1:#191919;--surface-2:#222222;--border:#333333;--grid:#2a2a2a;--text-primary:#efefef;--text-secondary:#9c9c9c;
--s1:#338ced;--s2:#e76624;--s3:#00a888;--s4:#d28e05}}
*{box-sizing:border-box}body{margin:0}
.viz-root{background:var(--surface-1);color:var(--text-primary);font:14px/1.5 -apple-system,BlinkMacSystemFont,"Apple SD Gothic Neo","Segoe UI",sans-serif;padding:32px;max-width:1100px;margin:auto}
h1{font-size:24px;margin:0 0 4px}h2{font-size:18px;margin:40px 0 8px;padding-top:8px;border-top:1px solid var(--border)}
h3{font-size:15px;margin:20px 0 6px}.sub{color:var(--text-secondary);margin:0 0 12px}
.kpis{display:grid;grid-template-columns:repeat(auto-fill,minmax(160px,1fr));gap:12px;margin:20px 0}
.kpi{background:var(--surface-2);border-radius:8px;padding:12px 14px}.kpi b{display:block;font-size:22px;font-variant-numeric:tabular-nums}
.kpi span{color:var(--text-secondary);font-size:12px}
table{border-collapse:collapse;width:100%;font-size:13px;margin:6px 0}th,td{text-align:left;padding:6px 8px;border-bottom:1px solid var(--border);vertical-align:top}
th{color:var(--text-secondary);font-weight:600}td.n{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
code{font:12px ui-monospace,Menlo,monospace;background:var(--surface-2);padding:1px 4px;border-radius:4px;word-break:break-all}
.rec{border:1px solid var(--border);border-radius:8px;padding:12px 14px;margin:10px 0}.rec .area{font-size:12px;color:var(--text-secondary)}
.rec .ev{font-variant-numeric:tabular-nums}.rec .act{margin-top:4px}
svg text{fill:var(--text-primary);font-size:12px}svg .muted{fill:var(--text-secondary)}
.legend{display:flex;gap:16px;flex-wrap:wrap;font-size:12px;color:var(--text-secondary);margin:4px 0}
.legend i{display:inline-block;width:10px;height:10px;border-radius:2px;margin-right:6px;vertical-align:-1px}
.empty{color:var(--text-secondary)}details{margin:6px 0}summary{cursor:pointer;color:var(--text-secondary)}
.note{font-size:12px;color:var(--text-secondary)}
.score{display:grid;grid-template-columns:220px 1fr;gap:24px;align-items:center;background:var(--surface-2);border-radius:12px;padding:20px 24px;margin:20px 0}
.score .big{font-size:56px;font-weight:700;line-height:1;font-variant-numeric:tabular-nums}.score .big small{font-size:20px;color:var(--text-secondary);font-weight:400}
@media (max-width:700px){.score{grid-template-columns:1fr}}
"""


def n(v):
    return "-" if v is None else f"{v:,}"


def e(s):
    return escape(str(s if s is not None else ""))


def short(s, k=70):
    s = str(s or "")
    return s if len(s) <= k else s[:k - 1] + "…"


def table(headers, rows, num_cols=()):
    if not rows:
        return '<p class="empty">해당 없음</p>'
    h = "".join(f'<th{" style=text-align:right" if i in num_cols else ""}>{e(x)}</th>' for i, x in enumerate(headers))
    body = "".join("<tr>" + "".join(f'<td class="n">{c}</td>' if i in num_cols else f"<td>{c}</td>"
                                   for i, c in enumerate(r)) + "</tr>" for r in rows)
    return f"<table><thead><tr>{h}</tr></thead><tbody>{body}</tbody></table>"


def stacked_bar(parts, width=1000):
    """한 줄 누적 막대: parts = [(이름, 값, 색 변수)]."""
    total = sum(v for _, v, _ in parts) or 1
    x, segs = 0.0, []
    for name, v, var in parts:
        w = v / total * width
        if w <= 0:
            continue
        pct = v / total * 100
        segs.append(f'<rect x="{x:.1f}" y="0" width="{max(w - 2, 1):.1f}" height="28" rx="4" fill="var({var})">'
                    f'<title>{e(name)}: {v:,}토큰 ({pct:.1f}%)</title></rect>')
        if w > 70:
            segs.append(f'<text x="{x + 8:.1f}" y="19" style="fill:#fff;font-weight:600">{pct:.1f}%</text>')
        x += w
    legend = "".join(f'<span><i style="background:var({var})"></i>{e(name)} {v:,} ({v / total * 100:.1f}%)</span>'
                     for name, v, var in parts)
    return (f'<svg viewBox="0 0 {width} 28" width="100%" role="img" aria-label="토큰 구성">{"".join(segs)}</svg>'
            f'<div class="legend">{legend}</div>')


def hbar(rows, width=1000, label_w=330, bar_h=20, gap=8, var="--s1", mx=None):
    """가로 막대: rows = [(라벨, 값, 값 표시 문자열, 툴팁)]."""
    if not rows:
        return '<p class="empty">해당 없음</p>'
    mx = mx or max(r[1] for r in rows) or 1
    plot = width - label_w - 150
    out = []
    for i, (label, v, vtxt, tip) in enumerate(rows):
        y = i * (bar_h + gap)
        w = max(v / mx * plot, 2)
        out.append(f'<g><title>{e(tip)}</title>'
                   f'<text x="{label_w - 10}" y="{y + 14}" text-anchor="end">{e(short(label, 44))}</text>'
                   f'<rect x="{label_w}" y="{y}" width="{w:.1f}" height="{bar_h}" rx="4" fill="var({var})"/>'
                   f'<text x="{label_w + w + 8:.1f}" y="{y + 14}" class="muted">{e(vtxt)}</text></g>')
    h = len(rows) * (bar_h + gap)
    return f'<svg viewBox="0 0 {width} {h}" width="100%" role="img">{"".join(out)}</svg>'


def line_chart(series, compactions, width=1000, height=220):
    """API 호출별 컨텍스트 크기 선 그래프. 압축 지점은 세로 점선."""
    if len(series) < 2:
        return '<p class="empty">호출이 2회 미만</p>'
    left, right, top, bottom = 70, 20, 10, 28
    pw, ph = width - left - right, height - top - bottom
    mx = max(series) or 1
    step = 10 ** (len(str(int(mx))) - 1)
    ymax = ((mx // step) + 1) * step
    X = lambda i: left + i / (len(series) - 1) * pw
    Y = lambda v: top + ph - v / ymax * ph
    grid = []
    for k in range(5):
        v = ymax * k / 4
        grid.append(f'<line x1="{left}" x2="{width - right}" y1="{Y(v):.1f}" y2="{Y(v):.1f}" stroke="var(--grid)"/>'
                    f'<text x="{left - 8}" y="{Y(v) + 4:.1f}" text-anchor="end" class="muted">{int(v):,}</text>')
    for c in compactions:
        i = min(max(c["after_call"] - 0.5, 0), len(series) - 1)
        grid.append(f'<line x1="{X(i):.1f}" x2="{X(i):.1f}" y1="{top}" y2="{top + ph}" stroke="var(--crit)" stroke-dasharray="4 4">'
                    f'<title>자동 압축: {n(c.get("pre"))} → {n(c.get("post"))}토큰</title></line>')
    pts = " ".join(f"{X(i):.1f},{Y(v):.1f}" for i, v in enumerate(series))
    stride = max(1, len(series) // 250)
    hits = "".join(f'<rect x="{X(i) - pw / len(series) * stride / 2:.1f}" y="{top}" width="{max(pw / len(series) * stride, 2):.1f}" '
                   f'height="{ph}" fill="transparent"><title>호출 #{i + 1}: {series[i]:,}토큰</title></rect>'
                   for i in range(0, len(series), stride))
    axis = (f'<text x="{left}" y="{height - 6}" class="muted">호출 #1</text>'
            f'<text x="{width - right}" y="{height - 6}" text-anchor="end" class="muted">호출 #{len(series)}</text>')
    return (f'<svg viewBox="0 0 {width} {height}" width="100%" role="img" aria-label="호출별 컨텍스트 크기">{"".join(grid)}'
            f'<polyline points="{pts}" fill="none" stroke="var(--s1)" stroke-width="2"/>{hits}{axis}</svg>')


def score_block(sc):
    parts = [p for p in sc["parts"] if p["value"] is not None]
    if sc["total"] is None:
        return ""
    low = min(parts, key=lambda p: p["value"])
    bars = hbar([(p["name"], p["value"], f"{p['value']:.1f}",
                  f"{p['name']} = {p['formula']}\n{p['num']:,} / {p['den']:,}") for p in parts],
                width=640, label_w=120, mx=100)
    skipped = [p["name"] for p in sc["parts"] if p["value"] is None]
    formulas = "".join(f"<li><b>{e(p['name'])}</b> = {e(p['formula'])}"
                       + (f" = {p['num']:,} / {p['den']:,}" if p["den"] else "") + "</li>" for p in sc["parts"])
    return (f'<div class="score"><div><div class="big">{sc["total"]:.1f}<small> / 100</small></div>'
            f'<div class="note">총 평가 점수<br>가장 낮은 항목: {e(low["name"])} {low["value"]:.1f}</div></div>'
            f'<div>{bars}</div></div>'
            f'<details><summary>점수 계산식: 아래 {len(parts)}개 비율의 단순 평균 (가중치·기준선 없음)</summary><ul class="note">{formulas}</ul>'
            + (f'<p class="note">분모가 0이라 뺀 항목: {e(", ".join(skipped))}</p>' if skipped else "") + "</details>")


def render(d):
    o = d["overview"]
    tk = o["tokens"]
    P = []
    P.append(f"<h1>토큰·컨텍스트 효율 보고서</h1><p class=sub>{e(d['sessions_dir'])}<br>"
             f"기간 {e((o['start'] or '')[:16].replace('T', ' '))} ~ {e((o['end'] or '')[:16].replace('T', ' '))} (UTC)</p>")
    P.append(score_block(d["score"]))
    kpis = [("총 토큰 (본 대화)", n(o["total"])), ("하위 에이전트 토큰", n(o["subagent_total"])),
            ("캐시 적중률", f"{o['cache_hit_rate'] * 100:.1f}%" if o["cache_hit_rate"] is not None else "-"),
            ("세션 / API 호출", f"{o['sessions']} / {n(o['calls'])}"), ("사용자 요청", n(o["prompts"])),
            ("요청당 평균 호출", n(o["calls_per_prompt_avg"])), ("최대 컨텍스트", n(o["peak_ctx"])),
            ("세션 시작 컨텍스트(평균)", n(o["first_ctx_avg"])), ("자동 압축", n(o["compactions"])),
            ("도구 실패 / 거부 / 중단", f"{o['tool_errors']} / {o['rejections']} / {o['interrupts']}")]
    P.append('<div class="kpis">' + "".join(f'<div class="kpi"><b>{v}</b><span>{e(k)}</span></div>' for k, v in kpis) + "</div>")
    P.append('<p class="note">토큰은 모두 API 응답의 usage 값을 더한 것이다. 도구 결과·훅 주입처럼 usage가 따로 없는 것은 '
             '토큰으로 바꾸지 않고 <b>문자 수</b>로 적었다. 캐시 적중률 = 캐시 읽기 ÷ (입력 + 캐시 쓰기 + 캐시 읽기).</p>')

    # 추천
    P.append("<h2>추천</h2><p class=sub>모든 항목은 아래 근거 숫자가 있을 때만 나온다.</p>")
    if d["recommendations"]:
        for r in d["recommendations"]:
            P.append(f'<div class="rec"><div class="area">{e(r["area"])}</div><b>{e(r["title"])}</b>'
                     f'<div class="ev">근거: {e(r["evidence"])}</div><div class="act">방법: {e(r["action"])}</div></div>')
    else:
        P.append('<p class="empty">근거가 있는 추천 없음</p>')

    # 토큰 구성
    P.append("<h2>토큰은 어디에 쓰였나</h2><h3>본 대화 토큰 구성</h3>")
    P.append(stacked_bar([(lbl, tk[k], SERIES[i]) for i, (k, lbl) in enumerate(TOKEN_KINDS)]))
    P.append('<p class="note">캐시 읽기는 이미 보낸 컨텍스트를 매 호출마다 다시 읽는 양이다. 컨텍스트가 클수록, 호출이 많을수록 커진다.</p>')
    if d["subagents"]:
        P.append("<h3>하위 에이전트</h3>")
        P.append(table(["종류", "실행", "API 호출", "입력+캐시", "출력", "합계"],
                       [[e(s["type"]), n(s["runs"]), n(s["calls"]), n(s["input"] + s["cache_write"] + s["cache_read"]),
                         n(s["output"]), n(s["total"])] for s in d["subagents"]], num_cols=(1, 2, 3, 4, 5)))

    ss = sorted(d["sessions"], key=lambda s: -s["total"])
    P.append("<h3>세션별 총 토큰 (상위 12개)</h3>")
    P.append(hbar([(f"{(s['start'] or '')[:10]} {s['title']}", s["total"], f"{s['total']:,}",
                    f"{s['title']}\n호출 {s['calls']}회, 요청 {s['prompts']}개, 최대 컨텍스트 {s['peak_ctx']:,}")
                   for s in ss[:12]]))

    # 컨텍스트
    P.append("<h2>컨텍스트 크기 변화</h2><p class=sub>호출이 많은 세션 3개. 세로 점선은 자동 압축 지점이다. "
             "선이 높은 채로 오래 가면 그 뒤 모든 호출이 그만큼을 다시 읽는다.</p>")
    for s in sorted(d["sessions"], key=lambda s: -s["calls"])[:3]:
        P.append(f"<h3>{e(short(s['title'], 80))} <span class=note>· 호출 {s['calls']}회 · 최대 {s['peak_ctx']:,} · "
                 + (f"이어하기로 시작 {s['first_ctx']:,}토큰" if s.get("resumed") else f"시작 {s['first_ctx']:,}토큰")
                 + "</span></h3>")
        P.append(line_chart(s["ctx_series"], s["compactions"]))

    P.append("<h3>컨텍스트가 가장 많이 늘어난 구간</h3><p class=note>증가량 = 다음 호출 컨텍스트 − 이번 호출 컨텍스트 (정확한 값). "
             "구간에 들어간 내용은 문자 수로 보인다. 직전 응답(출력 토큰)도 증가량에 포함된다. "
             "목록에 없는 나머지는 기록에 내용이 남지 않는 시스템 주입(스킬 본문, 알림 등)이다.</p>")
    rows = []
    for st in d["top_steps"]:
        added = "<br>".join(f"{e(a['name'])}: <code>{e(short(a['target'], 80))}</code> {a['chars']:,}자"
                            for a in st["added"][:6]) or '<span class="empty">(기록된 내용 없음: 시스템 주입)</span>'
        if len(st["added"]) > 6:
            added += f"<br>외 {len(st['added']) - 6}개"
        rows.append([n(st["delta"]), n(st["prev_output"]), n(st["remaining_calls"]), added])
    P.append(table(["증가 토큰", "직전 출력", "이후 호출", "들어간 내용"], rows, num_cols=(0, 1, 2)))

    # 도구
    P.append("<h2>도구 출력</h2><h3>도구별 결과 크기 (문자 수, 상위 10개)</h3>")
    P.append(hbar([(t["name"], t["chars"], f"{t['chars']:,}자 · {t['calls']}회",
                    f"{t['name']}: 호출 {t['calls']}회, 실패 {t['errors']}회, 최대 {t['max_chars']:,}자")
                   for t in d["tools"][:10] if t["chars"]], var="--s2"))
    P.append(table(["도구", "호출", "실패", "거부", "결과 문자", "최대 1회"],
                   [[e(t["name"]), n(t["calls"]), n(t["errors"]), n(t["rejected"]), n(t["chars"]), n(t["max_chars"])]
                    for t in d["tools"]], num_cols=(1, 2, 3, 4, 5)))
    P.append("<h3>가장 큰 도구 결과</h3>")
    P.append(table(["도구", "대상", "문자"],
                   [[e(r["name"]) + (" <span class=note>(전체 읽기)</span>" if r.get("has_limit") is False else ""),
                     f"<code>{e(short(r['target'], 100))}</code>", n(r["chars"])] for r in d["large_results"]], num_cols=(2,)))

    dt = d["duplicate_total"]
    P.append(f"<h3>중복 조회</h3><p class=note>같은 세션·같은 압축 구간에서 같은 도구 + 같은 입력 + 같은 결과가 다시 나온 경우만 센다. "
             f"합계 {dt['count']:,}회, {dt['chars']:,}자.</p>")
    P.append(table(["도구", "대상", "반복", "문자"],
                   [[e(r["name"]), f"<code>{e(short(r['target'], 100))}</code>", n(r["count"]), n(r["chars"])]
                    for r in d["duplicates"]], num_cols=(2, 3)))
    P.append("<h3>실패한 도구 호출</h3>")
    P.append(table(["도구", "횟수", "첫 오류"], [[e(r["name"]), n(r["count"]), f"<code>{e(short(r['example'], 120))}</code>"]
                                              for r in d["errors"]], num_cols=(1,)))

    P.append(f"<h3>훅이 넣은 텍스트</h3><p class=note>훅의 additionalContext로 대화에 들어간 문자. 합계 {o['hook_count']:,}회, {o['hook_chars']:,}자.</p>")
    P.append(table(["이벤트", "훅", "횟수", "문자", "서로 다른 문구", "예시"],
                   [[e(h["event"]), e(h["name"]), n(h["count"]), n(h["chars"]), n(h["distinct"]),
                     f"<code>{e(short(h['sample'], 100))}</code>"] for h in d["hooks"]], num_cols=(2, 3, 4)))

    # 프롬프트
    P.append(f"<h2>요청(프롬프트)별 비용</h2><p class=sub>요청 하나가 끝날 때까지 쓴 API 호출과 토큰. 요청 {o['prompts']:,}개, "
             f"요청당 토큰 중앙값 {n(o['prompt_tokens_median'])}, 평균 호출 {n(o['calls_per_prompt_avg'])}회.</p>")
    tp = d["top_prompts"][:10]
    P.append(hbar([(p["text"], p["tokens"], f"{p['tokens']:,} · 호출 {p['calls']}",
                    f"{p['text']}\n호출 {p['calls']}회, 출력 {p['output']:,}토큰") for p in tp], var="--s3"))
    P.append(table(["요청", "글자", "호출", "출력", "총 토큰"],
                   [[e(short(p["text"], 120)), n(p["chars"]), n(p["calls"]), n(p["output"]), n(p["tokens"])] for p in tp],
                   num_cols=(1, 2, 3, 4)))

    # 스킬
    P.append("<h2>스킬 후보와 사용 현황</h2>")
    P.append("<h3>같은 요청 반복 (2회 이상, 글자가 완전히 같은 것)</h3>")
    P.append(table(["요청", "횟수", "세션"], [[e(short(p["text"], 120)), n(p["count"]), n(p["sessions"])]
                                          for p in d["repeated_prompts"]], num_cols=(1, 2)))
    P.append("<h3>같은 Bash 명령 반복 (3회 이상)</h3>")
    P.append(table(["명령", "횟수", "세션"], [[f"<code>{e(short(c['command'], 120))}</code>", n(c["count"]), n(c["sessions"])]
                                          for c in d["repeated_commands"]], num_cols=(1, 2)))
    used = [[e(k), n(v)] for k, v in d["skills_used"].items()] + [[e("/" + k), n(v)] for k, v in d["slash_commands"].items()]
    P.append("<h3>쓴 스킬·슬래시 명령</h3>")
    P.append(table(["이름", "횟수"], used, num_cols=(1,)))

    P.append("<h2>세션 목록</h2>")
    P.append(table(["시작", "제목", "호출", "요청", "최대 컨텍스트", "압축", "총 토큰"],
                   [[e((s["start"] or "")[:16].replace("T", " ")), e(short(s["title"], 60)), n(s["calls"]), n(s["prompts"]),
                     n(s["peak_ctx"]), n(len(s["compactions"])), n(s["total"])] for s in d["sessions"]],
                   num_cols=(2, 3, 4, 5, 6)))
    nt = d["notes"]
    P.append(f'<p class="note">한 응답이 여러 줄로 기록되어 같은 응답 {nt["duplicate_lines"]:,}줄을 한 번만 셌다. '
             f'이어하기로 다른 세션 파일에 복사된 응답 {nt["copied_messages"]:,}개는 처음 나온 세션에만 셌다. '
             f'기록 형식은 공개 규격이 아니어서 Claude Code가 바뀌면 일부 값이 빠질 수 있다.</p>')
    return ('<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>토큰·컨텍스트 효율 보고서</title><style>{CSS}</style></head><body><main class="viz-root">'
            + "\n".join(P) + "</main></body></html>")
