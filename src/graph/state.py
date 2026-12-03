"""LangGraph 상태 정의. 환자 ID는 상태에 넣지 않는다(config.PATIENT_ID를 DB 함수가 쓴다)."""

from typing import TypedDict


class ReminderState(TypedDict):
    """플로우 A(복약 알림) 한 번의 상태.

    Attributes:
        dose_date: 복약 날짜 "YYYY-MM-DD".
        slot: 복용 시간대. "morning" 또는 "evening".
        no_reply_count: 지금까지 무응답 횟수.
        answer: 마지막 대기의 결과. "taken" / "no_reply" / ""(아직 없음).
    """

    dose_date: str
    slot: str
    no_reply_count: int
    answer: str


class MeasureState(TypedDict):
    """플로우 B(측정 판정) 한 번의 상태.

    Attributes:
        kind: 측정 종류. "bp" 또는 "glucose".
        systolic: 수축기 혈압. 혈당이면 None.
        diastolic: 이완기 혈압. 혈당이면 None.
        glucose: 혈당 mg/dL. 혈압이면 None.
        source: 입력 경로. "device" 또는 "manual".
        retake_count: 지금까지 재측정한 횟수.
        first_id: 첫 측정 기록의 id. 아직 저장 전이면 None.
        judgement: 코드 규칙의 판정. "normal" / "out" / "suspect" / "danger".
        message: 화면에 보여 줄 마지막 안내 문장.
    """

    kind: str
    systolic: int | None
    diastolic: int | None
    glucose: int | None
    source: str
    retake_count: int
    first_id: int | None
    judgement: str
    message: str
