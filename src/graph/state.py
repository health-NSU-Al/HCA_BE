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
