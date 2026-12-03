"""플로우 A: 복약 알림 → 대기 → (복용 기록 | 재알림 | 보호자 알림 후 놓침 기록).

화면(app.py)은 start_reminder와 resume_reminder만 부른다.
"""

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command, interrupt

from db.database import get_dose, record_dose
from graph.state import ReminderState
from notify.discord_notify import send_discord
from notify.messages import MESSAGES

MAX_NO_REPLY = 2  # 무응답 1회 → 재알림, 2회 → 보호자 알림


def _already_taken(state: ReminderState) -> bool:
    """이 시간대의 약이 이미 복용으로 기록됐는지 본다.

    Args:
        state: 플로우 상태.

    Returns:
        taken 또는 late 기록이 있으면 True.
    """
    dose = get_dose(state["dose_date"], state["slot"])
    return dose is not None and dose["status"] != "missed"


def _reminder_kind(no_reply_count: int) -> str:
    """무응답 횟수에 맞는 알림 종류를 고른다.

    Args:
        no_reply_count: 지금까지 무응답 횟수.

    Returns:
        처음이면 "reminder", 그다음은 "retry".
    """
    return "reminder" if no_reply_count == 0 else "retry"


def send_reminder(state: ReminderState) -> dict:
    """본인에게 복약 알림을 보낸다. 실패해도 흐름은 계속한다(화면 알림은 뜬다).

    Args:
        state: 플로우 상태.

    Returns:
        바꿀 상태 없음.
    """
    send_discord("patient", _reminder_kind(state["no_reply_count"]))
    return {}


def wait_check(state: ReminderState) -> dict:
    """응답을 기다린다. 재개하면 이 노드가 처음부터 다시 돌기 때문에 전송은 두지 않는다.

    Args:
        state: 플로우 상태.

    Returns:
        answer와, 무응답이면 늘어난 no_reply_count.
    """
    count = state["no_reply_count"]
    reply = interrupt({"message": MESSAGES[_reminder_kind(count)], "no_reply_count": count})
    # 왜 DB도 보나: 채팅의 복약 도구가 이미 기록했는데 보호자에게 알리면 안 된다
    if reply == "taken" or _already_taken(state):
        return {"answer": "taken"}
    # "taken"이 아닌 값은 모두 무응답으로 본다. 확실하지 않으면 복용으로 기록하지 않는다
    return {"answer": "no_reply", "no_reply_count": count + 1}


def record_taken(state: ReminderState) -> dict:
    """복용으로 기록한다. 이미 기록돼 있으면 record_dose가 그대로 둔다.

    Args:
        state: 플로우 상태.

    Returns:
        바꿀 상태 없음.
    """
    record_dose(state["dose_date"], state["slot"], "taken")
    return {}


def notify_guardian(state: ReminderState) -> dict:
    """보호자(가상)에게 모의 알림을 보낸다.

    Args:
        state: 플로우 상태.

    Returns:
        바꿀 상태 없음.
    """
    send_discord("guardian", "guardian")
    return {}


def record_missed(state: ReminderState) -> dict:
    """놓침으로 기록한다. 나중에 "먹었어"라고 하면 늦게 복용(late)이 된다.

    Args:
        state: 플로우 상태.

    Returns:
        바꿀 상태 없음.
    """
    record_dose(state["dose_date"], state["slot"], "missed")
    return {}


def route_start(state: ReminderState) -> str:
    """이미 먹은 약은 알리지 않는다(다시 먹게 만들 수 있다).

    Args:
        state: 플로우 상태.

    Returns:
        다음 노드 이름.
    """
    return END if _already_taken(state) else "send_reminder"


def route_after_wait(state: ReminderState) -> str:
    """대기 결과로 다음 노드를 고른다. LLM 없이 코드가 정한다.

    Args:
        state: 플로우 상태.

    Returns:
        다음 노드 이름.
    """
    if state["answer"] == "taken":
        return "record_taken"
    if state["no_reply_count"] < MAX_NO_REPLY:
        return "send_reminder"
    return "notify_guardian"


def build_reminder_graph() -> CompiledStateGraph:
    """플로우 A 그래프를 만든다. interrupt를 쓰려면 체크포인터가 필요하다.

    Returns:
        컴파일한 그래프.
    """
    builder = StateGraph(ReminderState)
    for node in (send_reminder, wait_check, record_taken, notify_guardian, record_missed):
        builder.add_node(node.__name__, node)
    builder.add_conditional_edges(START, route_start, ["send_reminder", END])
    builder.add_edge("send_reminder", "wait_check")
    builder.add_conditional_edges(
        "wait_check", route_after_wait, ["record_taken", "send_reminder", "notify_guardian"]
    )
    builder.add_edge("notify_guardian", "record_missed")
    builder.add_edge("record_taken", END)
    builder.add_edge("record_missed", END)
    return builder.compile(checkpointer=InMemorySaver())


reminder_graph = build_reminder_graph()


def _config(dose_date: str, slot: str) -> RunnableConfig:
    """복약 1회마다 따로 쓰는 thread_id 설정을 만든다.

    Args:
        dose_date: 복약 날짜 "YYYY-MM-DD".
        slot: 복용 시간대.

    Returns:
        그래프 실행 설정.
    """
    return {"configurable": {"thread_id": f"{dose_date}-{slot}"}}


def _waiting_info(result: dict) -> dict | None:
    """실행 결과에서 대기 정보를 꺼낸다.

    Args:
        result: 그래프 실행 결과.

    Returns:
        message와 no_reply_count를 담은 dict. 플로우가 끝났으면 None.
    """
    interrupts = result.get("__interrupt__")
    return interrupts[0].value if interrupts else None


def is_waiting(dose_date: str, slot: str) -> bool:
    """이 복약 알림이 응답을 기다리는 중인지 본다.

    Args:
        dose_date: 복약 날짜 "YYYY-MM-DD".
        slot: 복용 시간대. "morning" 또는 "evening".

    Returns:
        interrupt에서 멈춰 있으면 True.
    """
    return bool(reminder_graph.get_state(_config(dose_date, slot)).next)


def start_reminder(dose_date: str, slot: str) -> dict | None:
    """복약 시각이 되면 부른다. 알림을 보내고 응답 대기 상태로 멈춘다.

    Args:
        dose_date: 복약 날짜 "YYYY-MM-DD".
        slot: 복용 시간대. "morning" 또는 "evening".

    Returns:
        화면에 띄울 대기 정보(message, no_reply_count). 이미 먹었으면 None.
    """
    state: ReminderState = {
        "dose_date": dose_date, "slot": slot, "no_reply_count": 0, "answer": "",
    }
    return _waiting_info(reminder_graph.invoke(state, _config(dose_date, slot)))


def resume_reminder(dose_date: str, slot: str, reply: str) -> dict | None:
    """대기 중인 알림에 응답(또는 시간 경과)을 넣는다.

    Args:
        dose_date: 복약 날짜 "YYYY-MM-DD".
        slot: 복용 시간대. "morning" 또는 "evening".
        reply: "taken"(먹었어) 또는 "no_reply"(30분 동안 응답 없음).

    Returns:
        다시 대기하면 대기 정보. 플로우가 끝났거나 대기 중이 아니면 None.
    """
    if not is_waiting(dose_date, slot):
        return None
    result = reminder_graph.invoke(Command(resume=reply), _config(dose_date, slot))
    return _waiting_info(result)
