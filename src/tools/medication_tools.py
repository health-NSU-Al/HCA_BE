"""복약 도구: 오늘 약 조회, 복용 체크(중복 차단). 시나리오 ⑤ ⑧."""
from datetime import datetime

from langchain_core.tools import tool

from db.database import get_dose, get_medications, record_dose
from sim.virtual_clock import clock

SLOT_KO = {"morning": "아침", "evening": "저녁"}
# 조회 결과에 쓸 상태별 문장 (DOSE_LOG.status: taken / late / missed)
STATUS_KO = {"taken": "{t}에 드셨어요", "late": "{t}에 늦게 드셨어요", "missed": "복용 여부 미확인으로 기록돼 있어요"}


def _now() -> datetime:
    return clock.now()  # 가상 시계: 알림 플로우와 같은 날짜·시각을 쓴다


def _hhmm(dose: dict) -> str:
    return dose["checked_at"][11:16]  # "YYYY-MM-DD HH:MM:SS" → "HH:MM"


@tool(parse_docstring=True)
def get_today_medications() -> str:
    """오늘 먹을 약(아침·저녁)과 시간대별 복용 여부를 조회한다. "약 먹었나?" 같은 질문에 쓴다."""
    # 인자 없음 = 환자 ID를 넣을 칸 자체가 없다. 날짜도 코드가 넣는다.
    today = _now().strftime("%Y-%m-%d")
    lines = []
    for slot, ko in SLOT_KO.items():
        meds = get_medications(slot)
        names = ", ".join(m["ingredient"] for m in meds)
        dose = get_dose(today, slot)
        state = STATUS_KO[dose["status"]].format(t=_hhmm(dose)) if dose else "아직 기록이 없어요"
        lines.append(f"{ko} 약 {len(meds)}종({names}): {state}.")
    return "\n".join(lines)


@tool(parse_docstring=True)
def check_medication(slot: str) -> str:
    """사용자가 약을 먹었다고 말하면 오늘 해당 시간대의 복용을 기록한다. 같은 시간대는 하루에 한 번만 기록된다.

    Args:
        slot: 복용 시간대. "morning"(아침) 또는 "evening"(저녁). 예: "morning"
    """
    if slot not in SLOT_KO:
        return '시간대를 알 수 없어요. 아침이면 "morning", 저녁이면 "evening"으로 다시 요청하세요.'
    today = _now().strftime("%Y-%m-%d")
    ko = SLOT_KO[slot]
    # False = 이미 taken/late 기록이 있음. missed 기록은 DB가 late로 바꾸고 True를 준다 (민영 #7)
    if not record_dose(today, slot, "taken"):
        # 중복은 새로 쓰지 않고 먼저 기록된 시각을 알려 준다 (두 번 복용 방지, 시나리오 ⑤)
        return f"{ko} 약은 오늘 {_hhmm(get_dose(today, slot))}에 이미 드신 걸로 기록돼 있어요. 또 드시면 안 돼요."
    dose = get_dose(today, slot)
    count = len(get_medications(slot))
    if dose["status"] == "late":  # 놓침 알림 뒤의 복용 (시나리오 ⑧)
        return f"{ko} 약 {count}종을 {_hhmm(dose)}에 늦게 드신 걸로 기록했어요."
    return f"{ko} 약 {count}종을 {_hhmm(dose)}에 드신 걸로 기록했어요."
