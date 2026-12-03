"""질문 저장 도구: 진료 때 의사에게 물어볼 질문을 모은다. 시나리오 ② → ⑨ 리포트."""
from datetime import datetime

from langchain_core.tools import tool

import config
from db.database import connect
from sim.virtual_clock import clock


def _now() -> datetime:
    return clock.now()  # 가상 시계: 알림 플로우와 같은 날짜·시각을 쓴다


@tool(parse_docstring=True)
def save_doctor_question(question: str) -> str:
    """진료 때 의사에게 물어볼 질문을 목록에 저장한다. 약 용량처럼 직접 판단하면 안 되는 질문이 나오면 쓴다.

    Args:
        question: 저장할 질문 문장. 예: "혈압이 높을 때 약을 더 먹어도 되나요?"
    """
    q = question.strip()
    if not q:
        return "저장할 질문이 비어 있어요. 질문 문장을 넣어 다시 요청하세요."
    # scene(어느 장면의 질문인지)은 모델이 알 수 없어 비워 둔다. 가상 시계 연결 때 코드가 채운다
    with connect() as conn:
        conn.execute("INSERT INTO doctor_question (patient_id, question, scene, created_at) VALUES (?, ?, NULL, ?)",
                     (config.PATIENT_ID, q, f"{_now():%Y-%m-%d %H:%M:%S}"))
    return f'진료 때 물어볼 질문으로 저장했어요: "{q}"'
