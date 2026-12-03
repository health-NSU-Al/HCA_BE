"""플로우 B(측정값 판정) 테스트 (이슈 #31, 시나리오 ① 재측정·⑥ 혈당·6장 위험 수치).

디스코드와 LLM은 가짜로 바꾼다.
"""

from collections.abc import Iterator
from datetime import date, datetime
from pathlib import Path

import pytest
from langchain_core.messages import AIMessage

from db import database
from db.seed_fake_data import seed
from graph import measurement_flow as flow
from rules.health_rules import EMERGENCY_MESSAGE
from sim.virtual_clock import clock

TODAY = date(2026, 12, 10)


@pytest.fixture(autouse=True)
def temp_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """테스트마다 임시 DB와 새 그래프를 쓰고, 07:30에서 시작한다.

    Args:
        tmp_path: pytest가 주는 임시 폴더.
        monkeypatch: DB 경로와 그래프를 바꿔 끼우는 pytest 도구.

    Yields:
        없음. 테스트가 도는 동안 설정을 유지한다.
    """
    monkeypatch.setattr(database, "DB_PATH", tmp_path / "test.db")
    monkeypatch.setattr(flow, "measure_graph", flow.build_measure_graph())
    seed(TODAY)
    clock.set_time(datetime(2026, 12, 10, 7, 30))
    yield
    clock.reset()


@pytest.fixture(autouse=True)
def sent(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str]]:
    """디스코드를 가짜로 바꾸고 보낸 (channel, kind) 목록을 돌려준다.

    Args:
        monkeypatch: send_discord를 바꿔 끼우는 pytest 도구.

    Returns:
        알림을 보낼 때마다 채워지는 목록.
    """
    calls: list[tuple[str, str]] = []
    monkeypatch.setattr(flow, "send_discord", lambda c, k: calls.append((c, k)) or True)
    return calls


@pytest.fixture(autouse=True)
def llm_calls(monkeypatch: pytest.MonkeyPatch) -> list:
    """LLM을 가짜로 바꾸고 받은 프롬프트 목록을 돌려준다.

    Args:
        monkeypatch: make_llm을 바꿔 끼우는 pytest 도구.

    Returns:
        LLM을 부를 때마다 채워지는 목록.
    """
    calls: list = []

    class FakeLLM:
        """고정 문장을 답하는 가짜 LLM."""

        def invoke(self, messages: list) -> AIMessage:
            """받은 메시지를 적어 두고 고정 문장을 돌려준다.

            Args:
                messages: LLM에 보낸 메시지.

            Returns:
                가짜 설명 답.
            """
            calls.append(messages)
            return AIMessage("쉬운 설명입니다.")

    monkeypatch.setattr(flow, "make_llm", FakeLLM)
    return calls


def today_rows() -> list[dict]:
    """오늘 저장된 측정 기록을 저장 순서로 돌려준다.

    Returns:
        measurement 행 목록.
    """
    with database.connect() as conn:
        rows = conn.execute(
            "SELECT * FROM measurement WHERE measured_at >= '2026-12-10' ORDER BY id"
        ).fetchall()
    return [dict(row) for row in rows]


def test_최근_2주_혈압_평균은_오류_의심_값을_빼고_계산한다() -> None:
    """Given 지난 2주 평균 약 132 + 오늘 suspect 값 / When 평균 조회 / Then 변하지 않는다."""
    before = database.get_recent_bp_avg()
    assert before == pytest.approx(132, abs=1)

    database.save_measurement("bp", "suspect", "device", systolic=190, diastolic=100)
    clock.advance(1)

    assert database.get_recent_bp_avg() == before


def test_혈압이_평균과_크게_다르면_재측정을_요청한다(llm_calls: list) -> None:
    """① Given 2주 평균 약 132 / When 168/98 / Then suspect 저장 후 재측정 대기."""
    result = flow.start_measurement("bp", systolic=168, diastolic=98)

    assert result["waiting"] is True
    assert "다시 재" in result["message"]
    assert [row["judgement"] for row in today_rows()] == ["suspect"]
    assert llm_calls == []


def test_재측정값이_범위_밖이면_저장하고_쉬운_설명을_한다(llm_calls: list) -> None:
    """① Given 재측정 대기 / When 138/86 / Then out 저장, retake_of 연결, 설명."""
    first = flow.start_measurement("bp", systolic=168, diastolic=98)
    clock.advance(5)

    result = flow.resume_measurement(first["thread_id"], 138, 86)

    assert result["waiting"] is False
    assert "138/86" in result["message"]
    assert "쉬운 설명입니다." in result["message"]
    before, after = today_rows()
    assert after["judgement"] == "out"
    assert after["retake_of"] == before["id"]
    assert after["source"] == "manual"
    assert after["measured_at"] == "2026-12-10 07:35:00"
    assert len(llm_calls) == 1


def test_재측정도_오류_의심이면_저장하고_진료때_확인하라고_안내한다() -> None:
    """① Given 재측정 대기 / When 또 170/99 / Then 더 묻지 않고 저장, 진료 안내."""
    first = flow.start_measurement("bp", systolic=168, diastolic=98)

    result = flow.resume_measurement(first["thread_id"], 170, 99)

    assert result["waiting"] is False
    assert "진료" in result["message"]
    assert [row["judgement"] for row in today_rows()] == ["suspect", "suspect"]
    assert flow.resume_measurement(first["thread_id"], 130, 80) is None


def test_식후_혈당_195는_범위_밖으로_저장하고_설명한다(llm_calls: list, sent: list) -> None:
    """⑥ Given 14:00 / When 혈당 195 / Then out 저장, 설명, 알림 없음."""
    result = flow.start_measurement("glucose", glucose=195)

    assert result["waiting"] is False
    assert "195" in result["message"]
    assert today_rows()[0]["judgement"] == "out"
    assert len(llm_calls) == 1
    assert sent == []


def test_혈당_50은_LLM없이_응급문구와_보호자알림을_보낸다(llm_calls: list, sent: list) -> None:
    """6장 Given 직접 입력 / When 혈당 50 / Then 정해진 응급 문구, 보호자 알림 1번, 저장."""
    result = flow.start_measurement("glucose", glucose=50, source="manual")

    assert result["message"] == EMERGENCY_MESSAGE
    assert sent == [("guardian", "emergency")]
    assert llm_calls == []
    assert today_rows()[0]["judgement"] == "danger"


def test_정상값은_저장만_하고_끝난다(llm_calls: list, sent: list) -> None:
    """Given 평소 혈압 / When 128/78 / Then normal 저장, LLM·알림 없음."""
    result = flow.start_measurement("bp", systolic=128, diastolic=78)

    assert result["waiting"] is False
    assert today_rows()[0]["judgement"] == "normal"
    assert llm_calls == []
    assert sent == []


def test_LLM이_실패해도_정해진_안내_문장으로_끝난다(monkeypatch: pytest.MonkeyPatch) -> None:
    """Given LLM 오류 / When 혈당 195 / Then 저장되고 고정 안내 문장."""
    def broken() -> None:
        raise RuntimeError("한도 초과")

    monkeypatch.setattr(flow, "make_llm", broken)

    result = flow.start_measurement("glucose", glucose=195)

    assert flow.FALLBACK_EXPLANATION in result["message"]
    assert today_rows()[0]["judgement"] == "out"


def test_설명에_물결표가_없어_화면에_취소선이_생기지_않는다(monkeypatch: pytest.MonkeyPatch) -> None:
    """⑥ Given LLM이 "70~180"을 씀 / When 혈당 195 / Then 안내 문장에 ~가 없다."""
    class TildeLLM:
        """물결표가 든 문장을 답하는 가짜 LLM."""

        def invoke(self, messages: list) -> AIMessage:
            """고정 문장을 돌려준다.

            Args:
                messages: LLM에 보낸 메시지.

            Returns:
                물결표가 든 가짜 답.
            """
            return AIMessage("목표 범위인 70~180보다 조금 높아요.")

    monkeypatch.setattr(flow, "make_llm", TildeLLM)

    result = flow.start_measurement("glucose", glucose=195)

    assert "~" not in result["message"]
    assert "70 이상 180 이하" in result["message"]
    assert "70-180보다" in result["message"]

