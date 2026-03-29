# JiTCatch

**AI가 코드 리뷰 전에 버그를 잡아주는 "잡는 테스트" 자동 생성기**

[![Python 3.10+](https://img.shields.io/badge/python-3.10+-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![GitHub Actions](https://img.shields.io/badge/CI-GitHub_Actions-2088FF?logo=github-actions)](action.yml)
[![Tests](https://img.shields.io/badge/tests-291%20passed-brightgreen)]()
[![Coverage](https://img.shields.io/badge/coverage-86%25-green)]()

> Meta의 **JiTTests** (FSE 2026) 논문을 구현한 **최초의 오픈소스 프로젝트**

[English](README.md)

---

## 왜 JiTCatch인가?

모든 개발자가 겪는 상황: PR이 승인되고, 머지되고, 배포된 후에야 뭔가가 깨진 걸 발견합니다. 기존 테스트는 **아무도 그 시나리오에 대한 테스트를 안 썼기 때문에** 잡지 못했습니다.

JiTCatch는 코드 변경이 버그를 만들면 **자동으로 실패하는 테스트를 생성**해서 이 문제를 해결합니다. 수동 테스트 작성 불필요. 프로덕션 장애를 기다릴 필요 없음.

**Meta의 실제 결과** (Facebook, Instagram, WhatsApp, Messenger 규모):
- 기존 테스트 대비 **4배** 버그 탐지
- 우연한 실패 대비 **20배** 탐지
- 리뷰어 부담 **70%** 감소
- 뮤턴트 킬 비율 **15%** (커버리지 기반 2.4%의 6배)

*출처: [arXiv:2601.22832](https://arxiv.org/abs/2601.22832), FSE 2026 Industry Track*

---

## "잡는 테스트"란?

일반 테스트와 **완전히 반대되는 개념**입니다:

| | 일반 테스트 | 잡는 테스트 (JiTCatch) |
|---|---|---|
| **목표** | 현재 통과, 미래 회귀 잡기 | **현재 실패, 지금 버그 잡기** |
| **생성 시점** | 개발자가 수동 작성 | **PR 올릴 때 AI가 자동 생성** |
| **수명** | 영구 (계속 유지보수) | **임시 (리뷰 후 삭제)** |
| **기준** | 개발자가 정한 기대값 | **이전 버전의 동작** |
| **초점** | 코드 커버리지 | **버그 탐지 (뮤테이션 기반)** |

```
이전 버전 (PR 전):  테스트 통과  -->  원래 동작은 정상
현재 버전 (PR 후):  테스트 실패  -->  변경이 뭔가 깨뜨렸다!
```

잡는 테스트는 **이전 버전에서 통과**하지만 **현재 변경에서 실패**합니다 — 변경이 관찰 가능한 동작을 깨뜨렸다는 수학적 증명입니다.

---

## 작동 방식

```
                         PR 제출
                           |
                           v
              [1] Diff 파싱 (Tree-sitter AST)
                   변경된 함수 추출
                           |
                           v
              [2] 뮤턴트 생성 (LLM)
                   현실적 버그 변형 코드 생성
                           |
                           v
              [3] 잡는 테스트 생성 (LLM)
                   각 뮤테이션을 잡는 테스트 작성
                           |
                           v
              [4] 이중 실행
                   이전 버전에서 실행 --> 반드시 통과
                   현재 버전에서 실행 --> 실패하면 버그 후보
                           |
                           v
              [5] 3층 평가 (Meta 아키텍처 기반)
                   1층: RubFake (규칙 기반 필터링)
                   2층: TP-Prob (LLM 확률 점수)
                   3층: 시맨틱 정합성 검증
                           |
                           v
              [6] 결과 보고
                   PR 코멘트 + JSON 리포트 + 콘솔 출력
```

### 6단계 파이프라인 상세

**1단계 — Diff 파싱**: Tree-sitter AST로 변경된 파일과 함수를 추출합니다. 노이즈 파일(lockfile, 이미지, 테스트, 설정)은 자동 필터링. Python, JavaScript, TypeScript 지원.

**2단계 — 뮤턴트 생성**: LLM이 변경된 코드의 현실적 버그 변형을 만듭니다. 실제 개발자가 실수로 만들 수 있는 버그: 연산자 교체, off-by-one, null 체크 제거, 조건 반전 등. (총 10종 뮤테이션)

**3단계 — 잡는 테스트 생성**: LLM이 ��� 뮤턴트를 잡는 테스트를 작성합니다. 이전 버전의 동작을 검증하는 테스트 — 새 코드에서 실패하면 버그가 있다는 뜻입니다.

**4단계 — 이중 실행**: 각 테스트를 두 번 실행합니다 — 이전 버전에서 (반드시 통과), 현재 버전에서 (실패하면 catch 후보). "회귀 오라클" — 이전 버전의 동작을 기준으로 사용.

**5단계 — 3층 평가**: Meta 아키텍처에서 영감을 받은 거짓양성 필터링:
- **1층 (RubFake)**: 규칙 기반 안티패턴 탐지 — 위험한 코드, 깨지기 쉬운 테스트, 인프라 오류 (19개 패턴 카테고리)
- **2층 (TP-Prob)**: LLM이 실패가 진짜 버그일 확률(0.0-1.0)을 평가
- **3층 (시맨틱)**: LLM이 테스트가 실제 코드 변경과 논리적으로 맞는지 검증

**6단계 — 보고**: PR 코멘트로 결과 게시 — 심각도, 신뢰도, 생성된 테스트 코드, 실패 출력 포함.

---

## 빠른 시작

### 방법 1: GitHub Action (팀 추천)

```yaml
# .github/workflows/jitcatch.yml
name: JiTCatch
on:
  pull_request:
    types: [opened, synchronize]

jobs:
  catch-bugs:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0  # 이전 버전 비교를 위해 필수

      - uses: wjddusrb03/jitcatch@v1
        with:
          llm_provider: claude          # 또는 "openai"
          api_key: ${{ secrets.ANTHROPIC_API_KEY }}
          language: auto                # 변경 파일에서 자동 감지
          test_framework: auto          # 자동 감지 (pytest/jest/vitest)
          max_mutants: 3                # 함수당 최대 뮤턴트 수
          max_tests: 10                 # 최대 생성 테스트 수
          confidence_threshold: 0.7     # 보고 최소 신뢰도
          comment_on_pr: true           # PR 코멘트로 결과 게시
          fail_on_catch: false          # true면 버그 발견 시 머지 차단
```

### 방법 2: CLI 도구 (개인 개발자)

```bash
# 선호하는 LLM 프로바이더로 설치
pip install jitcatch[claude]     # Claude (Anthropic)
pip install jitcatch[openai]     # OpenAI
pip install jitcatch[all]        # 둘 다

# API 키 설정
export ANTHROPIC_API_KEY=sk-ant-...

# 빠른 검사: 커밋 안 된 변경사항 스캔
jitcatch check .

# 전체 실행: 특정 diff 분석
git diff main...feature > changes.patch
jitcatch run --diff-file changes.patch --repo-path .

# 전체 옵션
jitcatch run \
  --diff-file changes.patch \
  --repo-path . \
  --provider claude \
  --language python \
  --test-framework pytest \
  --max-mutants 5 \
  --max-tests 15 \
  --confidence-threshold 0.8 \
  --output-json report.json

# 시스템 정보 확인
jitcatch info
```

### 방법 3: Python 라이브러리 (커스텀 통합)

```python
from jitcatch.core import run_on_diff_string
from jitcatch.models import Config

# 간단한 사용법
diff = open("changes.patch").read()
report = run_on_diff_string(
    diff_text=diff,
    repo_path=".",
    api_key="sk-ant-...",
    provider="claude",
    max_tests=10,
)

print(f"{report.bugs_found}개 잠재적 버그 발견")
for catch in report.catches:
    print(f"  [{catch.severity.value.upper()}] {catch.target_function}")
    print(f"    파일: {catch.target_file}")
    print(f"    신뢰도: {catch.confidence:.0%}")
    print(f"    설명: {catch.description}")
```

---

## 출력 예시

### GitHub PR 코멘트

> ## :dart: JiTCatch: 2개 잠재적 버그 발견
>
> | 항목 | 값 |
> |---|---|
> | 생성된 테스트 | 8 |
> | 잡는 테스트 | 2 |
> | 필터링된 거짓양성 | 3 |
> | 소요시간 | 45.2초 |
>
> ### :orange_circle: 버그 1: `calculate` in `src/utils.py`
> **심각도**: HIGH
> **신뢰도**: 92%
> **설명**: Off-by-one 에러 — 경계값 변경 후 `calculate(0, 0)`이 0 대신 1을 반환합니다.

---

## 뮤테이션 종류

JiTCatch는 10종의 현실적 뮤테이션을 생성합니다:

| 타입 | 예시 | 시뮬레이션하는 버그 |
|---|---|---|
| `operator_swap` | `a + b` -> `a - b` | 잘못된 연산 |
| `null_check_removal` | `if x is None` 제거 | NullPointerException |
| `boundary_change` | `x > 0` -> `x >= 0` | Off-by-one |
| `return_value_change` | `return result` -> `return None` | 잘못된 반환값 |
| `condition_flip` | `if valid` -> `if not valid` | 조건 반전 |
| `exception_removal` | `try/except` 제거 | 미처리 예외 |
| `argument_swap` | `func(a, b)` -> `func(b, a)` | 인자 혼동 |
| `off_by_one` | `range(n)` -> `range(n+1)` | 루프 경계 오류 |
| `type_change` | `int(x)` -> `str(x)` | 타입 불일치 |
| `default_value_change` | `def f(x=0)` -> `def f(x=1)` | 잘못된 기본값 |

---

## 지원 언어 & 프레임워크

| 언어 | 파일 확장자 | 테스트 프레임워크 | AST 파서 |
|---|---|---|---|
| Python | `.py` | pytest | Tree-sitter |
| JavaScript | `.js`, `.jsx` | Jest, Vitest | Tree-sitter |
| TypeScript | `.ts`, `.tsx` | Jest, Vitest | Tree-sitter |

---

## 경쟁 도구 비교

| 기능 | JiTCatch | Qodo Cover | Diffblue | Mutahunter |
|---|---|---|---|---|
| **테스트 철학** | 잡는 (실패 설계) | 방어 (통과 설계) | 방어 | 뮤테이션만 |
| **트리거** | PR diff | 수동/CI | 수동/CI | PR diff |
| **뮤테이션 기반** | O | X | X | O |
| **3층 평가** | O | X | X | X |
| **임시 테스트** | O (커밋 안 됨) | X | X | X |
| **이중 실행** | O (이전 vs 현재) | X | X | 부분적 |
| **GitHub Action** | O | O | X | O |
| **언어** | Python, JS, TS | 12+ | Java, Python | 범용 |
| **오픈소스** | MIT | 부분 | 상용 | MIT |

---

## 참고 논문

이 프로젝트는 다음 논문의 핵심 개념을 구현합니다:

**"Just-in-Time Catching Test Generation at Meta"** (FSE 2026)
- 논문: [arXiv:2601.22832](https://arxiv.org/abs/2601.22832)
- 블로그: [Meta Engineering — The Death of Traditional Testing](https://engineering.fb.com/2026/02/11/developer-tools/the-death-of-traditional-testing-agentic-development-jit-testing-revival/)

JiTCatch는 Meta와 무관합니다. 공개된 논문에서 영감을 받은 독립적인 오���소스 구현입니다.

---

## 알려진 제약사항

- **LLM 비용**: PR당 4-8회 LLM API 호출. 예상 비용: Claude Sonnet 기준 PR당 ~$0.02-0.10.
- **언어 지원**: 현재 Python, JavaScript, TypeScript만 지원. 추가 언어 계획 중.
- **Git 의존**: `git` 설치 필요, 최소 2개 이상의 커밋이 있어야 합니다 (이전 버전 비교용).
- **테스트 러너**: CI 환경에 `pytest` (Python) 또는 `npx jest/vitest` (JS/TS) 설치 필요.
- **거짓양성**: 보고된 catch의 ~20%는 거짓양성일 수 있습니다 (3층 필터 없이는 ~80%).

---

## 기여 & 피드백

이것은 Meta JiTTests의 **최초 오픈소스 구현**입니다. 여러분의 피드백이 큰 도움이 됩니다!

- **버그 발견?** diff와 에러 출력을 포함해서 [이슈를 열어주세요](https://github.com/wjddusrb03/jitcatch/issues).
- **거짓양성?** 생성된 테스트와 실제 코드 변경을 공유해주세요 — 평가 파이프라인 개선에 도움됩니다.
- **기능 요청?** 사용 사례를 설명하는 이슈를 열어주세요.
- **기여하고 싶다면?** PR 환영합니다!

JiTCatch가 실제 버그를 잡는 데 도움이 됐다면 알려주세요!

---

## 라이선스

MIT License. [LICENSE](LICENSE) 참조.
