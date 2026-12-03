"""복약 도구·에이전트 루프 테스트 (이슈 #2, 시나리오 ⑤ 중복 체크). 기본 실행은 API 없이 돈다."""
import asyncio
import os

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

import agent.run_agent as run_agent_mod
import tools.medication_tools as med
from agent.memory import Conversation, trim_history
from agent.run_agent import run_agent
from agent.tool_registry import TOOLS
from tools.medication_tools import check_medication, get_today_medications


@pytest.fixture(autouse=True)
def clean_doses():
    # 왜: 가짜 저장소가 모듈 전역이라, 테스트끼리 기록이 섞이지 않게 매번 비운다
    med._FAKE_DOSES.clear()
    yield
    med._FAKE_DOSES.clear()


# ----- 1~3. 복약 도구 -----

def test_중복_체크는_차단되고_기존_기록은_그대로():
    # 왜: 시나리오 ⑤ 핵심. 두 번째 "먹었어"가 새 기록을 만들면 두 번 복용 위험
    first = check_medication.invoke({"slot": "morning"})
    before = dict(med._FAKE_DOSES)
    second = check_medication.invoke({"slot": "morning"})
    assert "기록했어요" in first
    assert "이미 드신 걸로 기록돼 있어요" in second
    assert len(med._FAKE_DOSES) == 1
    assert med._FAKE_DOSES == before  # 첫 기록의 시각·상태가 덮어써지지 않음


def test_잘못된_시간대는_예외_없이_안내():
    # 왜: 도구 오류는 예외 대신 문장으로 돌려줘야 모델이 다음 바퀴에 고칠 수 있다
    result = check_medication.invoke({"slot": "noon"})
    assert "morning" in result
    assert len(med._FAKE_DOSES) == 0


def test_오늘_약_조회_기록_전후():
    # 왜: 빈 결과도 문장이어야 하고, 기록 후엔 그 시간대만 바뀌어야 한다
    assert "아직 기록이 없어요" in get_today_medications.invoke({})
    check_medication.invoke({"slot": "morning"})
    morning, evening = get_today_medications.invoke({}).splitlines()
    assert "드셨어요" in morning
    assert "아직 기록이 없어요" in evening


# ----- 4. 권한 -----

def test_도구_인자에_환자_ID가_없다():
    # 왜: 인자 칸이 없으면 모델이 다른 환자를 고를 방법 자체가 없다 (절대 원칙 3)
    assert list(get_today_medications.args) == []
    for t in TOOLS:
        assert not any("patient" in name for name in t.args), t.name


# ----- 5. 대화 기억 자르기 -----

def test_기억_자르기는_사용자_메시지로_시작():
    # 왜: 짝 잃은 ToolMessage가 맨 앞에 오면 Gemini가 요청을 거절한다
    msgs = [
        HumanMessage("먹었어"),
        AIMessage("", tool_calls=[{"name": "check_medication", "args": {"slot": "morning"}, "id": "1"}]),
        ToolMessage("기록했어요", tool_call_id="1"),
        AIMessage("기록했어요"),
        HumanMessage("고마워"),
        AIMessage("천만에요"),
    ]
    for keep in (2, 3, 4, 5):
        trimmed = trim_history(msgs, keep=keep)
        assert isinstance(trimmed[0], HumanMessage), keep


# ----- 6. 에이전트 루프 (가짜 LLM) -----

class FakeLLM:
    """정해 둔 응답을 차례로 돌려주는 가짜 모델. API를 부르지 않는다."""

    def __init__(self, replies):
        self.replies = list(replies)

    def bind_tools(self, tools):
        return self

    async def ainvoke(self, messages):
        return self.replies.pop(0)


def _call(name, args, id_):
    return AIMessage("", tool_calls=[{"name": name, "args": args, "id": id_}])


def test_에이전트_루프가_도구를_실행하고_최종_답을_낸다(monkeypatch):
    # 왜: 최종 답만이 아니라 실제로 어떤 도구가 어떤 인자로 불렸는지(log)를 확인한다
    fake = FakeLLM([_call("check_medication", {"slot": "morning"}, "c1"), AIMessage("기록했어요!")])
    monkeypatch.setattr(run_agent_mod, "make_llm", lambda: fake)
    answer, messages, log = asyncio.run(run_agent("먹었어", [], TOOLS, lambda c: True))
    assert answer == "기록했어요!"
    assert [(x["tool"], x["args"]) for x in log] == [("check_medication", {"slot": "morning"})]
    assert len(med._FAKE_DOSES) == 1


def test_없는_도구_요청은_에러_문장으로_돌려준다(monkeypatch):
    # 왜: 모델이 도구 이름을 지어내도 루프가 죽지 않고 사용 가능한 목록을 알려 줘야 한다
    fake = FakeLLM([_call("delete_everything", {}, "c1"), AIMessage("죄송해요")])
    monkeypatch.setattr(run_agent_mod, "make_llm", lambda: fake)
    _, messages, _ = asyncio.run(run_agent("다 지워", [], TOOLS, lambda c: True))
    errors = [m for m in messages if isinstance(m, ToolMessage) and "[에러] 없는 도구" in m.content]
    assert len(errors) == 1


# ----- 7. 실제 Gemini (pytest -m llm) -----

@pytest.mark.llm
@pytest.mark.skipif(not os.getenv("GOOGLE_API_KEY"), reason="GOOGLE_API_KEY 없음")
def test_실제_모델로_중복_체크():
    # 왜: 실제 모델이 두 번째 "먹었어"에서도 도구를 불러 중복 문장을 전달하는지 확인
    conv = Conversation()
    asyncio.run(conv.process("아침 약 먹었어", TOOLS, lambda c: True))
    answer, log = asyncio.run(conv.process("아침 약 먹었어", TOOLS, lambda c: True))
    assert "이미" in answer
    assert len(med._FAKE_DOSES) == 1
