# 파일: ../tests/test_measurement_tools.py
# 설명: record_measurement 도구와 화면의 응급 문구 강제 테스트 (이슈 #42)
# 하는 일: 디스코드·LLM 없이 도구 직접 호출과 respond를 확인한다. 실행: pytest
import asyncio
from datetime import date

import pytest

import app
from agent.tool_registry import TOOLS
from db import database
from db.seed_fake_data import seed
from graph import measurement_flow
from rules.health_rules import EMERGENCY_MESSAGE
from sim.demo_schedule import INVALID_READING
from tools.measurement_tools import record_measurement


@pytest.fixture(autouse=True)
def sent(tmp_path, monkeypatch):
    calls: list[tuple[str, str]] = []
    monkeypatch.setattr(database, "DB_PATH", tmp_path / "test.db")
    monkeypatch.setattr(measurement_flow, "measure_graph", measurement_flow.build_measure_graph())
    monkeypatch.setattr(measurement_flow, "send_discord", lambda c, k: calls.append((c, k)) or True)
    seed(date.today())
    app.conv.clear()
    yield calls
    app.conv.clear()


def today_rows() -> list[tuple]:
    with database.connect() as conn:
        rows = conn.execute("SELECT judgement, source, glucose FROM measurement WHERE measured_at >= ?",
                            (str(date.today()),)).fetchall()
    return [tuple(r) for r in rows]


def test_도구_목록에_있고_환자ID_인자가_없다():
    assert record_measurement in TOOLS
    assert list(record_measurement.args) == ["kind", "systolic", "diastolic", "glucose"]


def test_혈당_50은_응급문구_보호자알림_danger저장(sent):
    assert record_measurement.invoke({"kind": "glucose", "glucose": 50}) == EMERGENCY_MESSAGE
    assert sent == [("guardian", "emergency")]
    assert today_rows() == [("danger", "manual", 50)]


def test_빠지거나_범위를_벗어난_값은_저장하지_않는다(sent):
    for args in ({"kind": "bp", "systolic": 120}, {"kind": "glucose", "glucose": 5}, {"kind": "hr"}):
        assert record_measurement.invoke(args) == INVALID_READING
    assert today_rows() == [] and sent == []


def test_응급이면_LLM_답_대신_정해진_문구를_보여준다(monkeypatch):
    async def fake(*args, **kwargs):
        return "괜찮아요", [{"tool": "record_measurement", "args": {}, "result": EMERGENCY_MESSAGE}]

    warned = []
    monkeypatch.setattr(app.conv, "process", fake)
    monkeypatch.setattr(app.gr, "Warning", lambda msg, **kw: warned.append(msg))
    _, chat, _, _ = asyncio.run(app.respond("혈당 50 나왔는데 어지러워", []))
    assert chat[-1]["content"] == EMERGENCY_MESSAGE
    assert warned == [EMERGENCY_MESSAGE]


@pytest.mark.llm
def test_실제_LLM은_보고에만_도구를_부른다(sent):
    asyncio.run(app.conv.process("혈당 50 나왔는데 어지러워", TOOLS, app.approve))
    assert sent == [("guardian", "emergency")]
    app.conv.clear()
    asyncio.run(app.conv.process("혈당 50 나오면 위험해?", TOOLS, app.approve))
    assert sent == [("guardian", "emergency")] and len(today_rows()) == 1
