# 파일: tools/measurement_tools.py
# 설명: 말이 덧붙은 측정값 문장을 판정 플로우에 넘기는 도구 (이슈 #42)
# 하는 일: LLM은 숫자만 꺼내 record_measurement를 부르고, 값 검사·저장·판정·알림은 코드가 한다
from langchain_core.tools import tool

from sim.demo_schedule import record_reading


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
    return record_reading(kind, systolic=systolic, diastolic=diastolic, glucose=glucose)
