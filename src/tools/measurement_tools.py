# 파일: tools/measurement_tools.py
# 설명: 말이 덧붙은 측정값 문장을 판정 플로우에 넘기는 도구 (이슈 #42)
# 하는 일: LLM은 숫자만 꺼내 record_measurement를 부르고, 저장·판정·알림은 코드(플로우 B)가 한다
from langchain_core.tools import tool

from sim import demo_schedule

# 직접 입력 경로(demo_schedule)와 같은 범위. 벗어나면 잘못 꺼낸 숫자로 보고 저장하지 않는다
RANGES = {"systolic": (60, 300), "diastolic": (30, 200), "glucose": (20, 600)}


def _record(kind: str, systolic: int | None, diastolic: int | None, glucose: int | None) -> str:
    shared = getattr(demo_schedule, "record_reading", None)
    if shared:
        return shared(kind, systolic=systolic, diastolic=diastolic, glucose=glucose)
    # shortcut: 합의한 record_reading(민영, #41)이 병합되기 전의 임시 구현. 병합되면 이 아래를 지운다
    outcome = demo_schedule.start_measurement(
        kind, systolic=systolic, diastolic=diastolic, glucose=glucose, source="manual")
    if outcome["waiting"]:
        demo_schedule._waiting_retake[:] = [outcome["thread_id"]]
    return outcome["message"]


@tool(parse_docstring=True)
def record_measurement(kind: str, systolic: int | None = None, diastolic: int | None = None,
                       glucose: int | None = None) -> str:
    """사용자가 이미 잰 혈압·혈당 값을 말하면 기록하고 판정한다. 가정이나 기준을 묻는 질문에는 쓰지 않는다.

    Args:
        kind: "bp"(혈압) 또는 "glucose"(혈당).
        systolic: 수축기 혈압. kind가 "bp"일 때.
        diastolic: 이완기 혈압. kind가 "bp"일 때.
        glucose: 혈당 mg/dL. kind가 "glucose"일 때.
    """
    needed = {"bp": ("systolic", "diastolic"), "glucose": ("glucose",)}.get(kind)
    values = {"systolic": systolic, "diastolic": diastolic, "glucose": glucose}
    if not needed or any(values[n] is None or not RANGES[n][0] <= values[n] <= RANGES[n][1] for n in needed):
        return "측정값을 확인할 수 없어 기록하지 않았어요. 혈압은 두 숫자, 혈당은 한 숫자로 다시 알려 주세요."
    return _record(kind, **{n: values[n] if n in needed else None for n in values})
