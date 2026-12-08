"""가상 시계 시연 진행 테스트 (이슈 #28, 시나리오 ③ ⑧). 디스코드와 LLM은 부르지 않는다."""

import asyncio
from collections.abc import Iterator
from datetime import date
from pathlib import Path

import pytest

import app
from agent.prompts import build_system_prompt
from db import database
from db.seed_fake_data import seed
from graph import measurement_flow, reminder_flow as flow
from rules.health_rules import EMERGENCY_MESSAGE
from sim import demo_schedule
from sim.virtual_clock import clock
from tools.medication_tools import check_medication

TODAY = date.today()
DAY = str(TODAY)


def _no_llm() -> None:
    """LLM을 부르지 않게 막는다. 플로우는 고정 안내 문장을 쓴다.

    Raises:
        RuntimeError: 항상.
    """
    raise RuntimeError("테스트에서는 LLM을 부르지 않는다")


@pytest.fixture(autouse=True)
def demo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[list]:
    """임시 DB·새 그래프·가짜 디스코드로 07:00부터 시작한다.

    Args:
        tmp_path: pytest가 주는 임시 폴더.
        monkeypatch: DB 경로, 그래프, 디스코드를 바꿔 끼우는 pytest 도구.

    Yields:
        보낸 알림 (channel, kind) 목록.
    """
    sent: list[tuple[str, str]] = []
    monkeypatch.setattr(database, "DB_PATH", tmp_path / "test.db")
    monkeypatch.setattr(flow, "reminder_graph", flow.build_reminder_graph())
    monkeypatch.setattr(flow, "send_discord", lambda c, k: sent.append((c, k)) or True)
    monkeypatch.setattr(measurement_flow, "measure_graph", measurement_flow.build_measure_graph())
    monkeypatch.setattr(measurement_flow, "send_discord", lambda c, k: sent.append((c, k)) or True)
    monkeypatch.setattr(measurement_flow, "make_llm", _no_llm)
    seed(TODAY)
    demo_schedule.start_day()
    yield sent
    clock.reset()


def go_to(hhmm: str) -> list[str]:
    """원하는 시각까지 [다음 시각]을 누른다.

    Args:
        hhmm: 목표 시각 "HH:MM".

    Returns:
        마지막으로 눌렀을 때 화면에 띄운 알림 문장.
    """
    notices: list[str] = []
    while demo_schedule.time_label() < hhmm:
        notices = demo_schedule.go_to_next_time()
    return notices


def test_시연은_0700에_시작하고_다음_시각으로_넘어간다() -> None:
    """Given 시작 / When [다음 시각] / Then 07:00 → 07:10, 알림 없음."""
    assert demo_schedule.time_label() == "07:00"

    assert demo_schedule.go_to_next_time() == []

    assert demo_schedule.time_label() == "07:10"


def test_0800이_되면_아침_약_알림이_화면과_디스코드에_온다(demo: list) -> None:
    """③ Given 07:30 / When [다음 시각] / Then 아침 알림 문장 1개, #복약알림 1번."""
    notices = go_to("08:00")

    assert len(notices) == 1
    assert "아침 약" in notices[0]
    assert demo == [("patient", "reminder")]


def test_0800에_먹었어라고_하면_가상_시각으로_기록하고_재알림이_없다(demo: list) -> None:
    """③ Given 08:00 알림 / When 복약 도구 + 동기화 후 다음 시각 / Then 08:00 기록, 추가 알림 없음."""
    go_to("08:00")

    check_medication.invoke({"slot": "morning"})
    demo_schedule.sync_after_chat()

    assert database.get_dose(DAY, "morning")["checked_at"] == f"{DAY} 08:00:00"
    assert demo_schedule.go_to_next_time() == []
    assert demo == [("patient", "reminder")]


def test_저녁_무응답이면_재알림_뒤_보호자에게_알린다(demo: list) -> None:
    """⑧ Given 19:00 알림(아침은 복용) / When 19:30, 20:00 / Then 재알림, 보호자 알림, missed."""
    database.record_dose(DAY, "morning", "taken")
    go_to("19:00")

    retry = demo_schedule.go_to_next_time()
    guardian = demo_schedule.go_to_next_time()

    assert "아직 약 확인" in retry[0]
    assert "보호자" in guardian[0]
    assert database.get_dose(DAY, "evening")["status"] == "missed"
    assert demo == [("patient", "reminder"), ("patient", "retry"), ("guardian", "guardian")]


def test_놓침_뒤에_먹었어라고_하면_늦게_복용이_된다() -> None:
    """⑧ Given 20:00 missed / When 복약 도구 / Then 20:00 시각의 late."""
    database.record_dose(DAY, "morning", "taken")
    go_to("20:00")

    reply = check_medication.invoke({"slot": "evening"})

    assert "20:00에 늦게" in reply
    assert database.get_dose(DAY, "evening")["status"] == "late"


def test_이미_기록된_약은_알림_대신_안내만_띄운다(demo: list) -> None:
    """Given 알림 전에 아침 약 기록 / When 08:00 / Then 디스코드 없이 화면 안내."""
    database.record_dose(DAY, "morning", "taken")

    notices = go_to("08:00")

    assert "이미 기록" in notices[0]
    assert demo == []


def test_마지막_시각_뒤에는_더_넘어가지_않는다() -> None:
    """Given 21:00 / When [다음 시각] / Then 시각 유지, 끝 안내."""
    go_to("21:00")

    assert demo_schedule.go_to_next_time() == [demo_schedule.END_MESSAGE]
    assert demo_schedule.time_label() == "21:00"


def test_프롬프트의_지금_시각은_가상_시계를_따른다() -> None:
    """Given 가상 시각 08:00 / When 시스템 프롬프트 생성 / Then 08:00이 들어간다."""
    go_to("08:00")

    assert "지금 시각은 08:00" in build_system_prompt()


def test_0730에_측정기_값이_오면_재측정을_요청하고_채팅_재측정을_받는다() -> None:
    """① Given 07:10 / When 07:30 → "138/86" / Then 재측정 요청 후 범위 밖 안내, 한 번만 처리."""
    notices = go_to("07:30")

    assert "다시 재" in notices[0]
    assert demo_schedule.answer_retake("혈압 높은데 약 하나 더 먹을까?") is None
    assert demo_schedule.answer_retake("12/10 진료 예약") is None
    assert "138/86" in demo_schedule.answer_retake("다시 쟀어 138/86")
    assert demo_schedule.answer_retake("138/86") is None


def test_1400에_혈당_195가_오면_범위_밖으로_안내한다() -> None:
    """⑥ Given 13:00 / When 14:00 / Then 혈당 195 범위 밖 안내."""
    database.record_dose(DAY, "morning", "taken")

    notices = go_to("14:00")

    assert "혈당 195" in notices[0]
    assert "벗어났어요" in notices[0]


def test_화면의_1400_혈당_알림은_한_번이고_판정과_함께_저장한다() -> None:
    """⑥ Given 13:00 / When 화면의 [다음 시각] / Then 195 알림 1개, 판정된 기록 1건."""
    database.record_dose(DAY, "morning", "taken")
    go_to("13:00")

    chat, _ = app.next_time([])

    assert len(chat) == 1
    assert "벗어났어요" in chat[0]["content"]
    with database.connect() as conn:
        rows = conn.execute(
            "SELECT judgement FROM measurement WHERE measured_at = ?", (f"{DAY} 14:00:00",)
        ).fetchall()
    assert [row["judgement"] for row in rows] == ["out"]


def test_화면에서_재측정_값을_보내면_화면_출력_4칸을_돌려준다() -> None:
    """① Given 07:30 재측정 대기 / When 화면에 "138/86" / Then 설명이 채팅에 추가된다."""
    go_to("07:30")

    outputs = asyncio.run(app.respond("138/86", []))

    assert len(outputs) == 4
    assert "138/86" in outputs[1][-1]["content"]



def test_초기화하면_기록과_대기_알림이_지워지고_처음부터_다시_시작한다(demo: list) -> None:
    go_to("08:00")
    check_medication.invoke({"slot": "morning"})
    go_to("19:00")  # 저녁 알림이 응답을 기다리는 상태

    app.reset()

    assert demo_schedule.time_label() == "07:00"
    assert database.get_dose(DAY, "morning") is None
    assert not flow.is_waiting(DAY, "evening")
    assert any("아침 약" in notice for notice in go_to("08:00"))


def today_glucose_rows() -> list[dict]:
    """오늘 저장된 혈당 기록을 돌려준다.

    Returns:
        judgement, source, glucose를 담은 dict 목록.
    """
    with database.connect() as conn:
        rows = conn.execute(
            "SELECT judgement, source, glucose FROM measurement "
            "WHERE kind = 'glucose' AND measured_at >= ?", (DAY,)
        ).fetchall()
    return [dict(row) for row in rows]


def test_채팅에_혈당_50을_입력하면_LLM없이_응급문구와_보호자알림(demo: list) -> None:
    """6장 Given 직접 입력 / When "혈당 50" / Then 정해진 응급 문구, 보호자 알림 1번, danger 저장."""
    reply = demo_schedule.answer_manual_reading("혈당 50")

    assert reply == EMERGENCY_MESSAGE
    assert demo == [("guardian", "emergency")]
    assert today_glucose_rows() == [{"judgement": "danger", "source": "manual", "glucose": 50}]


def test_혈당_질문은_측정값으로_받지_않는다(demo: list) -> None:
    """Given 혈당에 관한 질문 / When 채팅 입력 / Then 측정값으로 받지 않고 저장·알림도 없다."""
    for text in ("혈당 50이면 위험해?", "혈당 관리 어떻게 해?", "혈당 50 넘으면 괜찮아", "혈당"):
        assert demo_schedule.answer_manual_reading(text) is None

    assert today_glucose_rows() == []
    assert demo == []


def test_혈당_정상값_직접_입력은_저장만_한다(demo: list) -> None:
    """Given 직접 입력 / When "혈당 120 나왔어" / Then normal 저장, 알림 없음."""
    reply = demo_schedule.answer_manual_reading("혈당 120 나왔어")

    assert "혈당 120" in reply
    assert today_glucose_rows()[0]["judgement"] == "normal"
    assert demo == []


def test_화면_respond로_혈당_50을_보내면_출력_4칸과_응급문구(demo: list) -> None:
    """6장 Given 화면 / When 채팅 "혈당 50" / Then 채팅에 응급 문구, 로그에 판정 플로우 표시."""
    outputs = asyncio.run(app.respond("혈당 50", []))

    assert len(outputs) == 4
    assert outputs[1][-1]["content"] == EMERGENCY_MESSAGE
    assert "판정 플로우" in outputs[2]
    assert demo == [("guardian", "emergency")]


def today_manual_bp_rows() -> list[dict]:
    """오늘 직접 입력으로 저장된 혈압 기록을 돌려준다.

    Returns:
        judgement, systolic, diastolic을 담은 dict 목록.
    """
    with database.connect() as conn:
        rows = conn.execute(
            "SELECT judgement, systolic, diastolic FROM measurement "
            "WHERE kind = 'bp' AND source = 'manual' AND measured_at >= ? ORDER BY id", (DAY,)
        ).fetchall()
    return [dict(row) for row in rows]


def test_채팅에_혈압_190_120을_입력하면_LLM없이_응급문구와_보호자알림(demo: list) -> None:
    """6장 Given 재측정 대기 없음 / When "혈압 190/120" / Then 응급 문구, 보호자 알림 1번, danger 저장."""
    reply = demo_schedule.answer_manual_reading("혈압 190/120")

    assert reply == EMERGENCY_MESSAGE
    assert demo == [("guardian", "emergency")]
    assert today_manual_bp_rows() == [{"judgement": "danger", "systolic": 190, "diastolic": 120}]


def test_혈압_질문과_날짜는_측정값으로_받지_않는다(demo: list) -> None:
    """Given 질문·날짜 / When 채팅 입력 / Then 측정값으로 받지 않고 저장·알림도 없다."""
    for text in ("혈압 190/120이면 위험해?", "190/120 넘으면 어떻게 해", "12/10", "혈압"):
        assert demo_schedule.answer_manual_reading(text) is None

    assert today_manual_bp_rows() == []
    assert demo == []


def test_혈압_정상값_직접_입력은_저장만_한다(demo: list) -> None:
    """Given 직접 입력 / When "120/76 나왔어" / Then normal 저장, 알림 없음."""
    reply = demo_schedule.answer_manual_reading("120/76 나왔어")

    assert "120/76" in reply
    assert today_manual_bp_rows()[0]["judgement"] == "normal"
    assert demo == []


def test_직접_입력_혈압이_오류_의심이면_다음_채팅_혈압을_재측정으로_받는다() -> None:
    """① Given 직접 입력 168/98 / When 재측정 "138/86" / Then 재측정 요청 후 범위 밖 안내."""
    first = demo_schedule.answer_manual_reading("혈압 168/98")

    second = demo_schedule.answer_retake("138/86")

    assert "다시 재" in first
    assert "138/86" in second


def test_도구용_record_reading에_혈당_50을_주면_응급문구와_보호자알림(demo: list) -> None:
    """6장 Given LLM 도구가 숫자를 꺼냄 / When record_reading / Then 응급 문구, 알림 1번, danger 저장."""
    reply = demo_schedule.record_reading("glucose", glucose=50)

    assert reply == EMERGENCY_MESSAGE
    assert demo == [("guardian", "emergency")]
    assert today_glucose_rows() == [{"judgement": "danger", "source": "manual", "glucose": 50}]


def test_record_reading은_빠지거나_범위_밖_값을_저장하지_않는다(demo: list) -> None:
    """Given 도구 인자가 이상함 / When record_reading / Then 안내 문장만, 저장·알림 없음."""
    bad = (
        {"kind": "glucose"},
        {"kind": "glucose", "glucose": 5000},
        {"kind": "bp", "systolic": 190},
        {"kind": "bp", "systolic": 12, "diastolic": 10},
        {"kind": "hr"},
    )
    for args in bad:
        assert demo_schedule.record_reading(**args) == demo_schedule.INVALID_READING

    assert today_glucose_rows() == []
    assert today_manual_bp_rows() == []
    assert demo == []


def test_record_reading의_오류_의심_혈압은_다음_채팅_혈압을_재측정으로_받는다() -> None:
    """① Given 도구로 168/98 / When 채팅 "138/86" / Then 재측정으로 처리."""
    first = demo_schedule.record_reading("bp", systolic=168, diastolic=98)

    second = demo_schedule.answer_retake("138/86")

    assert "다시 재" in first
    assert "138/86" in second


def test_측정기_위험값과_채팅_입력은_같은_판정으로_표에_남는다(demo: list, monkeypatch: pytest.MonkeyPatch) -> None:
    """Given 07:00, 혈압계 값 185/115 / When 측정기 버튼과 채팅에 185/115 / Then 두 경로 모두 위험, 보호자 알림 2회."""
    async def cuff():
        return 185, 115

    monkeypatch.setattr(app, "read_cuff", cuff)  # 서버 없이 돌린다
    history, _ = asyncio.run(app.device_reading([]))
    asyncio.run(app.respond("185/115", history))
    view = app.records_view()
    assert history[-1]["content"].endswith(EMERGENCY_MESSAGE)
    assert "| 185/115 | 측정기 (device) | 위험 |" in view
    assert "| 185/115 | 직접 입력 (manual) | 위험 |" in view
    assert demo.count(("guardian", "emergency")) == 2


def test_측정기_서버가_꺼지면_기록하지_않고_안내한다(demo: list, monkeypatch: pytest.MonkeyPatch) -> None:
    """Given MCP 서버 꺼짐 / When 측정기 버튼 / Then 안내만 하고 알림·기록 없음."""
    async def off():
        raise ConnectionError

    monkeypatch.setattr(app, "read_cuff", off)
    history, _ = asyncio.run(app.device_reading([]))
    assert history[-1]["content"].endswith(app.NO_DEVICE)
    assert "185/115" not in app.records_view()
    assert demo == []


def test_먹었어요_버튼은_대기_중인_약만_기록한다(demo: list) -> None:
    """Given 알림 전, 08:00 알림 / When 버튼 / Then 전에는 기록 없음, 뒤에는 아침만 복용."""
    assert app.took_it([])[0]["content"] == app.NO_WAITING
    assert database.get_dose(DAY, "morning") is None
    go_to("08:00")
    app.took_it([])
    assert database.get_dose(DAY, "morning")["status"] == "taken"
    assert not flow.is_waiting(DAY, "morning")
    assert "| 아침 | 복용 (08:00) |" in app.records_view()


def test_무응답이면_복용_여부_미확인으로_보인다(demo: list) -> None:
    """Given 19:00 알림 / When 응답 없이 20:00 / Then 표와 알림에 "복용 여부 미확인"."""
    notices = go_to("20:00")
    assert any("복용 여부 미확인" in n for n in notices)
    assert "| 저녁 | 복용 여부 미확인 |" in app.records_view()
