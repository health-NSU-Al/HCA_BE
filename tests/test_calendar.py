"""캘린더 등록 + 승인 버튼 테스트 (이슈 #17, 시나리오 ⓪). 기본 실행은 API 없이 돈다."""
import asyncio
from datetime import date, datetime, timedelta

import pytest
from langchain_core.messages import AIMessage, ToolMessage

import agent.run_agent as run_agent_mod
import app
from agent.memory import Conversation
from agent.run_agent import NEED_APPROVAL, PENDING, run_agent
from agent.tool_registry import TOOLS
from db import database
from db.seed_fake_data import seed
from tools import calendar_tools, google_calendar
from tools.calendar_tools import _utc, add_calendar_event

FUTURE = (datetime.now() + timedelta(days=1)).replace(hour=10, minute=0, second=0, microsecond=0)
START = f"{FUTURE:%Y-%m-%d %H:%M}"


@pytest.fixture(autouse=True)
def isolate(tmp_path, monkeypatch):
    # 왜: 실제 health.db·outputs/를 건드리지 않고, 앱 전역(pending·대화 기억)이 테스트끼리 섞이지 않게 한다
    monkeypatch.setattr(database, "DB_PATH", tmp_path / "test.db")
    monkeypatch.setattr(calendar_tools, "OUTPUT_DIR", tmp_path / "outputs")
    monkeypatch.setattr(app, "conv", Conversation())
    monkeypatch.setattr(app, "active_tools", list(TOOLS))
    # 로그인해 둔 PC에서도 테스트가 진짜 구글 캘린더에 쓰지 않게 토큰 경로를 비운다
    monkeypatch.setattr(google_calendar, "TOKEN_FILE", tmp_path / "no_token.json")
    app.pending.clear()
    seed(date.today())
    yield
    app.pending.clear()


def _rows():
    with database.connect() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM appointment")]


def _files():
    out = calendar_tools.OUTPUT_DIR
    return list(out.glob("*.ics")) if out.exists() else []


class FakeLLM:
    """정해 둔 응답을 차례로 돌려주는 가짜 모델. API를 부르지 않는다."""

    def __init__(self, replies):
        self.replies = list(replies)

    def bind_tools(self, tools):
        return self

    async def ainvoke(self, messages):
        return self.replies.pop(0)


def _call(args, id_="c1"):
    return AIMessage("", tool_calls=[{"name": "add_calendar_event", "args": args, "id": id_}])


# ----- 1~2. 도구 단독 -----

def test_미래_시각이면_ics와_예약_행을_만든다():
    # 왜: 캘린더 앱이 읽으려면 UTC 시각·CRLF·알림 2개가 표준대로 있어야 하고, 제목에 질환명이 없어야 한다
    result = add_calendar_event.invoke({"start": START})
    assert "병원 진료" in result
    files = _files()
    assert len(files) == 1 and files[0] == calendar_tools.ics_path(FUTURE)
    raw = files[0].read_bytes().decode("utf-8")
    assert "SUMMARY:병원 진료\r\n" in raw
    assert f"DTSTART:{_utc(FUTURE)}\r\n" in raw and _utc(FUTURE).endswith("Z")
    assert raw.count("BEGIN:VALARM") == 2
    assert "TRIGGER:-PT1H" in raw
    assert raw.count("\n") == raw.count("\r\n")  # 맨 \n 없이 모두 CRLF
    rows = _rows()
    assert len(rows) == 1
    assert rows[0]["approved"] == 1 and rows[0]["title"] == "병원 진료"
    assert rows[0]["start_at"] == f"{START}:00"


def test_ISO_형식도_받는다():
    # 왜: 모델이 "2026-12-04T10:00:00"처럼 형식을 조금 바꿔 주면 [등록]을 누른 뒤에야 실패했다 (QA 지적)
    result = add_calendar_event.invoke({"start": f"{FUTURE:%Y-%m-%dT%H:%M:%S}"})
    assert "만들었어요" in result
    assert _rows()[0]["start_at"] == f"{START}:00"


def test_같은_시각을_두_번_등록하면_한_번만_남는다():
    # 왜: 같은 진료가 두 줄이면 리포트(⑨) 맨 위 일정이 꼬인다. 쓰기 전에 대상이 있는지 확인한다 (tools.md)
    add_calendar_event.invoke({"start": START})
    again = add_calendar_event.invoke({"start": START})
    assert "이미 등록돼 있어요" in again
    assert len(_rows()) == 1 and len(_files()) == 1


@pytest.mark.parametrize("start", ["내일 10시", "2026/12/04 10:00", "", "2020-01-01 10:00"])
def test_형식_틀림이나_과거_시각은_안내_문장만(start):
    # 왜: 도구 오류는 예외 대신 문장이어야 모델이 고쳐 부를 수 있고, 잘못된 일정이 남으면 안 된다
    result = add_calendar_event.invoke({"start": start})
    assert isinstance(result, str) and ("형식" in result or "지난 시각" in result)
    assert _files() == [] and _rows() == []


# ----- 3. 권한·등록 -----

def test_인자에_환자_없음_그리고_승인_대상():
    # 왜: 환자 ID는 서버가 넣고(절대 원칙 3), 되돌리기 어려운 외부 반영은 승인 버튼을 거쳐야 한다
    assert list(add_calendar_event.args) == ["start"]
    assert add_calendar_event in TOOLS
    assert "add_calendar_event" in NEED_APPROVAL


# ----- 4. 에이전트 루프 + approve_fn -----

def _run(monkeypatch, approve_fn):
    fake = FakeLLM([_call({"start": START}), AIMessage("끝")])
    monkeypatch.setattr(run_agent_mod, "make_llm", lambda: fake)
    return asyncio.run(run_agent("내일 10시 진료 등록해줘", [], TOOLS, approve_fn))


def test_승인_대기면_실행하지_않고_PENDING_전달(monkeypatch):
    # 왜: None(버튼 대기)인데 실행되면 사람이 결정하기 전에 일정이 생긴다
    _, messages, log = _run(monkeypatch, lambda c: None)
    tool_msgs = [m.content for m in messages if isinstance(m, ToolMessage)]
    assert tool_msgs == [PENDING]
    assert [(x["tool"], x["args"]) for x in log] == [("add_calendar_event", {"start": START})]
    assert _files() == [] and _rows() == []


def test_거절이면_실행하지_않는다(monkeypatch):
    # 왜: False는 사용자의 명시적 거절. 파일·행이 생기면 안 된다
    _, messages, _ = _run(monkeypatch, lambda c: False)
    assert [m.content for m in messages if isinstance(m, ToolMessage)] == ["[거절] 사용자가 승인하지 않았습니다."]
    assert _files() == [] and _rows() == []


def test_승인이면_실행한다(monkeypatch):
    # 왜: True일 때만 실제 도구가 돌아 파일과 행이 생겨야 한다
    _, _, log = _run(monkeypatch, lambda c: True)
    assert "병원 진료" in log[0]["result"]
    assert len(_files()) == 1 and len(_rows()) == 1


# ----- 5. 화면 흐름 (app.py) -----

def _pending_call():
    return {"name": "add_calendar_event", "args": {"start": START}, "id": "c1"}


def test_approve는_보관만_하고_None():
    # 왜: 화면 approve가 True를 돌려주면 버튼 없이 바로 실행된다
    assert app.approve(_pending_call()) is None
    assert app.approve(_pending_call()) is None
    assert len(app.pending) == 1  # 최신 요청 하나만 남긴다
    box, text = app.show_pending()
    assert box["visible"] is True and f"{FUTURE:%m월 %d일 %H:%M}" in text  # 원문 대신 읽기 쉬운 시각
    assert _files() == [] and _rows() == []


def test_등록_버튼이_실행하고_기억에_남긴다():
    # 왜: [등록]은 LLM을 거치지 않고 보관한 요청을 그대로 실행해야 하고, "등록됐어?"에 답할 수 있어야 한다
    app.approve(_pending_call())
    chat, box, file_update = asyncio.run(app.confirm([]))
    assert app.pending == []
    assert len(_files()) == 1 and len(_rows()) == 1
    assert "병원 진료" in chat[-1]["content"]
    assert box["visible"] is False
    assert file_update["value"] == str(calendar_tools.ics_path(FUTURE))
    assert "[등록]" in app.conv.history[-2].content and "병원 진료" in app.conv.history[-1].content


def test_대기_없이_등록_누르면_아무것도_안_한다():
    # 왜: 버튼을 두 번 누르거나 대기가 없을 때 예외 없이 넘어가야 한다
    chat, _, _ = asyncio.run(app.confirm([]))
    assert chat == [] and _files() == [] and _rows() == []


def test_취소_버튼은_아무것도_만들지_않는다():
    # 왜: [취소]는 실행 없이 대기만 비워야 한다
    app.approve(_pending_call())
    chat, box = app.cancel([])
    assert app.pending == [] and _files() == [] and _rows() == []
    assert "취소" in chat[-1]["content"] and box["visible"] is False
    assert "[취소]" in app.conv.history[-2].content


def test_새_질문과_초기화는_대기를_비운다(monkeypatch):
    # 왜: 이전 요청이 남아 있으면 나중에 [등록]을 눌렀을 때 엉뚱한 일정이 생긴다
    app.approve(_pending_call())
    monkeypatch.setattr(run_agent_mod, "make_llm", lambda: FakeLLM([AIMessage("안녕하세요")]))
    asyncio.run(app.respond("안녕", []))
    assert app.pending == []
    app.approve(_pending_call())
    app.reset()
    assert app.pending == [] and _files() == []


def test_respond로_승인_요청이_대기에_쌓인다(monkeypatch):
    # 왜: 실제 화면 경로(respond → approve)에서도 실행 없이 대기만 해야 한다
    fake = FakeLLM([_call({"start": START}), AIMessage("등록 버튼을 눌러 주세요")])
    monkeypatch.setattr(run_agent_mod, "make_llm", lambda: fake)
    _, chat, log_text, _ = asyncio.run(app.respond("내일 10시 진료 등록해줘", []))
    assert len(app.pending) == 1 and app.pending[0]["args"] == {"start": START}
    assert "[승인 대기]" in log_text
    assert _files() == [] and _rows() == []


# ----- 구글 캘린더 등록 (이슈 #29). 실제 구글은 부르지 않는다 -----

def _fake_google(monkeypatch, create):
    monkeypatch.setattr(google_calendar, "is_configured", lambda: True)
    monkeypatch.setattr(google_calendar, "create_event", create)


def test_구글에도_고정_제목으로_한_번_등록한다(monkeypatch):
    sent = []
    _fake_google(monkeypatch, lambda summary, start: sent.append((summary, start)))
    result = add_calendar_event.invoke({"start": START})
    add_calendar_event.invoke({"start": START})  # 같은 시각은 다시 보내지 않는다
    assert "구글 캘린더에도 등록했어요" in result
    assert sent == [("병원 진료", FUTURE)]


def test_구글_실패해도_ics는_남는다(monkeypatch):
    def fail(summary, start):
        raise TimeoutError("secret-token")

    _fake_google(monkeypatch, fail)
    result = add_calendar_event.invoke({"start": START})
    assert "실패" in result and "secret-token" not in result
    assert len(_files()) == 1 and len(_rows()) == 1


def test_구글에_보내는_인자는_알림_2개(monkeypatch):
    sent = {}

    async def fake(args):
        sent.update(args)

    monkeypatch.setattr(google_calendar, "_create_event", fake)
    google_calendar.create_event("병원 진료", datetime(2026, 12, 4, 10, 0))
    assert sent["startTime"] == "2026-12-04T10:00:00" and sent["endTime"] == "2026-12-04T11:00:00"
    assert [r["minutes"] for r in sent["overrideReminders"]] == [900, 60]
