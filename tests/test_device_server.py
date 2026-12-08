"""MCP 가상 측정기 서버·도구 연결 테스트 (이슈 #14, 시나리오 ① ⑥ ⑦). 기본 실행은 서버·API 없이 돈다.

@mcp.tool() 함수는 평범한 함수라 서버를 띄우지 않고 직접 부른다.
"""
import asyncio
import inspect
import os
import socket
from datetime import date, datetime, time

import pytest

import agent.tool_registry as registry
import config
from agent.run_agent import as_text
from db import database
from db.seed_fake_data import seed
from mcp_server.device_server import (RHYTHM_NOTICE, get_blood_pressure, get_glucose, get_heart_rate, push_demo_reading,
                                      push_reading)

DEVICE_TOOLS = [get_blood_pressure, get_glucose, get_heart_rate, push_reading]


@pytest.fixture(autouse=True)
def temp_db(tmp_path, monkeypatch):
    # 왜: 실제 health.db를 건드리지 않게 임시 DB를 쓴다. 서버가 실제 오늘 날짜를 쓰므로 seed 기준도 오늘
    monkeypatch.setattr(database, "DB_PATH", tmp_path / "test.db")
    seed(date.today())


def _count(sql):
    with database.connect() as conn:
        return conn.execute(sql).fetchone()[0]


# ----- 1~3. 조회 도구: 정상 / 빈 결과 / 잘못된 값 -----

def test_혈압_혈당_조회는_코드가_계산한_평균을_준다():
    # 왜: 기획서 15장 정상 테스트. 시드 최근 7일 혈압 128,132,136,130,134,128,132 / 82,84,86,83,85,82,84
    #     → 평균 131.4/83.7 → 131/84. 혈당 118,126,134,122,130,118,126 → 124.9 → 125
    bp = get_blood_pressure(7)
    assert "7회" in bp and "평균 131/84" in bp
    assert "평균 125 mg/dL" in get_glucose(7)


def test_기록이_없으면_문장으로_답한다():
    # 왜: 빈 결과도 모델이 그대로 말할 수 있는 문장이어야 한다 (시드엔 맥박·리듬이 없음)
    assert "기록이 없어요" in get_heart_rate(7)


@pytest.mark.parametrize("days", [0, 32])
def test_잘못된_기간은_예외_없이_안내(days):
    # 왜: 예외 대신 "다음에 할 일" 문장을 돌려줘야 모델이 다음 바퀴에 고칠 수 있다
    for f in (get_blood_pressure, get_glucose, get_heart_rate):
        assert "1~31일" in f(days)


# ----- 4. push_reading -----

def test_혈압을_밀어_넣으면_조회에_보인다():
    # 왜: 플로우 B가 넣은 값을 에이전트 조회 도구가 같은 DB에서 읽어야 한다 (시나리오 ⑥)
    assert "저장했어요" in push_reading("bp", systolic=168, diastolic=98, pulse=88)
    assert "88" in get_heart_rate(1)
    assert "168/98" in get_blood_pressure(1)


def test_리듬_알림은_rhythm_event에_기록만_한다():
    # 왜: 시나리오 ⑦. 워치 알림은 판단 없이 건수·시각만 남긴다
    push_reading("rhythm", pulse=128)
    assert _count("SELECT COUNT(*) FROM rhythm_event") == 1
    assert "불규칙 리듬 알림 1건" in get_heart_rate(1)
    # ⑦ 정해진 문구: 판단 없이 기록 사실과 119 안내를 그대로 낸다 (safety.md)
    assert RHYTHM_NOTICE in get_heart_rate(1) and "119" in RHYTHM_NOTICE


@pytest.mark.parametrize("kwargs", [
    {"kind": "weight", "pulse": 70},                 # 모르는 종류
    {"kind": "bp", "systolic": 130},                 # diastolic 누락
    {"kind": "glucose", "glucose": 0},               # 범위 밖(아래)
    {"kind": "bp", "systolic": 1000, "diastolic": 80},  # 범위 밖(위)
])
def test_잘못된_측정값은_저장하지_않는다(kwargs):
    # 왜: 잘못된 값이 DB에 들어가면 평균·리포트가 틀어진다. 안내 문장만 돌려줘야 한다
    before = _count("SELECT COUNT(*) FROM measurement") + _count("SELECT COUNT(*) FROM rhythm_event")
    result = push_reading(**kwargs)
    assert "저장했어요" not in result and "다시 보내세요" in result
    assert _count("SELECT COUNT(*) FROM measurement") + _count("SELECT COUNT(*) FROM rhythm_event") == before


# ----- 5. 오류 의심 값 -----

def test_오류_의심_값은_표시하고_평균에서_뺀다():
    # 왜: ERD. 재측정 전 값(250/150)이 평균에 섞이면 진료 리포트가 틀어진다
    with database.connect() as conn:
        conn.execute("INSERT INTO measurement (patient_id, kind, systolic, diastolic, measured_at, source, judgement) "
                     "VALUES (?, 'bp', 250, 150, ?, 'device', 'suspect')",
                     (config.PATIENT_ID, f"{date.today()} 09:00:00"))
    bp = get_blood_pressure(7)
    assert "8회" in bp and "250/150 (오류 의심)" in bp
    assert "평균 131/84" in bp


# ----- 6. 권한 -----

def test_측정기_도구_인자에_환자_ID가_없다():
    # 왜: 인자 칸이 없으면 모델이 다른 환자를 고를 방법이 없다 (절대 원칙 3)
    for f in DEVICE_TOOLS:
        assert not any("patient" in p for p in inspect.signature(f).parameters), f.__name__


# ----- 7. as_text -----

def test_MCP_조각_목록을_글로_바꾼다():
    # 왜: MCP 도구는 [{"type":"text",...}] 목록을 돌려줘 그대로 str()하면 로그·답이 지저분해진다
    assert as_text([{"type": "text", "text": "a"}, {"type": "text", "text": "b"}]) == "a\nb"
    assert as_text("그대로") == "그대로"


# ----- 8~9. load_tools -----

class _Tool:
    def __init__(self, name):
        self.name = name


def _fake_client(get_tools):
    class FakeClient:
        def __init__(self, config):
            pass

        async def get_tools(self):
            return get_tools()
    return FakeClient


def test_레지스트리는_push_reading을_LLM에_주지_않는다(monkeypatch):
    # 왜: 쓰기 도구(push_reading)를 LLM이 부르면 가짜 측정값을 지어 넣을 수 있다
    names = ["get_blood_pressure", "get_glucose", "get_heart_rate", "push_reading", "read_cuff"]
    monkeypatch.setattr(registry, "MultiServerMCPClient", _fake_client(lambda: [_Tool(n) for n in names]))
    tools = asyncio.run(registry.load_tools())
    got = [t.name for t in tools]
    assert "push_reading" not in got
    assert all(t in tools for t in registry.TOOLS)
    assert len(tools) == len(registry.TOOLS) + 3  # 로컬 도구 + MCP 조회 3개


def test_서버가_꺼져도_로컬_도구로_계속한다(monkeypatch):
    # 왜: 시연 중 측정기 서버가 죽어도 복약 기능은 살아 있어야 한다 (이슈 #14 완료 조건)
    def boom():
        raise ConnectionError("서버 없음")
    monkeypatch.setattr(registry, "MultiServerMCPClient", _fake_client(boom))
    assert asyncio.run(registry.load_tools()) == registry.TOOLS


# ----- 10. 실제 서버 + Gemini (pytest -m llm) -----

def _server_up():
    try:
        socket.create_connection(("127.0.0.1", 8000), timeout=1).close()
        return True
    except OSError:
        return False


@pytest.mark.llm
@pytest.mark.skipif(not os.getenv("GOOGLE_API_KEY"), reason="GOOGLE_API_KEY 없음")
def test_실제_서버로_혈압_조회(monkeypatch):
    # 왜: 기획서 15장 정상 테스트. 최종 답이 아니라 실제로 get_blood_pressure가 불렸는지 로그로 확인
    # 주의: 실제 서버는 임시 DB가 아니라 루트 health.db를 읽는다 (읽기만 함)
    if not _server_up():
        pytest.skip("MCP 서버(127.0.0.1:8000)가 꺼져 있음")
    import app
    tools = asyncio.run(registry.load_tools())
    monkeypatch.setattr(app, "active_tools", tools)
    app.conv.clear()

    async def ask():
        return await app.respond("이번 주 혈압 어땠어?", [])
    _, _, log_text, _ = asyncio.run(ask())
    assert "[get_blood_pressure]" in log_text


# ----- 시연 장면 값·검색 도구 등록 -----

def test_시연_시각의_기기_값은_가상_시각으로_한_번만_저장한다():
    # 왜: 장면 ⑥ ⑦. 앱을 다시 켜고 같은 시각을 지나도 값이 두 개가 되면 리포트가 틀어진다
    glucose_at = datetime.combine(date.today(), time(14, 0))
    for _ in range(2):
        assert "195" in push_demo_reading(glucose_at)
        assert "119" in push_demo_reading(datetime.combine(date.today(), time(15, 20)))
    assert push_demo_reading(datetime.combine(date.today(), time(8, 0))) is None
    assert _count(f"SELECT COUNT(*) FROM measurement WHERE measured_at = '{date.today()} 14:00:00' AND glucose = 195") == 1
    assert _count("SELECT COUNT(*) FROM rhythm_event") == 1


def test_검색_도구가_등록돼_있다():
    assert "search_health_docs" in [t.name for t in registry.TOOLS]
