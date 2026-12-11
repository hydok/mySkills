#!/usr/bin/env python3
"""작업 인계 파일(HANDOFF.md)을 만들고, 검사하고, 다시 시작할 때 바뀐 점을 센다.

  new     이전 HANDOFF.md를 .handoffs/로 옮기고 사실 칸을 채운 새 파일을 쓴다
  check   빈칸·[V]/[?] 표시·없는 경로·비밀값·줄 수를 검사한다 (실패하면 종료 코드 1)
  resume  기록된 커밋 이후 바뀐 것을 숫자로 보여 주고 파일 내용을 출력한다

표준 라이브러리만 쓴다. 네트워크와 LLM 호출은 없다.
"""
import argparse
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

FILE = "HANDOFF.md"
ARCHIVE = ".handoffs"
MAX_LINES = 150
META_RE = re.compile(r"<!-- handoff-meta: (\{.*?\}) -->")
TODO = "<!-- TODO"
SECTIONS = ["목표", "현재 상태", "결정과 이유", "버린 방법", "남은 질문", "다음 할 일", "참고"]
TAGGED = {"현재 상태", "결정과 이유", "버린 방법"}  # 항목마다 [V] 또는 [?]가 있어야 하는 칸
EMPTY_OK = "없음"
SECRET_PATTERNS = [
    ("OpenAI/Anthropic 키", r"\bsk-[A-Za-z0-9_-]{20,}"),
    ("GitHub 토큰", r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{30,}|\bgithub_pat_[A-Za-z0-9_]{20,}"),
    ("AWS 키", r"\bAKIA[0-9A-Z]{16}\b"),
    ("Slack 토큰", r"\bxox[abprs]-[A-Za-z0-9-]{10,}"),
    ("개인 키", r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    ("비밀번호·토큰 값", r"(?i)\b(?:password|passwd|secret|token|api[_-]?key)\s*[:=]\s*['\"]?[^\s'\"`]{8,}"),
]

TEMPLATE = """# 작업 인계

{meta}
새 세션은 이 파일을 먼저 읽는다. `[V]` = 이번 인계 때 명령·파일로 확인함, `[?]` = 확인 안 함(기억).

## 기록 (스크립트가 채움, 고치지 않는다)

{facts}

## 목표

<!-- TODO: 지금 목표 2~5줄. 지켜야 할 조건(건드리면 안 되는 브랜치, 승인이 필요한 것)도 적는다 -->

## 현재 상태

<!-- TODO: "- [V] ..." 끝난 것·반쯤 된 것. 마지막으로 돌린 검사 명령과 결과. 안 돌렸으면 "- [?] 테스트 안 돌림" -->

## 결정과 이유

<!-- TODO: "- [V] 결정 — 이유". 결과만이 아니라 고른 이유와 버린 대안 -->

## 버린 방법

<!-- TODO: "- [V] 시도한 것 — 안 된 이유". 다음 세션이 같은 시도를 반복하지 않게. 없으면 "없음" -->

## 남은 질문

<!-- TODO: 사용자나 다른 사람이 정해야 할 것. 없으면 "없음" -->

## 다음 할 일

<!-- TODO: "1. `파일:줄` 에서 할 일, 그다음 `실행할 명령`". 맥락 없이 바로 시작할 수 있게 -->

## 참고

<!-- TODO: 문서·이슈·PR은 경로나 URL만 (복사하지 않는다). 다음 세션에 쓸 스킬. 없으면 "없음" -->
"""


# ---------- 공통 ----------

def git(root, *args):
    r = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True)
    return r.stdout.rstrip("\n") if r.returncode == 0 else None  # strip()은 status 첫 줄의 앞 공백을 지운다


def sessions_dir_for(project):
    base = Path(os.environ.get("CLAUDE_CONFIG_DIR", Path.home() / ".claude")) / "projects"
    return base / re.sub(r"[^A-Za-z0-9]", "-", str(Path(project).resolve()))


def read_jsonl(path):
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            try:
                yield json.loads(line)
            except json.JSONDecodeError:
                continue


def now():
    return datetime.now(timezone.utc).astimezone()


# ---------- 사실 모으기 ----------

def git_facts(root):
    if git(root, "rev-parse", "--is-inside-work-tree") != "true":
        return None
    head = git(root, "rev-parse", "HEAD")  # 커밋이 없으면 None
    status = git(root, "status", "--porcelain") or ""
    numstat = git(root, "diff", "HEAD", "--numstat") if head else ""
    add = dele = 0
    for line in (numstat or "").splitlines():
        a, d, _ = line.split("\t", 2)
        if a != "-":
            add, dele = add + int(a), dele + int(d)
    log = git(root, "log", "--oneline", "-10") if head else ""
    return {
        "branch": git(root, "branch", "--show-current") or "(브랜치 없음: detached HEAD)",
        "head": head,
        "status": [s for s in status.splitlines() if s],
        "added": add,
        "deleted": dele,
        "log": [s for s in (log or "").splitlines() if s],
    }


def session_facts(project, sessions_dir=None):
    """가장 최근에 바뀐 세션 기록 = 지금 세션. 이어하기로 복사된 기록은 앞선 파일에서 먼저 본 것으로 빼고 센다."""
    d = Path(sessions_dir) if sessions_dir else sessions_dir_for(project)
    files = sorted(d.glob("*.jsonl"), key=lambda p: p.stat().st_mtime) if d.is_dir() else []
    if not files:
        return None
    current, others = files[-1], files[:-1]
    seen_calls, seen_compacts = set(), set()
    for f in others:
        with open(f, encoding="utf-8", errors="replace") as fh:
            lines = [l for l in fh if '"assistant"' in l or "compact_boundary" in l]  # 빠르게 거르고 파싱
        for l in lines:
            try:
                r = json.loads(l)
            except json.JSONDecodeError:
                continue
            if r.get("type") == "assistant":
                seen_calls.add(((r.get("message") or {}).get("id"), r.get("requestId")))
            elif r.get("subtype") == "compact_boundary":
                seen_compacts.add(r.get("uuid"))
    calls, compacts, last_ctx = set(), {"auto": 0, "manual": 0}, None
    for r in read_jsonl(current):
        if r.get("type") == "assistant":
            m = r.get("message") or {}
            u = m.get("usage")
            if not u or m.get("model") == "<synthetic>":
                continue
            last_ctx = sum(u.get(k, 0) or 0 for k in
                           ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"))
            key = (m.get("id"), r.get("requestId"))
            if key not in seen_calls:
                calls.add(key)
        elif r.get("type") == "system" and r.get("subtype") == "compact_boundary":
            if r.get("uuid") not in seen_compacts:
                trig = (r.get("compactMetadata") or {}).get("trigger")
                compacts["manual" if trig == "manual" else "auto"] += 1
    return {"file": current.name, "context": last_ctx, "calls": len(calls), "compactions": compacts}


def facts_block(g, s, created):
    out = [f"- 작성: {created.strftime('%Y-%m-%d %H:%M %z')}"]
    if g is None:
        out.append("- git: 저장소 아님")
    else:
        out.append(f"- 브랜치: `{g['branch']}` · HEAD `{(g['head'] or '커밋 없음')[:7]}`")
        if g["status"]:
            out.append(f"- 커밋 안 된 변경: {len(g['status'])}개 (추적 파일 +{g['added']} −{g['deleted']}줄)")
            out += [f"  - `{line}`" for line in g["status"][:20]]
            if len(g["status"]) > 20:
                out.append(f"  - 외 {len(g['status']) - 20}개 (`git status`로 확인)")
        else:
            out.append("- 커밋 안 된 변경: 없음")
        if g["log"]:
            out.append("- 최근 커밋:")
            out += [f"  - `{line}`" for line in g["log"]]
    if s is None:
        out.append("- 세션: 기록을 찾지 못함")
    else:
        ctx = f"{s['context']:,}" if s["context"] is not None else "알 수 없음"
        c = s["compactions"]
        out.append(f"- 세션: `{s['file']}` · 현재 컨텍스트 {ctx} 토큰"
                   f" · 압축 {c['auto'] + c['manual']}회 (자동 {c['auto']}, 수동 {c['manual']})"
                   f" · API 호출 {s['calls']:,}회")
    return "\n".join(out)


# ---------- 명령 ----------

def cmd_new(args):
    root = Path(args.project).resolve()
    target = root / FILE
    created = now()
    if target.exists():
        arch = root / ARCHIVE
        arch.mkdir(exist_ok=True)
        moved = arch / f"{created.strftime('%Y%m%d-%H%M%S')}-handoff.md"
        target.rename(moved)
        print(f"[ok] 이전 인계를 옮김 → {moved.relative_to(root)}")
    g = git_facts(root)
    s = session_facts(root, args.sessions_dir)
    meta = {"created": created.isoformat(timespec="seconds")}
    if g:
        meta.update(branch=g["branch"], head=g["head"])
    text = TEMPLATE.format(meta=f"<!-- handoff-meta: {json.dumps(meta, ensure_ascii=False)} -->",
                           facts=facts_block(g, s, created))
    target.write_text(text, encoding="utf-8")
    print(f"[ok] {target} 작성. <!-- TODO --> 칸을 채운 뒤 check를 돌린다.")
    return 0


def split_sections(text):
    sections, name = {}, None
    for line in text.splitlines():
        m = re.match(r"^## (.+?)\s*$", line)
        if m:
            name = m.group(1)
            sections[name] = []
        elif name:
            sections[name].append(line)
    return sections


FILE_EXTS = {"md", "py", "js", "mjs", "ts", "tsx", "jsx", "json", "yml", "yaml", "toml", "sh", "swift", "kt",
             "java", "go", "rs", "rb", "html", "css", "txt", "lock", "cfg", "ini", "xml", "gradle", "dart", "sql"}


def missing_path(tok, root):
    """백틱 안 토큰이 프로젝트 경로로 보이는데 없으면 True.
    `/`가 있으면 상위 폴더가 있을 때만 경로로 본다 (`origin/main`, `owner/repo` 제외).
    `/`가 없으면 알려진 확장자일 때만 루트 기준으로 본다 (`os.path`, `3.9` 제외)."""
    if " " in tok or "*" in tok or "://" in tok or tok.startswith(("~", "$", "-", "@")):
        return False
    if re.fullmatch(r"/[A-Za-z][\w-]*", tok):  # /clear 같은 슬래시 명령
        return False
    tok = re.sub(r":\d+(-\d+)?$", "", tok).rstrip("/")
    if not tok or tok == ARCHIVE:  # .handoffs는 다음 new 때 생긴다
        return False
    p = Path(tok) if Path(tok).is_absolute() else root / tok
    if "/" not in tok:
        ext = tok.rsplit(".", 1)[-1].lower() if "." in tok else ""
        if ext not in FILE_EXTS and not (tok.startswith(".") and len(tok) > 1):
            return False
    elif not p.parent.exists():
        return False
    return not p.exists()


def check_text(text, root):
    """(통과 여부, [(이름, 통과, 설명)])."""
    results = []
    lines = text.splitlines()
    results.append(("줄 수", len(lines) <= MAX_LINES, f"{len(lines)}줄 (최대 {MAX_LINES})"))

    todo = [i + 1 for i, l in enumerate(lines) if TODO in l]
    results.append(("빈칸", not todo, "남은 TODO 없음" if not todo else f"TODO가 남은 줄: {todo}"))

    sec = split_sections(text)
    missing = [n for n in SECTIONS if n not in sec]
    empty = [n for n in SECTIONS if n in sec and not any(l.strip() for l in sec[n])]
    bad = missing + empty
    results.append(("칸", not bad, "모든 칸이 있고 비어 있지 않음" if not bad
                    else "없거나 빈 칸: " + ", ".join(bad)))

    untagged = []
    for n in TAGGED & set(sec):
        for l in sec[n]:
            s = l.strip()
            if s.startswith("- ") and not s.startswith(("- [V]", "- [?]")) and s != f"- {EMPTY_OK}":
                untagged.append(f"{n}: {s[:40]}")
    results.append(("[V]/[?] 표시", not untagged, "모든 항목에 표시 있음" if not untagged
                    else "표시 없는 항목: " + " / ".join(untagged[:5])))

    steps = [l for l in sec.get("다음 할 일", []) if re.match(r"^\s*\d+\.\s+\S", l)]
    results.append(("다음 할 일", bool(steps), f"번호 항목 {len(steps)}개" if steps else "번호 붙은 항목이 없음"))

    body = "\n".join(l for n, ls in sec.items() if not n.startswith("기록") for l in ls)
    missing_paths = []
    for tok in sorted(set(re.findall(r"`([^`\n]+)`", body))):
        if missing_path(tok, root):
            missing_paths.append(tok)
    results.append(("경로", not missing_paths, "적힌 경로가 모두 있음" if not missing_paths
                    else "없는 경로: " + ", ".join(missing_paths[:8])))

    found = [name for name, pat in SECRET_PATTERNS if re.search(pat, text)]
    results.append(("비밀값", not found, "패턴 없음" if not found else "의심 패턴: " + ", ".join(found)))
    return all(ok for _, ok, _ in results), results


def cmd_check(args):
    root = Path(args.project).resolve()
    target = root / FILE
    if not target.exists():
        print(f"[error] {target} 없음. 먼저 new를 돌린다.")
        return 2
    ok, results = check_text(target.read_text(encoding="utf-8"), root)
    for name, passed, msg in results:
        print(f"{'통과' if passed else '실패'}  {name}: {msg}")
    print("[ok] 검사 통과" if ok else "[fail] 실패한 항목을 고친 뒤 다시 돌린다")
    return 0 if ok else 1


def fmt_elapsed(seconds):
    m = int(seconds // 60)
    d, m = divmod(m, 60 * 24)
    h, m = divmod(m, 60)
    return (f"{d}일 " if d else "") + (f"{h}시간 " if h or d else "") + f"{m}분"


def cmd_resume(args):
    root = Path(args.project).resolve()
    target = root / FILE
    if not target.exists():
        print(f"[error] {target} 없음. 이어 갈 인계가 없다.")
        return 2
    text = target.read_text(encoding="utf-8")
    m = META_RE.search(text)
    meta = json.loads(m.group(1)) if m else {}
    print(f"인계 파일: {target}")
    if "created" in meta:
        created = datetime.fromisoformat(meta["created"])
        print(f"작성: {meta['created']} (지금부터 {fmt_elapsed((now() - created).total_seconds())} 전)")
    g = git_facts(root)
    if g is None or not meta.get("head"):
        print("git 비교: 할 수 없음 (" + ("저장소 아님" if g is None else "기록된 커밋 없음") + ")")
    else:
        rec_branch, rec_head = meta.get("branch"), meta["head"]
        same = "같음" if rec_branch == g["branch"] else "다름"
        print(f"브랜치: 기록 `{rec_branch}` / 지금 `{g['branch']}` ({same})")
        if git(root, "cat-file", "-e", f"{rec_head}^{{commit}}") is None:
            print(f"HEAD: 기록된 커밋 `{rec_head[:7]}`을 찾을 수 없음 (rebase·reset 등)")
        else:
            ahead = git(root, "rev-list", "--count", f"{rec_head}..HEAD")
            behind = git(root, "rev-list", "--count", f"HEAD..{rec_head}")
            print(f"HEAD: 기록 `{rec_head[:7]}` → 지금 `{(g['head'] or '')[:7]}`"
                  f" · 이후 커밋 {ahead}개" + (f" · 기록 쪽에만 있는 커밋 {behind}개" if behind != "0" else ""))
            changed = [l for l in (git(root, "diff", "--name-only", rec_head) or "").splitlines() if l]
            own = (FILE, ARCHIVE + "/")  # 이 스킬이 만든 파일은 빼고 센다
            changed = [c for c in changed if not c.startswith(own)]
            untracked = [s[3:] for s in g["status"] if s.startswith("??") and not s[3:].startswith(own)]
            print(f"기록 이후 바뀐 파일 (커밋+미커밋, {FILE} 제외): {len(changed)}개"
                  + (f" · 새 파일(추적 안 됨) {len(untracked)}개" if untracked else ""))
            for c in (changed + untracked)[:20]:
                print(f"  - {c}")
    print("\n----- " + FILE + " -----")
    print(text)
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("new", "check", "resume"):
        p = sub.add_parser(name)
        p.add_argument("--project", default=".")
        if name == "new":
            p.add_argument("--sessions-dir", help="세션 기록 폴더 (기본: ~/.claude/projects/<프로젝트>)")
    args = ap.parse_args()
    return {"new": cmd_new, "check": cmd_check, "resume": cmd_resume}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
