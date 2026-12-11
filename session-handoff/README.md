# session-handoff

세션을 `/clear` 하기 전에 작업 상태를 `HANDOFF.md` 하나로 남기고, 새 세션에서 그 파일로 이어 갑니다.

- **사실은 스크립트가** 채웁니다: 브랜치, HEAD, 커밋 안 된 변경, 최근 커밋, 현재 컨텍스트 크기, 압축 횟수(자동/수동), API 호출 수
- **판단은 모델이** 씁니다: 목표, 결정과 이유, 버린 방법, 남은 질문, 다음 할 일. 항목마다 `[V]`(이번에 확인함) 또는 `[?]`(기억)
- **검사 스크립트가** 빈칸, 표시 없는 항목, 없는 경로, 비밀값, 150줄 초과를 막습니다
- **이어 갈 때** 기록 이후 커밋 수와 바뀐 파일 수를 보여 주고, 사용자가 진행하라고 할 때까지 멈춥니다

## 설치

```bash
npx skills add hydok/mySkills --skill session-handoff -a claude-code -g
```

## 사용

```
> 인계 남겨줘
```
`HANDOFF.md`가 생기고, 마지막에 `/clear`와 `/compact` 중 무엇을 쓸지 알려 줍니다. 그 명령은 직접 입력합니다.

새 세션에서:
```
> 이어서 하자
```

스크립트만 쓸 수도 있습니다.

```bash
python3 -I scripts/handoff.py new --project .     # 틀 만들기 (이전 파일은 .handoffs/로)
python3 -I scripts/handoff.py check --project .   # 검사 (실패하면 종료 코드 1)
python3 -I scripts/handoff.py resume --project .  # 기록 이후 바뀐 점 + 파일 내용
```

## HANDOFF.md 모양

```markdown
# 작업 인계

## 기록 (스크립트가 채움, 고치지 않는다)
- 작성: 2026-12-11 10:20 +0900
- 브랜치: `main` · HEAD `2a0c735`
- 커밋 안 된 변경: 2개 (추적 파일 +120 −4줄)
- 최근 커밋: ...
- 세션: `e38c….jsonl` · 현재 컨텍스트 208,123 토큰 · 압축 1회 (자동 1, 수동 0) · API 호출 412회

## 목표
## 현재 상태        ← - [V] / - [?]
## 결정과 이유      ← - [V] / - [?]
## 버린 방법        ← - [V] / - [?]  (가장 중요)
## 남은 질문
## 다음 할 일       ← 1. `파일:줄` + 실행할 명령
## 참고             ← 경로·URL만
```

## /compact와 다른 점

| | `/compact` | session-handoff |
|---|---|---|
| 결과 | 대화 안의 요약 | 프로젝트 안의 파일 |
| 누가 씀 | 모델이 전부 요약 | 사실은 스크립트, 판단만 모델 |
| 확인 | 무엇이 빠졌는지 알 수 없음 | 열어서 읽고 고칠 수 있음, 검사 스크립트 |
| 이어 가는 곳 | 같은 세션 | 새 세션, 다른 PC, 다른 에이전트 |

같은 일을 이어 가는 중이고 아직 압축한 적이 없다면 `/compact`로 충분합니다.

## 파일

```
session-handoff/
├── SKILL.md
├── README.md
├── scripts/
│   └── handoff.py        # new · check · resume
└── tests/
    └── test_handoff.py   # 가짜 git·세션 기록으로 33개 검증
```

`.handoffs/`(이전 인계 보관)를 git에 올리지 않으려면 `.gitignore`에 추가하세요.
