# 참고: LangGraph — 상태·노드·엣지와 체크포인트·interrupt (수업 4장)

- 출처 1: `docs/lectures/04장_랭그래프_코드설명_261108version.pdf` (51쪽, 2026-11-08판). 쪽 번호는 PDF 쪽 기준.
  - 4쪽 코드 점검 결과, 5쪽 체크리스트 10가지, 13~19쪽 1부(State·Node·Edge), 21~36쪽 연습 1(Tool·Memory·HITL·Time Travel), 38~44쪽 연습 2(구조화 출력·라우팅·평가 루프), 46~47쪽 `create_agent`, 49쪽 자주 만나는 오류 8개, 50쪽 제출 전 점검
- 출처 2: `docs/lectures/개념이해_LangGraph.pdf` (15쪽, 이미지라 슬라이드를 보고 정리). 비유 위주의 개념 설명.
- 주의: 수업 예제는 펫마켓 상담원·코랩·`ChatOllama(qwen2.5:3b)` 기준이다. 아래 코드는 **우리 프로젝트용으로 줄인 예시**다. 우리 LLM은 Gemini(`docs/planning/결정사항/기술스택.md`).
- 우리 파일: `graph/state.py`, `graph/reminder_flow.py`(플로우 A), `graph/measurement_flow.py`(플로우 B). 규칙은 `.claude/rules/graph.md`, 설계는 `docs/planning/기획서.md` 9장.

## 한 문장 요약 (개념이해 3쪽)
**상태는 흐르고, 노드는 처리하고, 엣지는 방향을 정한다.**
- for 루프 방식의 한계(개념이해 2쪽): 분기 폭발(if/elif 누더기), 중간 저장 불가(끊기면 처음부터), 되감기 불가.
- LangGraph: 그림으로 흐름이 보이고, 체크포인트로 저장·이어하기, 시간 여행으로 과거에서 새 가지 만들기.
- "길을 외워 운전하던 방식에서 내비게이션을 켜는 것으로 바뀐다."

## 1부 — State · Node · Edge (04장 13~19쪽)

| 개념 | 뜻 | 지킬 것 |
|---|---|---|
| State | 노드들이 함께 보는 데이터. `TypedDict` | 리듀서가 없는 필드는 **덮어쓰기**, `messages`는 `Annotated[list, add_messages]`로 **이어 붙이기** |
| Node | 상태를 받아 **갱신분 dict만** 돌려주는 평범한 파이썬 함수 | `return state`(전체) 금지 → 메시지가 두 배로 늘어남. 다음 노드는 노드가 정하지 않는다 |
| Edge | 다음 노드가 누구인지 정하는 연결 | 조건 엣지 = 상태를 읽고 다음 노드 이름을 고르는 if문 |
| compile | 설계도(builder)를 실행 가능한 그래프로 | 바꾸려면 설계도를 고쳐 다시 compile |

```python
class State(TypedDict):
    messages: Annotated[list, add_messages]   # 이어 붙이기
    login_name: str                           # 덮어쓰기

builder = StateGraph(State)
builder.add_node("chatbot", chatbot)
builder.add_edge(START, "chatbot")
builder.add_edge("chatbot", END)
graph = builder.compile()
print(graph.get_graph().draw_mermaid())       # 그림부터 확인하는 습관
```
- 리듀서는 그래프 밖에서도 직접 불러 확인할 수 있다(14쪽). 이해 못 하면 "메시지가 사라짐/두 배" 오류를 못 잡는다.

## 연습 1 — 에이전트에 장치 4개 붙이기 (04장 21~36쪽, 개념이해 7~11쪽)

| 장치 | 핵심 코드 | 한 줄 뜻 |
|---|---|---|
| 도구 | `bind_tools` + `ToolNode` + `tools_condition` | 3장의 for+if+실행+tool 메시지가 노드 2개·엣지 3개로 정리 |
| 기억 | `checkpointer` + `thread_id` | thread_id = 게임의 **세이브 슬롯**. 노드가 끝날 때마다 자동 저장 |
| 승인(HITL) | `interrupt()` + `Command(resume=...)` | 멈춘 시점의 상태를 저장하고 기다린다 |
| 되감기 | `get_state_history` + `invoke(None, 과거 config)` | 과거 체크포인트에서 **새 가지**를 만든다(원래 경로는 남음) |

- **권한은 코드로**(22쪽): `get_my_orders`에는 고객 ID 인자가 없다. 로그인 ID는 모델이 바꾸지 못한다. 서버가 아는 값(로그인 이름 등)은 State 필드에 둔다(34쪽).
- 도구는 에이전트에 붙이기 전에 `.invoke()`로 먼저 확인 → 문제를 "도구 vs 모델"로 나눌 수 있다(23쪽).
- 배선에서 자주 틀리는 곳(26쪽): 도구 노드 이름은 `tools`, 조건 엣지 누락, `tools → chatbot` 되돌아가는 엣지 누락.

```python
memory = InMemorySaver()                      # MemorySaver는 옛 별칭
app = builder.compile(checkpointer=memory)
cfg = {"configurable": {"thread_id": "A"}}

# 도구 안에서 멈추기 — 부작용(실제 변경)은 반드시 interrupt 뒤에
decision = interrupt({"question": "정말 취소할까요?"})
if decision != "yes":
    return "승인하지 않았습니다."
# ... 여기서부터 실제 변경

app.invoke(Command(resume="yes"), cfg)        # 사람의 답을 들고 재개
```
- **재개하면 노드가 처음부터 다시 실행된다**(31쪽). interrupt 앞에 부작용(알림 전송, DB 쓰기)을 두면 두 번 실행된다.
- `version="v2"`로 부르면 결과가 `GraphOutput(value, interrupts)` 형식(33쪽).

## 연습 2 — 흐름은 코드가 정한다 (04장 38~44쪽, 개념이해 12~13쪽)
- **구조화 출력**: `llm.with_structured_output(Route)`, `Literal`로 선택지 제한, `Field(description=)`이 모델이 보는 기준.
- **분류는 LLM, 분기는 코드**: `classify` 노드는 `kind`만 반환하고, `pick()`은 LLM 없는 dict lookup으로 다음 노드 이름을 고른다.
- **평가 루프(Evaluator-Optimizer)**: 실패를 예외가 아니라 "다음 실행에 쓸 피드백"으로 돌려준다. `round`는 전역변수가 아니라 State에, **상한(예: 3회) 필수**.
- `invoke`는 최종 상태, `stream(stream_mode="updates")`는 "어떻게 도달했는지"를 보기 좋다.
- **어디까지 LLM에게 맡길까**(개념이해 12쪽): 자율성이 높을수록 유연하지만 비용과 예측 불가능성이 커진다. **왼쪽(단순한 통제)에서 시작해 필요할 때만 오른쪽으로.**
- **순서를 미리 알면 워크플로(라우터), 모르면 에이전트(루프)**(개념이해 13쪽).
- 멀티 에이전트: 에이전트 하나가 큰 그래프의 단일 노드(서브그래프)가 된다(개념이해 14쪽).

## create_agent (04장 46~47쪽)
- `create_react_agent`는 deprecated, 새 코드는 `langchain.agents.create_agent` 권장. HITL은 `HumanInTheLoopMiddleware(interrupt_on={...})`(checkpointer 필요).
- 간단한 표준 에이전트는 `create_agent`, **흐름 자체가 설계 대상이면 StateGraph를 직접** 만든다.

## 강의 체크리스트 10가지 (04장 5쪽)
1. State = TypedDict + reducer 2. Node는 갱신분만 반환 3. ToolNode 이름은 `tools` 4. tools → chatbot 되돌아가기 5. checkpointer + thread_id 6. **interrupt 뒤에 부작용 코드** 7. 로그인/권한 정보는 코드·상태에 8. 구조화 출력은 schema로 제한 9. **loop에는 반드시 종료 상한** 10. 신규 에이전트는 create_agent

## 자주 만나는 오류 (04장 49쪽)
| 증상 | 원인 |
|---|---|
| 메시지가 1개만 남음 | messages reducer 누락 |
| 메시지가 두 배 | Node가 전체 state 반환 |
| 도구 실행 후 답이 없음 | tools → chatbot 엣지 누락 |
| 기억이 안 이어짐 | checkpointer 또는 thread_id |
| interrupt에서 오류 | checkpointer 없이 compile |
| 루프가 안 끝남 | round/recursion 상한 없음 |
| router에서 unknown node | 조건 함수가 실제 노드 이름을 반환하는지 |

## 우리 프로젝트에 적용할 점
- **우리 플로우는 "순서를 미리 아는" 워크플로**다. 그래서 대화(도구 선택)는 `run_agent` 루프, 알림·판정 흐름은 StateGraph를 **직접** 만든다(`create_agent`를 쓰지 않음 — 흐름이 설계·발표 설명 대상이므로). 발표 "기술 선택 이유"에 개념이해 12~13쪽 논리를 쓴다.
- 플로우 A(복약): `send_reminder` → `wait_check`(interrupt) → 조건 엣지(`복용함` / `무응답 1회 → send_reminder` / `무응답 2회 → notify_guardian → record_missed`). **전송 노드와 interrupt 노드를 분리**해야 재개 때 디스코드가 두 번 안 간다(체크리스트 6번).
- 플로우 B(측정): `judge`(규칙 코드, LLM 아님) → 조건 엣지(`정상 save` / `범위 밖 save → explain` / `오류 의심 interrupt → judge` / `위험 emergency`). 재측정 횟수는 State 필드로 **1회 상한**(체크리스트 9번). 분기 함수는 수업의 `pick()`처럼 LLM 없는 lookup.
- `thread_id`: 복약은 `YYYY-MM-DD-slot`, 측정은 `YYYY-MM-DD-measure-N` (`.claude/rules/graph.md`).
- 환자 ID는 State나 도구 인자가 아니라 `config.PATIENT_ID`(체크리스트 7번과 같은 원리).
- 테스트: 노드 함수는 그래프 없이 직접 호출해 확인(15쪽처럼), 그래프는 `draw_mermaid()` 그림을 발표 자료「알고리즘 설계」에 쓴다.
- 수업과 다른 점: `ChatOllama` → `ChatGoogleGenerativeAI`. 그래프 코드는 그대로(04장 9쪽 "모델은 바꿔 끼워도 그래프 코드는 그대로").
