"""복약 도구: 오늘 약 조회, 복용 체크(중복 차단). 시나리오 ⑤."""
from datetime import datetime

from langchain_core.tools import tool

import config

SLOT_KO = {"morning": "아침", "evening": "저녁"}


def _now() -> datetime:
    # shortcut: 실제 시계, sim/virtual_clock.py(민영) 생기면 가상 시계로 교체
    return datetime.now()


# ===== [DB 개발 후 삭제] 민영 db/database.py가 생기면 이 블록을 지우고 아래 한 줄로 바꾼다 =====
# from db.database import record_dose, get_dose, get_medications
_FAKE_MEDS = [  # 시나리오 2장 가상 처방
    {"ingredient": "텔미사르탄", "purpose": "혈압", "slot": "morning"},
    {"ingredient": "비소프롤롤", "purpose": "심박수·혈압", "slot": "morning"},
    {"ingredient": "리바록사반", "purpose": "심방세동 항응고", "slot": "morning"},
    {"ingredient": "메트포르민 서방정", "purpose": "혈당", "slot": "evening"},
    {"ingredient": "아토르바스타틴", "purpose": "콜레스테롤", "slot": "evening"},
]
_FAKE_DOSES = {}  # (patient_id, dose_date, slot) → dict. 키가 DB의 UNIQUE 제약 역할


def get_medications(slot):
    return [m for m in _FAKE_MEDS if m["slot"] == slot]


def record_dose(dose_date, slot, status) -> bool:  # 합의한 모양. 이미 있으면 False
    key = (config.PATIENT_ID, dose_date, slot)
    if key in _FAKE_DOSES:
        return False
    _FAKE_DOSES[key] = {"dose_date": dose_date, "slot": slot, "status": status,
                        "checked_at": _now().strftime("%Y-%m-%d %H:%M:%S")}
    return True


def get_dose(dose_date, slot) -> dict | None:  # 합의한 모양
    return _FAKE_DOSES.get((config.PATIENT_ID, dose_date, slot))
# ===== [DB 개발 후 삭제] 끝 =====


def _hhmm(dose: dict) -> str:
    return dose["checked_at"][11:16]  # "YYYY-MM-DD HH:MM:SS" → "HH:MM"


@tool(parse_docstring=True)
def get_today_medications() -> str:
    """오늘 먹을 약(아침·저녁)과 시간대별 복용 여부를 조회한다. "약 먹었나?" 같은 질문에 쓴다."""
    # 인자 없음 = 환자 ID를 넣을 칸 자체가 없다. 날짜도 코드가 넣는다.
    today = _now().strftime("%Y-%m-%d")
    lines = []
    for slot, ko in SLOT_KO.items():
        names = ", ".join(m["ingredient"] for m in get_medications(slot))
        dose = get_dose(today, slot)
        state = f"{_hhmm(dose)}에 드셨어요" if dose else "아직 기록이 없어요"
        lines.append(f"{ko} 약({names}): {state}.")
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
    if not record_dose(today, slot, "taken"):
        # 중복은 새로 쓰지 않고 먼저 기록된 시각을 알려 준다 (두 번 복용 방지, 시나리오 ⑤)
        return f"{ko} 약은 오늘 {_hhmm(get_dose(today, slot))}에 이미 드신 걸로 기록돼 있어요. 또 드시면 안 돼요."
    count = len(get_medications(slot))
    return f"{ko} 약 {count}종을 {_hhmm(get_dose(today, slot))}에 드신 걸로 기록했어요."
