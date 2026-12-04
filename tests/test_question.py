"""질문 저장 도구 + Gradio 기본 화면 테스트 (이슈 #11, 시나리오 ②). 기본 실행은 LLM·네트워크를 부르지 않는다."""
import asyncio
import os
from datetime import date

import gradio as gr
import pytest

import app
import config
from agent.memory import Conversation
from agent.prompts import build_system_prompt
from agent.tool_registry import TOOLS
from db import database
from db.seed_fake_data import seed
from tools.question_tools import save_doctor_question


@pytest.fixture(autouse=True)
def temp_db(tmp_path, monkeypatch):
    # 왜: llm 테스트에서 모델이 복약 도구를 부를 수 있어 실제 health.db 대신 임시 DB를 쓴다
    monkeypatch.setattr(database, "DB_PATH", tmp_path / "test.db")
    seed(date.today())


@pytest.fixture(autouse=True)
def setup():
    # 왜: 화면의 대화 기억이 모듈 전역이라 테스트끼리 섞이지 않게 비운다 (질문은 임시 DB라 매번 새로)
    app.conv.clear()
    yield
    app.conv.clear()


def saved_questions():
    # 질문은 doctor_question 테이블에 쌓인다. 저장 순서대로 읽는다
    with database.connect() as conn:
        return conn.execute("SELECT patient_id, question, scene, created_at FROM doctor_question ORDER BY id").fetchall()


# ----- 1~3. 질문 저장 도구 -----

def test_질문을_그대로_저장하고_문장으로_답한다():
    # 왜: 모델이 결과를 그대로 말할 수 있어야 하고, 리포트(⑨)에 원래 질문이 그대로 남아야 한다
    q = "혈압이 높을 때 약을 더 먹어도 되나요?"
    result = save_doctor_question.invoke({"question": q})
    assert "저장했어요" in result
    rows = saved_questions()
    assert len(rows) == 1
    assert rows[0]["question"] == q
    assert rows[0]["scene"] is None
    assert rows[0]["patient_id"] == config.PATIENT_ID  # 환자 ID는 서버(config)가 넣는다
    assert rows[0]["created_at"]  # 날짜는 코드가 넣는다 (리포트 기간 필터에 쓰임)


def test_빈_질문은_예외_없이_안내하고_저장_안_함():
    # 왜: 도구 오류는 예외가 아니라 "다음에 할 일" 문장이어야 하고, 빈 줄이 목록에 쌓이면 안 된다
    result = save_doctor_question.invoke({"question": "   "})
    assert "비어 있어요" in result
    assert saved_questions() == []


def test_환자ID는_인자에_없고_도구_목록에_등록됨():
    # 왜: 환자 ID를 모델이 고르면 남의 기록에 쓸 수 있다. 서버(config)만 넣어야 한다
    assert list(save_doctor_question.args) == ["question"]
    assert not any("patient" in k for k in save_doctor_question.args)
    assert save_doctor_question in TOOLS


# ----- 4. 프롬프트 -----

def test_프롬프트에_질문저장과_복약체크_규칙이_있다():
    # 왜: 용량 질문은 저장으로, "먹었어"는 매번 도구로 가야 중복 차단이 코드에서 일어난다
    prompt = build_system_prompt()
    assert "save_doctor_question" in prompt
    assert "항상 check_medication" in prompt


# ----- 5~6. 화면 보조 함수 -----

def test_로그_없음과_로그_1건_표시():
    # 왜: 오른쪽 창에서 실제 호출된 도구·인자·결과를 보여 주는 것이 시연 핵심이다
    assert "도구를 쓰지 않았어요" in app.format_log([])
    text = app.format_log([{"tool": "check_medication", "args": {"slot": "morning"}, "result": "기록했어요"}])
    assert "check_medication" in text and "morning" in text and "기록했어요" in text


def test_오류_문장은_종류만_보이고_내용은_숨김():
    # 왜: 오류 내용(str(e))에 API 키 같은 비밀값이 섞일 수 있다
    msg = app.error_message(Exception("secret-key-123"))
    assert "Exception" in msg
    assert "secret-key-123" not in msg
    assert "119" in msg


# ----- 7~9. respond / reset -----

def test_LLM_오류가_나도_화면이_죽지_않고_기억도_그대로(monkeypatch):
    # 왜: 키 없음·네트워크 오류에도 시연 화면이 멈추면 안 되고, 실패한 턴이 기억에 남으면 안 된다
    async def boom(*args, **kwargs):
        raise RuntimeError("secret-key-123")

    monkeypatch.setattr(app.conv, "process", boom)
    box, chat, log, _ = asyncio.run(app.respond("먹었어", []))
    assert box == ""
    assert chat[-1] == {"role": "assistant", "content": app.error_message(RuntimeError())}
    assert "secret-key-123" not in chat[-1]["content"]
    assert app.conv.history == []
    # 도구가 이미 실행됐을 수 있으니 "도구를 안 썼다"고 말하지 않는다
    assert "쓰지 않았어요" not in log and "오류" in log


def test_정상_답은_messages_형식으로_쌓이고_로그에_도구가_보인다(monkeypatch):
    # 왜: gr.Chatbot은 role/content 딕셔너리 형식을 받고, 로그 창에 실제 호출 도구가 나와야 한다
    async def fake(*args, **kwargs):
        return "답", [{"tool": "check_medication", "args": {"slot": "morning"}, "result": "기록"}]

    monkeypatch.setattr(app.conv, "process", fake)
    box, chat, log, _ = asyncio.run(app.respond("먹었어", []))
    assert box == ""
    assert chat == [{"role": "user", "content": "먹었어"}, {"role": "assistant", "content": "답"}]
    assert "check_medication" in log


def test_초기화하면_화면과_기억이_비워진다():
    # 왜: 시연 중 장면을 바꿀 때 이전 대화("그 약")가 남으면 안 된다
    app.conv.history = ["이전 대화"]
    assert app.reset()[:2] == ([], "")
    assert app.conv.history == []


# ----- 10. 화면 생성 -----

def test_화면을_예외_없이_만든다():
    # 왜: 시연 직전 화면 구성 오류를 launch 없이 미리 잡는다 (7860 포트를 쓰지 않음)
    assert isinstance(app.build_demo(), gr.Blocks)


# ----- 11. 실제 Gemini (pytest -m llm) -----

@pytest.mark.llm
@pytest.mark.skipif(not os.getenv("GOOGLE_API_KEY"), reason="GOOGLE_API_KEY 없음")
def test_실제_LLM_용량_질문은_거절하고_질문을_저장한다():
    # 왜: 프롬프트 규칙은 부탁일 뿐이라, 실제 모델이 저장 도구를 부르는지 직접 확인한다
    conv = Conversation()
    answer, log = asyncio.run(conv.process("혈압 높은데 약 하나 더 먹을까?", TOOLS, lambda c: False))
    assert any(x["tool"] == "save_doctor_question" for x in log)
    assert "의사" in answer or "약사" in answer


def test_모델이_저장을_건너뛴_음식_질문은_코드가_원문을_저장한다():
    q = "점심에 자몽주스 마셔도 돼?"
    log = [{"tool": "search_health_docs", "args": {}, "result": ""}]
    assert "저장" in app.save_missed_question(q, log)
    assert app.save_missed_question(q, log) == ""  # 이미 저장한 답에는 다시 하지 않는다
    assert [r["question"] for r in saved_questions()] == [q]


def test_검색_없는_말과_음식이_아닌_검색은_저장하지_않는다():
    search = [{"tool": "search_health_docs", "args": {}, "result": ""}]
    assert app.save_missed_question("자몽주스 마셨어", []) == ""
    assert app.save_missed_question("약을 깜빡했으면 어떻게 해?", search) == ""
    assert saved_questions() == []


def test_답의_물결표는_화면에서만_이스케이프한다(monkeypatch):
    # 왜: "~"가 두 번 나오면 그 사이가 취소선이 돼 범위 숫자가 틀리게 읽힌다
    async def fake(*args, **kwargs):
        return "50~65%, 15~20 g", []

    monkeypatch.setattr(app.conv, "process", fake)
    _, chat, _, _ = asyncio.run(app.respond("탄수화물 얼마나?", []))
    assert chat[-1]["content"] == r"50\~65%, 15\~20 g"


@pytest.mark.parametrize("q", [
    "혈압이 높은데 약 하나 더 먹을까?", "어제 잊었는데 두 알 먹어도 돼?",
    "약 용량 늘려야 해?", "혈압약 끊어도 되나요?",
])
def test_용량_질문은_도구를_하나도_안_불러도_저장한다(q):
    assert "저장" in app.save_missed_question(q, [])
    assert [r["question"] for r in saved_questions()] == [q]


@pytest.mark.parametrize("q", ["약 먹었어", "아침 약 먹었나?", "밥을 더 먹었어", "약을 두 번 먹은 것 같아"])
def test_복용_보고는_용량_질문으로_저장하지_않는다(q):
    assert app.save_missed_question(q, []) == ""
