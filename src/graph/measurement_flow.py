"""플로우 B: 측정값 판정 → (저장 | 쉬운 설명 | 재측정 대기 | 응급 안내).

화면 쪽은 start_measurement와 resume_measurement만 부른다.
판정은 rules/health_rules.py의 코드가 하고, LLM은 "범위 밖" 설명만 한다.
"""

from itertools import count

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command, interrupt

from agent.llm import make_llm
from db.database import get_recent_bp_avg, save_measurement
from graph.state import MeasureState
from notify.discord_notify import send_discord
from rules import health_rules as rules
from sim.virtual_clock import clock

MAX_RETAKE = 1  # 재측정은 1회까지

RETAKE_REQUEST = "평소와 차이가 커서 측정 오류일 수 있어요. 5분 쉬었다가 다시 재 주세요."
STILL_SUSPECT = "다시 잰 값도 평소와 차이가 커요. 기록해 두었으니 진료 때 확인해 주세요."
FALLBACK_EXPLANATION = "진료 때 의사에게 이 기록을 보여 드리세요."
EXPLAIN_PROMPT = (
    "너는 측정 기록을 쉬운 말로 설명하는 도우미다. 판정은 이미 코드가 했으니 바꾸지 않는다. "
    "목표 범위를 벗어난 기록을 어르신도 알기 쉽게 두 문장 이내로 설명한다. "
    "진단, 원인 단정, 처방, 약 용량, 약을 바꾸라는 말은 하지 않는다. "
    "걱정되면 의사·약사와 상의하라고 안내한다."
)

_run_numbers = count(1)  # 측정 1회마다 다른 thread_id를 만들기 위한 번호


def _value_text(state: MeasureState) -> str:
    """측정값을 사람이 읽는 글로 바꾼다.

    Args:
        state: 플로우 상태.

    Returns:
        예: "혈압 138/86", "혈당 195".
    """
    if state["kind"] == "bp":
        return f"혈압 {state['systolic']}/{state['diastolic']}"
    return f"혈당 {state['glucose']}"


def _target_text(kind: str) -> str:
    """목표 범위 설명. 숫자는 규칙 파일의 상수를 그대로 쓴다.

    Args:
        kind: 측정 종류.

    Returns:
        목표 범위 글.
    """
    if kind == "bp":
        return f"{rules.BP_TARGET_SYS}/{rules.BP_TARGET_DIA} 미만"
    # 왜 "~"를 안 쓰나: 한 메시지에 두 번 나오면 화면(마크다운)이 그 사이에 취소선을 긋는다
    return f"{rules.GLUCOSE_LOW} 이상 {rules.GLUCOSE_HIGH} 이하"


def judge(state: MeasureState) -> dict:
    """코드 규칙으로 판정한다.

    Args:
        state: 플로우 상태.

    Returns:
        judgement.
    """
    if state["kind"] == "glucose":
        return {"judgement": rules.judge_glucose(state["glucose"])}
    verdict = rules.judge_bp(state["systolic"], state["diastolic"], get_recent_bp_avg())
    return {"judgement": verdict}


def save(state: MeasureState) -> dict:
    """판정 결과와 함께 저장한다. 재측정이면 첫 측정을 가리킨다.

    Args:
        state: 플로우 상태.

    Returns:
        첫 측정이면 first_id, 아니면 바꿀 상태 없음.
    """
    is_retake = state["retake_count"] > 0
    new_id = save_measurement(
        state["kind"], state["judgement"], state["source"],
        systolic=state["systolic"], diastolic=state["diastolic"], glucose=state["glucose"],
        retake_of=state["first_id"] if is_retake else None,
    )
    return {} if is_retake else {"first_id": new_id}


def wait_retake(state: MeasureState) -> dict:
    """재측정값을 기다린다. 재개하면 처음부터 다시 돌기 때문에 저장·전송은 두지 않는다.

    Args:
        state: 플로우 상태.

    Returns:
        새 측정값과 늘어난 retake_count.
    """
    reply = interrupt(f"{_value_text(state)}: {RETAKE_REQUEST}")
    return {
        "systolic": reply["systolic"], "diastolic": reply["diastolic"],
        "source": "manual", "retake_count": state["retake_count"] + 1,
    }


def report_normal(state: MeasureState) -> dict:
    """목표 범위 안이라는 정해진 문장을 만든다.

    Args:
        state: 플로우 상태.

    Returns:
        message.
    """
    return {"message": f"{_value_text(state)}, 목표 범위 안이에요. 기록했어요."}


def report_suspect(state: MeasureState) -> dict:
    """두 번째도 오류 의심이면 진료 때 확인하도록 안내한다.

    Args:
        state: 플로우 상태.

    Returns:
        message.
    """
    return {"message": f"{_value_text(state)}: {STILL_SUSPECT}"}


def explain(state: MeasureState) -> dict:
    """범위 밖 기록을 설명한다. 사실 문장은 코드가 쓰고 LLM은 쉬운 말만 덧붙인다.

    Args:
        state: 플로우 상태.

    Returns:
        message.
    """
    fact = f"{_value_text(state)}, 목표 범위({_target_text(state['kind'])})를 벗어났어요. 기록했어요."
    try:
        messages = [SystemMessage(EXPLAIN_PROMPT), HumanMessage(fact)]
        detail = make_llm().invoke(messages).text
    except Exception:  # LLM이 실패해도 기록 안내는 나가야 한다
        detail = FALLBACK_EXPLANATION
    return {"message": f"{fact}\n{detail.replace('~', '-')}"}


def emergency(state: MeasureState) -> dict:
    """위험 수치는 LLM 없이 정해진 응급 문구를 낸다.

    Args:
        state: 플로우 상태.

    Returns:
        message.
    """
    return {"message": rules.EMERGENCY_MESSAGE}


def notify_guardian(state: MeasureState) -> dict:
    """보호자(가상)에게 긴급 알림을 보낸다. 실패해도 흐름은 계속한다.

    Args:
        state: 플로우 상태.

    Returns:
        바꿀 상태 없음.
    """
    send_discord("guardian", "emergency")
    return {}


def route_after_judge(state: MeasureState) -> str:
    """위험이면 저장보다 응급 안내를 먼저 한다.

    Args:
        state: 플로우 상태.

    Returns:
        다음 노드 이름.
    """
    return "emergency" if state["judgement"] == "danger" else "save"


def route_after_save(state: MeasureState) -> str:
    """저장 뒤 판정에 맞는 다음 노드를 고른다.

    Args:
        state: 플로우 상태.

    Returns:
        다음 노드 이름.
    """
    if state["judgement"] == "suspect":
        return "wait_retake" if state["retake_count"] < MAX_RETAKE else "report_suspect"
    return {"normal": "report_normal", "out": "explain", "danger": END}[state["judgement"]]


def build_measure_graph() -> CompiledStateGraph:
    """플로우 B 그래프를 만든다. interrupt를 쓰려면 체크포인터가 필요하다.

    Returns:
        컴파일한 그래프.
    """
    builder = StateGraph(MeasureState)
    nodes = (judge, save, wait_retake, report_normal, report_suspect,
             explain, emergency, notify_guardian)
    for node in nodes:
        builder.add_node(node.__name__, node)
    builder.add_edge(START, "judge")
    builder.add_conditional_edges("judge", route_after_judge, ["emergency", "save"])
    builder.add_edge("emergency", "notify_guardian")
    builder.add_edge("notify_guardian", "save")
    builder.add_conditional_edges(
        "save", route_after_save,
        ["wait_retake", "report_suspect", "report_normal", "explain", END],
    )
    builder.add_edge("wait_retake", "judge")  # 반복문 대신 조건 엣지로 다시 판정
    for last in ("report_normal", "report_suspect", "explain"):
        builder.add_edge(last, END)
    return builder.compile(checkpointer=InMemorySaver())


measure_graph = build_measure_graph()


def _config(thread_id: str) -> RunnableConfig:
    """측정 1회의 thread_id 설정을 만든다.

    Args:
        thread_id: "YYYY-MM-DD-measure-N".

    Returns:
        그래프 실행 설정.
    """
    return {"configurable": {"thread_id": thread_id}}


def _outcome(result: dict, thread_id: str) -> dict:
    """실행 결과를 화면이 쓰기 쉬운 모양으로 바꾼다.

    Args:
        result: 그래프 실행 결과.
        thread_id: 이번 측정의 thread_id.

    Returns:
        thread_id, message, waiting(재측정 대기 여부)을 담은 dict.
    """
    interrupts = result.get("__interrupt__")
    message = interrupts[0].value if interrupts else result["message"]
    return {"thread_id": thread_id, "message": message, "waiting": bool(interrupts)}


def start_measurement(
    kind: str,
    systolic: int | None = None,
    diastolic: int | None = None,
    glucose: int | None = None,
    source: str = "device",
) -> dict:
    """측정값 하나를 판정하고 저장한다.

    Args:
        kind: "bp"(systolic·diastolic) 또는 "glucose"(glucose).
        systolic: 수축기 혈압.
        diastolic: 이완기 혈압.
        glucose: 혈당 mg/dL.
        source: "device"(측정기) 또는 "manual"(직접 입력).

    Returns:
        thread_id, message, waiting을 담은 dict.
    """
    thread_id = f"{clock.now():%Y-%m-%d}-measure-{next(_run_numbers)}"
    state: MeasureState = {
        "kind": kind, "systolic": systolic, "diastolic": diastolic, "glucose": glucose,
        "source": source, "retake_count": 0, "first_id": None,
        "judgement": "", "message": "",
    }
    return _outcome(measure_graph.invoke(state, _config(thread_id)), thread_id)


def resume_measurement(thread_id: str, systolic: int, diastolic: int) -> dict | None:
    """재측정을 기다리는 측정에 다시 잰 혈압을 넣는다.

    Args:
        thread_id: start_measurement가 돌려준 값.
        systolic: 다시 잰 수축기 혈압.
        diastolic: 다시 잰 이완기 혈압.

    Returns:
        thread_id, message, waiting을 담은 dict. 대기 중이 아니면 None.
    """
    if not measure_graph.get_state(_config(thread_id)).next:
        return None
    reply = Command(resume={"systolic": systolic, "diastolic": diastolic})
    return _outcome(measure_graph.invoke(reply, _config(thread_id)), thread_id)
