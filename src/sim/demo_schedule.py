"""시연 진행: 가상 시계를 시나리오의 다음 시각으로 넘기고 복약 알림·측정 판정 플로우를 움직인다.

화면(app.py)과 분리해 두어 화면 없이 테스트할 수 있다.
"""

import re
from datetime import datetime

from db.database import get_dose
from graph import reminder_flow
from graph.measurement_flow import resume_measurement, start_measurement
from graph.reminder_flow import is_waiting, resume_reminder, start_reminder
from sim.virtual_clock import clock

START_TIME = "07:00"
# 시나리오.md 7장 가상 시계 순서
DEMO_TIMES = (
    "07:10", "07:30", "08:00", "12:30", "13:00", "14:00",
    "15:20", "19:00", "19:30", "20:00", "21:00",
)
REMINDER_TIMES = {"08:00": "morning", "19:00": "evening"}
SLOT_KO = {"morning": "아침", "evening": "저녁"}
# 가상 측정기 값 (시나리오 ① ⑥)
MEASUREMENTS = {
    "07:30": {"kind": "bp", "systolic": 168, "diastolic": 98},
    "14:00": {"kind": "glucose", "glucose": 195},
}
# "138/86"처럼 보이는 입력. 날짜("12/10")는 아래 범위 검사에서 걸러진다
BP_PATTERN = re.compile(r"(\d{2,3})\s*/\s*(\d{2,3})")
# 측정값을 알리는 문장 전체만 받는다(시나리오 6장 직접 입력). "혈당 50이면 위험해?" 같은 질문은 LLM에 넘긴다
GLUCOSE_REPORT = re.compile(
    r"\s*혈당\s*(\d{2,3})\s*(mg/dL)?\s*(이야|이에요|예요|나왔어|나왔어요|쟀어|쟀어요|측정)?\s*[.!]?\s*"
)
# 혈압도 같은 이유로 문장 전체만 받는다. "혈압"이라는 말은 빼고 숫자만 써도 된다
BP_REPORT = re.compile(
    r"\s*(혈압\s*)?(\d{2,3})\s*/\s*(\d{2,3})\s*(mmHg)?\s*(이야|이에요|예요|나왔어|나왔어요|쟀어|쟀어요|측정)?\s*[.!]?\s*"
)
INVALID_READING = "측정값을 확인할 수 없어 기록하지 않았어요. 혈압은 \"138/86\", 혈당은 \"혈당 120\"처럼 알려 주세요."
END_MESSAGE = "오늘 시연 시각이 모두 지났어요."

# shortcut: 재측정 대기는 하나만 기억한다(시연 사용자 1명)
_waiting_retake: list[str] = []


def _at(hhmm: str) -> datetime:
    """가상 시계 날짜의 해당 시각을 만든다.

    Args:
        hhmm: 시각 "HH:MM".

    Returns:
        날짜와 시각을 합친 값.
    """
    return datetime.combine(clock.now().date(), datetime.strptime(hhmm, "%H:%M").time())


def _today() -> str:
    """가상 시계의 오늘 날짜.

    Returns:
        "YYYY-MM-DD".
    """
    return f"{clock.now():%Y-%m-%d}"


def time_label() -> str:
    """화면에 보여 줄 가상 시각.

    Returns:
        "HH:MM".
    """
    return f"{clock.now():%H:%M}"


def start_day() -> None:
    """가상 시계를 오늘 시연 시작 시각으로 맞춘다."""
    _waiting_retake.clear()
    clock.set_time(_at(START_TIME))


def reset_day() -> None:
    """남아 있는 알림 대기를 지우고 하루를 처음부터 시작한다."""
    for slot in SLOT_KO:
        # 왜 지우나: 남겨 두면 초기화 뒤 [다음 시각]이 이전 알림을 이어서 놓침으로 기록한다
        reminder_flow.reminder_graph.checkpointer.delete_thread(f"{_today()}-{slot}")
    start_day()


def _pass_time() -> list[str]:
    """응답을 기다리던 알림에 "시간이 지남(무응답)"을 넣는다.

    Returns:
        화면에 띄울 알림 문장 목록.
    """
    notices = []
    day = _today()
    for slot, ko in SLOT_KO.items():
        if not is_waiting(day, slot):
            continue
        waiting = resume_reminder(day, slot, "no_reply")
        if waiting:
            notices.append(f"{ko} 약: {waiting['message']}")
        elif get_dose(day, slot)["status"] == "missed":
            # 디스코드는 실패할 수 있어 "보냈다"가 아니라 "알림 단계"라고 말한다
            notices.append(f"{ko} 약: 응답이 없어 복용 여부 미확인으로 기록하고 보호자(가상) 알림을 실행했어요.")
    return notices


def _remind(slot: str) -> str:
    """복약 시각 알림을 시작한다.

    Args:
        slot: 복용 시간대.

    Returns:
        화면에 띄울 알림 문장.
    """
    waiting = start_reminder(_today(), slot)
    if waiting is None:
        return f"{SLOT_KO[slot]} 약은 이미 기록돼 있어 알림을 보내지 않았어요."
    return f"{SLOT_KO[slot]} 약: {waiting['message']}"


def _measure(reading: dict) -> str:
    """측정기 값이 도착한 것으로 보고 판정 플로우를 돌린다.

    Args:
        reading: start_measurement에 넘길 인자.

    Returns:
        화면에 띄울 안내 문장.
    """
    return f"측정기: {_run_flow(reading)}"


def _run_flow(reading: dict) -> str:
    """판정 플로우를 돌리고, 재측정을 요청했으면 대기 중이라고 기억한다.

    Args:
        reading: start_measurement에 넘길 인자.

    Returns:
        플로우의 안내 문장.
    """
    outcome = start_measurement(**reading)
    if outcome["waiting"]:
        _waiting_retake[:] = [outcome["thread_id"]]
    return outcome["message"]


def _is_bp(systolic: int, diastolic: int) -> bool:
    """혈압으로 볼 수 있는 숫자인지 확인한다. 날짜("12/10")를 거른다.

    Args:
        systolic: 수축기 혈압.
        diastolic: 이완기 혈압.

    Returns:
        범위 안이면 True.
    """
    return 60 <= systolic <= 300 and 30 <= diastolic <= 200


def answer_retake(text: str) -> str | None:
    """재측정을 기다리는 중에 채팅으로 혈압이 오면 판정 플로우에 넘긴다.

    Args:
        text: 사용자가 채팅창에 입력한 글.

    Returns:
        플로우의 안내 문장. 대기 중이 아니거나 혈압 입력이 아니면 None.
    """
    found = BP_PATTERN.search(text)
    if not _waiting_retake or not found:
        return None
    systolic, diastolic = int(found[1]), int(found[2])
    if not _is_bp(systolic, diastolic):
        return None
    outcome = resume_measurement(_waiting_retake.pop(), systolic, diastolic)
    return outcome["message"] if outcome else None


def record_reading(
    kind: str,
    systolic: int | None = None,
    diastolic: int | None = None,
    glucose: int | None = None,
) -> str:
    """사용자가 알려 준 측정값을 판정 플로우에 넘긴다. 채팅 직접 입력과 LLM 도구가 함께 쓴다.

    Args:
        kind: "bp"(systolic·diastolic) 또는 "glucose"(glucose).
        systolic: 수축기 혈압.
        diastolic: 이완기 혈압.
        glucose: 혈당 mg/dL.

    Returns:
        플로우의 안내 문장. 값이 빠졌거나 범위 밖이면 저장하지 않고 INVALID_READING.
    """
    # 왜 여기서 검사하나: LLM이 도구 인자를 잘못 채워도 이상한 값이 저장되지 않게 한다
    if kind == "glucose" and glucose is not None and 20 <= glucose <= 600:
        return _run_flow({"kind": kind, "glucose": glucose, "source": "manual"})
    if kind == "bp" and systolic is not None and diastolic is not None:
        if _is_bp(systolic, diastolic):
            return _run_flow({"kind": kind, "systolic": systolic,
                              "diastolic": diastolic, "source": "manual"})
    return INVALID_READING


def answer_manual_reading(text: str) -> str | None:
    """채팅으로 혈당·혈압을 직접 알려 주면 판정 플로우에 넘긴다. 판정은 코드가 한다.

    Args:
        text: 사용자가 채팅창에 입력한 글.

    Returns:
        플로우의 안내 문장. 측정값 보고 문장이 아니면 None.
    """
    found = GLUCOSE_REPORT.fullmatch(text)
    if found:
        reply = record_reading("glucose", glucose=int(found[1]))
    elif found := BP_REPORT.fullmatch(text):
        reply = record_reading("bp", systolic=int(found[2]), diastolic=int(found[3]))
    else:
        return None
    # 범위 밖 숫자는 측정값이 아니라고 보고 LLM에 넘긴다
    return None if reply == INVALID_READING else reply


def go_to_next_time() -> list[str]:
    """가상 시계를 다음 시연 시각으로 넘긴다.

    Returns:
        그 시각에 화면에 띄울 알림 문장 목록. 없으면 빈 목록.
    """
    upcoming = [hhmm for hhmm in DEMO_TIMES if hhmm > time_label()]
    if not upcoming:
        return [END_MESSAGE]
    clock.set_time(_at(upcoming[0]))
    notices = _pass_time()
    if upcoming[0] in MEASUREMENTS:
        notices.append(_measure(MEASUREMENTS[upcoming[0]]))
    if upcoming[0] in REMINDER_TIMES:
        notices.append(_remind(REMINDER_TIMES[upcoming[0]]))
    return notices


def sync_after_chat() -> None:
    """채팅의 복약 도구가 기록했으면 대기 중인 알림 플로우를 끝낸다."""
    day = _today()
    for slot in SLOT_KO:
        dose = get_dose(day, slot)
        if dose and dose["status"] != "missed" and is_waiting(day, slot):
            resume_reminder(day, slot, "taken")
