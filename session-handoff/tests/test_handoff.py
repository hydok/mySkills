#!/usr/bin/env python3
"""가짜 git 저장소와 가짜 세션 기록으로 handoff.py의 숫자와 검사를 확인한다.

실행: python3 -I tests/test_handoff.py
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPT = HERE.parent / "scripts" / "handoff.py"
sys.path.insert(0, str(SCRIPT.parent))
import handoff  # noqa: E402

checks = 0


def eq(name, got, want):
    global checks
    checks += 1
    if got != want:
        print(f"FAIL {name}: got {got!r}, want {want!r}")
        sys.exit(1)


def run(root, *args):
    r = subprocess.run([sys.executable, "-I", str(SCRIPT), *args, "--project", str(root)],
                       capture_output=True, text=True)
    return r.returncode, r.stdout + r.stderr


def git(root, *args):
    subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@example.com",
                    *args], check=True, capture_output=True)


def call(mid, rid, inp, cw, cr, model="claude-x"):
    return {"type": "assistant", "requestId": rid,
            "message": {"id": mid, "model": model,
                        "usage": {"input_tokens": inp, "cache_creation_input_tokens": cw,
                                  "cache_read_input_tokens": cr, "output_tokens": 5}}}


def write_jsonl(path, records, mtime):
    path.write_text("\n".join(json.dumps(r) for r in records) + "\n", encoding="utf-8")
    os.utime(path, (mtime, mtime))


FILLED = {
    "목표": "로그인에 매직 링크를 붙인다. `main`에는 직접 푸시하지 않는다.",
    "현재 상태": "- [V] `src/app.py` 에 라우트 추가\n- [?] 테스트 안 돌림",
    "결정과 이유": "- [V] 토큰 만료 15분 — 메일 지연을 고려",
    "버린 방법": "- [V] 세션 쿠키 재사용 — `origin/main` 정책과 충돌",
    "남은 질문": "없음",
    "다음 할 일": "1. `src/app.py:3` 에서 검증 추가, 그다음 `python3 -m pytest tests`",
    "참고": "- `os.path` 사용 규칙은 `README.md` 참고",
}


def fill(text, values):
    for name, body in values.items():
        text = re.sub(rf"(## {name}\n\n)<!-- TODO.*?-->", lambda m: m.group(1) + body, text)
    return text


with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp)
    root = tmp / "proj"
    (root / "src").mkdir(parents=True)
    (root / "src" / "app.py").write_text("a\nb\nc\n")
    (root / "README.md").write_text("r\n")
    git(root, "init", "-q", "-b", "main")
    git(root, "add", ".")
    git(root, "commit", "-q", "-m", "init")
    (root / "src" / "app.py").write_text("a\nB\nc\nd\n")  # +2 −1, 커밋 안 함

    # 세션 기록: old는 먼저, cur는 나중 (cur = 지금 세션)
    sd = tmp / "sessions"
    sd.mkdir()
    t = time.time()
    compact_old = {"type": "system", "subtype": "compact_boundary", "uuid": "c1"}
    write_jsonl(sd / "old.jsonl", [call("m1", "r1", 1, 2, 3), compact_old], t - 100)
    write_jsonl(sd / "cur.jsonl", [
        call("m1", "r1", 1, 2, 3),                       # 이어하기로 복사된 호출 → 빼고 셈
        compact_old,                                     # 복사된 압축 → 빼고 셈
        call("m2", "r2", 10, 20, 1000),
        call("m3", "r3", 7, 0, 2000), call("m3", "r3", 7, 0, 2000),  # 한 응답의 여러 줄
        {"type": "system", "subtype": "compact_boundary", "uuid": "c2", "compactMetadata": {"trigger": "auto"}},
        {"type": "system", "subtype": "compact_boundary", "uuid": "c3", "compactMetadata": {"trigger": "manual"}},
        call("m4", "r4", 5, 100, 300),
        call("s1", "s1", 0, 0, 0, model="<synthetic>"),  # 로컬 메시지 → 무시
        "not json",
    ], t)
    (sd / "cur.jsonl").write_text((sd / "cur.jsonl").read_text().replace('"not json"', "{broken"))
    os.utime(sd / "cur.jsonl", (t, t))

    s = handoff.session_facts(root, sd)
    eq("세션 파일", s["file"], "cur.jsonl")
    eq("API 호출 (복사·중복 줄·synthetic 제외)", s["calls"], 3)
    eq("압축 자동/수동 (복사 제외)", s["compactions"], {"auto": 1, "manual": 1})
    eq("현재 컨텍스트 = 마지막 실제 호출", s["context"], 405)

    g = handoff.git_facts(root)
    eq("브랜치", g["branch"], "main")
    eq("미커밋 상태 줄 (앞 공백 유지)", g["status"], [" M src/app.py"])
    eq("미커밋 줄 수", (g["added"], g["deleted"]), (2, 1))

    # new
    code, out = run(root, "new", "--sessions-dir", str(sd))
    eq("new 종료 코드", code, 0)
    text = (root / "HANDOFF.md").read_text()
    eq("사실 칸: 컨텍스트", "현재 컨텍스트 405 토큰 · 압축 2회 (자동 1, 수동 1) · API 호출 3회" in text, True)
    eq("사실 칸: 미커밋", "커밋 안 된 변경: 1개 (추적 파일 +2 −1줄)" in text, True)
    meta = json.loads(handoff.META_RE.search(text).group(1))
    eq("meta head", meta["head"], subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"],
                                                 capture_output=True, text=True).stdout.strip())

    # check: 빈 템플릿은 실패
    code, out = run(root, "check")
    eq("빈 템플릿 check 실패", code, 1)
    eq("빈칸 실패 표시", "실패  빈칸" in out, True)

    # check: 채우면 통과 (origin/main, os.path는 경로로 보지 않음)
    good = fill(text, FILLED)
    (root / "HANDOFF.md").write_text(good)
    code, out = run(root, "check")
    eq("채운 뒤 check 통과", code, 0)

    # check: 실패 사례 각각
    def failed(t):
        return [n for n, ok, _ in handoff.check_text(t, root)[1] if not ok]

    eq("표시 없는 항목", failed(good.replace("- [?] 테스트 안 돌림", "- 테스트 안 돌림")), ["[V]/[?] 표시"])
    eq("없는 경로", failed(good.replace("`README.md`", "`src/nope.py`")), ["경로"])
    eq("없는 루트 파일", failed(good.replace("`README.md`", "`NOPE.md`")), ["경로"])
    eq("슬래시 명령·보관 폴더는 경로 아님", failed(good + "\n`/compact` `/clear` `.handoffs/`\n"), [])
    eq("비밀값", failed(good.replace("없음", "token = abcdefgh12345678", 1)), ["비밀값"])
    eq("GitHub 토큰", failed(good + "\nghp_" + "a" * 36 + "\n"), ["비밀값"])
    eq("줄 수", failed(good + "\n" * 200), ["줄 수"])
    eq("다음 할 일 번호 없음", failed(good.replace("1. `src/app.py:3`", "`src/app.py:3`")), ["다음 할 일"])
    eq("빈 칸", failed(good.replace("## 남은 질문\n\n없음", "## 남은 질문\n")), ["칸"])

    # resume: 인계 뒤 커밋 1개 + 새 파일
    git(root, "add", "src/app.py")
    git(root, "commit", "-q", "-m", "work")
    (root / "src" / "new.py").write_text("x\n")
    code, out = run(root, "resume")
    eq("resume 종료 코드", code, 0)
    eq("resume 이후 커밋", "이후 커밋 1개" in out, True)
    eq("resume 바뀐 파일", "바뀐 파일 (커밋+미커밋, HANDOFF.md 제외): 1개 · 새 파일(추적 안 됨) 1개" in out, True)
    eq("resume 브랜치 같음", "(같음)" in out, True)
    eq("resume 파일 내용 출력", "## 다음 할 일" in out, True)

    # new 두 번째: 이전 파일은 .handoffs/로
    code, out = run(root, "new", "--sessions-dir", str(sd))
    eq("두 번째 new", code, 0)
    eq("보관 파일 1개", len(list((root / ".handoffs").glob("*-handoff.md"))), 1)

    # git 아닌 폴더
    plain = tmp / "plain"
    plain.mkdir()
    code, out = run(plain, "new", "--sessions-dir", str(tmp / "none"))
    eq("git 아님 new", code, 0)
    eq("git 아님 표시", "git: 저장소 아님" in (plain / "HANDOFF.md").read_text(), True)
    code, out = run(plain, "resume")
    eq("git 아님 resume", "git 비교: 할 수 없음 (저장소 아님)" in out, True)

print(f"PASS {checks} checks")
