"""시연 진행: 가상 시계를 시나리오의 다음 시각으로 넘기고 복약 알림 플로우를 움직인다.

화면(app.py)과 분리해 두어 화면 없이 테스트할 수 있다.
"""

from datetime import datetime

from db.database import get_dose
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
END_MESSAGE = "오늘 시연 시각이 모두 지났어요."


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
    clock.set_time(_at(START_TIME))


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
            notices.append(f"{ko} 약: 응답이 없어 놓침으로 기록하고 보호자(가상) 알림을 실행했어요.")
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
