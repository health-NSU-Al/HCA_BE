"""Gradio 화면: 왼쪽 채팅, 오른쪽 도구 호출 로그. 실행: python src/app.py

화면(껍데기)과 에이전트(두뇌)를 나눠 두어 에이전트만 갈아 끼울 수 있다 (수업 3장 16-1단계).
"""
import asyncio
import re
from datetime import date

import gradio as gr

from langchain_core.messages import AIMessage, HumanMessage

from agent.memory import Conversation
from agent.run_agent import as_text
from agent.tool_registry import TOOLS, load_tools
from db import database
from db.seed_fake_data import seed
from rag.search import INDEX_DIR, load_index
from mcp_server.device_server import push_demo_reading
from rules.health_rules import EMERGENCY_MESSAGE
from sim.demo_schedule import (MEASUREMENTS, answer_manual_reading, answer_retake, go_to_next_time,
                               reset_day, start_day, sync_after_chat, time_label)
from sim.virtual_clock import clock
from tools.calendar_tools import ics_path, parse_start
from tools.question_tools import save_doctor_question
from tools.report_tools import report_path

# shortcut: 대화 기억이 전역 하나라 사용자 1명(시연)만 가정. 여러 명이 쓰면 gr.State로 옮긴다
conv = Conversation()
active_tools = list(TOOLS)  # 실행할 때 load_tools()가 MCP 측정기 도구까지 채운다


pending = []  # 승인 대기 중인 도구 요청. [등록]/[취소] 버튼이 처리한다 (사용자 1명 가정)


def approve(call):
    # 바로 실행하지 않고 보관만 한다(None = 승인 대기). 되돌리기 어려운 일은 사람이 버튼으로 결정한다
    pending.clear()
    pending.append(call)
    return None


def show_pending():
    """대기 중인 요청이 있으면 [등록]/[취소] 칸을 보여 준다."""
    if not pending:
        return gr.update(visible=False), ""
    start = pending[-1]["args"].get("start", "?")
    when = parse_start(start)
    shown = f"{when:%m월 %d일 %H:%M}" if when else start  # 모델이 준 원문 대신 사람이 읽기 쉬운 시각
    return gr.update(visible=True), f"**{shown} '병원 진료'로 캘린더에 등록할까요?**"


def remember(button: str, answer: str):
    # 버튼 결과도 대화 기억에 남겨 "등록됐어?"에 답할 수 있게 한다 (사람 → AI 순서를 지킨다)
    conv.history += [HumanMessage(f"[{button}] 버튼을 눌렀어요"), AIMessage(answer)]


async def confirm(chat_history):
    """[등록]: 보관한 요청을 LLM을 거치지 않고 코드가 그대로 실행한다."""
    if not pending:
        return chat_history, gr.update(visible=False), gr.skip()
    call = pending.pop()
    tool = {t.name: t for t in active_tools}[call["name"]]
    try:
        answer = as_text(await tool.ainvoke(call["args"]))
    except Exception as e:
        answer = f"등록하지 못했어요 ({type(e).__name__}). 다시 요청해 주세요."
    remember("등록", answer)
    when = parse_start(call["args"].get("start", ""))  # 도구와 같은 함수로 읽어 같은 파일을 찾는다
    path = ics_path(when) if when else None
    file_update = gr.update(value=str(path), visible=True) if path and path.exists() else gr.skip()
    return chat_history + [{"role": "assistant", "content": answer}], gr.update(visible=False), file_update


def cancel(chat_history):
    """[취소]: 아무것도 실행하지 않는다."""
    pending.clear()
    answer = "캘린더 등록을 취소했어요. 아무것도 바뀌지 않았어요."
    remember("취소", answer)
    return chat_history + [{"role": "assistant", "content": answer}], gr.update(visible=False)


def format_log(log) -> str:
    """도구 로그를 오른쪽 창에 보일 글로 바꾼다. 실제로 어떤 도구를 어떤 인자로 불렀는지 보여 준다."""
    if not log:
        return "(이번 답에서는 도구를 쓰지 않았어요)"
    return "\n\n".join(f"[{x['tool']}] {x['args']}\n→ {x['result']}" for x in log)


def error_message(e: Exception) -> str:
    # 키 없음·네트워크·한도 초과 등 LLM 오류가 나도 화면이 죽지 않게 안내 문장으로 바꾼다.
    # str(e)에는 키 같은 값이 섞일 수 있어 오류 종류만 보여 준다
    return (f"지금은 답을 만들 수 없어요 ({type(e).__name__}). 잠시 후 다시 시도해 주세요.\n"
            "급한 증상이 있으면 119 또는 의료진에게 연락하세요.")


# shortcut: 낱말로만 가린다. 놓치는 표현이 나오면 낱말을 더한다
FOOD_QUESTION = re.compile(r"주스|자몽|술|커피|우유|음식|마셔|마시")


# 용량을 바꿔도 되는지 묻는 말. "약 먹었어" 같은 보고는 걸리지 않게 묻는 어미까지 본다
DOSE_QUESTION = re.compile(r"(더|두\s?배|두\s?알|반\s?알)\s*(먹|드).*(까|돼|되|도)|용량|몇\s?알|약.*(줄여|줄이|늘려|늘리|끊)")


def save_missed_question(message: str, log: list) -> str:
    """모델이 저장을 건너뛴 용량 질문·음식 질문 원문을 코드가 저장한다 (시나리오 ② ④ → ⑨).

    용량 질문은 항상, 음식 질문은 검색까지 한 경우에 저장한다.
    답에 덧붙일 안내 문장을 돌려준다. 저장할 일이 없으면 빈 문자열.
    """
    used = [x["tool"] for x in log]
    food = "search_health_docs" in used and FOOD_QUESTION.search(message)
    if "save_doctor_question" in used or not (food or DOSE_QUESTION.search(message)):
        return ""
    result = save_doctor_question.invoke({"question": message})
    log.append({"tool": "save_doctor_question", "args": {"question": message}, "result": result})
    return "\n\n이 질문은 진료 때 물어볼 질문 목록에 저장해 두었어요."


async def respond(message, chat_history):
    if not message.strip():
        return "", chat_history, gr.skip(), gr.skip()
    pending.clear()  # 새 질문이 오면 이전 승인 요청은 버린다
    # 재측정·직접 입력한 측정값은 LLM 도구를 거치지 않고 판정 플로우가 받는다
    retake = answer_retake(message) or answer_manual_reading(message)
    if retake == EMERGENCY_MESSAGE:
        gr.Warning(retake, duration=None)  # 위험은 채팅창뿐 아니라 닫을 때까지 남는 경고로도 띄운다
    if retake:
        conv.history += [HumanMessage(message), AIMessage(retake)]
        chat_history = chat_history + [{"role": "user", "content": message},
                                       {"role": "assistant", "content": retake}]
        return "", chat_history, "(측정값은 LLM 도구를 거치지 않고 측정 판정 플로우가 처리했어요)", gr.skip()
    log = []
    try:
        answer, log = await conv.process(message, active_tools, approve)
        answer += save_missed_question(message, log)
        # 위험 판정이 나오면 LLM이 쓴 답은 버리고 정해진 문구만 보여 준다 (절대 원칙 2)
        if any(x["tool"] == "record_measurement" and x["result"] == EMERGENCY_MESSAGE for x in log):
            answer = EMERGENCY_MESSAGE
            gr.Warning(answer, duration=None)
            if conv.history:
                conv.history[-1] = AIMessage(answer)
        log_text = format_log(log)
    except Exception as e:  # 실패한 턴은 기억에 남지 않는다 (process가 끝나야 history를 바꿈)
        answer = error_message(e)
        pending.clear()  # 답이 실패했는데 승인 칸만 뜨면 헷갈린다
        # 도구가 실행된 뒤 LLM이 실패했을 수도 있어 "도구를 안 썼다"고 말하지 않는다
        log_text = "(오류가 나서 이번 도구 기록을 가져오지 못했어요. 도구가 이미 실행됐을 수 있어요)"
    sync_after_chat()  # 채팅에서 복용을 기록했으면 알림 플로우를 끝낸다. 오류가 난 턴에도 확인한다
    chat_history = chat_history + [{"role": "user", "content": message},
                                   # 마크다운은 "~" 두 개 사이에 취소선을 그어 "50~65"가 "5065"로 보인다
                                   {"role": "assistant", "content": answer.replace("~", r"\~")}]
    return "", chat_history, log_text, report_file(log)


def report_file(log):
    # 이번 답에서 리포트를 만들었으면 다운로드 칸에 PDF를 띄운다
    path = report_path()
    # 성공 문장일 때만 띄운다: 실패했는데 아침에 만든 같은 날짜 PDF가 새 것처럼 보이면 안 된다
    if any(x["tool"] == "make_report" and "PDF를 만들었어요" in x["result"] for x in log) and path.exists():
        return gr.update(value=str(path), visible=True)
    return gr.skip()


def next_time(chat_history):
    """가상 시계를 다음 시연 시각으로 넘기고, 알림을 토스트와 채팅창에 보여 준다."""
    notices = go_to_next_time()
    # 장면 ⑦의 기기 값. 플로우 B가 판정·저장하는 시각(⑥ 14:00)은 건너뛰어 알림이 두 번 뜨지 않게 한다
    if time_label() not in MEASUREMENTS and (reading := push_demo_reading(clock.now())):
        notices.append(reading)
    for notice in notices:
        gr.Info(notice, duration=10)
        chat_history = chat_history + [{"role": "assistant",
                                        "content": f"🔔 [{time_label()}] {notice}"}]
    return chat_history, time_label()


def reset():
    """시연을 처음 상태로 되돌린다. DB 기록은 지워지고 가상 데이터로 다시 채워진다."""
    conv.clear()
    pending.clear()
    seed(clock.now().date())  # 빈 DB로는 시연이 안 되므로 처방과 지난 2주 기록까지 다시 넣는다
    reset_day()
    return [], "", gr.update(value=None, visible=False), time_label()


def build_demo():
    with gr.Blocks(title="복약·측정 기록 에이전트 (가상 데이터)") as demo:
        gr.Markdown("## 복약·측정 기록 에이전트\n가상 사용자·가상 데이터로 동작합니다. 진단·처방·용량 판단은 하지 않아요.")
        with gr.Row():
            clock_box = gr.Textbox(label="가상 시각", value=time_label, interactive=False)
            next_button = gr.Button("다음 시각 ▶")
        with gr.Row():
            with gr.Column(scale=3):
                chat = gr.Chatbot(label="대화", height=480)
                box = gr.Textbox(label="입력", placeholder='예: "아침 약 먹었어"')
                with gr.Row():
                    send = gr.Button("전송", variant="primary")
                    clear = gr.Button("초기화")
                # 승인 칸: 되돌리기 어려운 도구(NEED_APPROVAL) 요청이 있을 때만 보인다
                with gr.Column(visible=False) as approve_box:
                    approve_md = gr.Markdown()
                    with gr.Row():
                        ok_btn = gr.Button("등록", variant="primary")
                        no_btn = gr.Button("취소")
                ics_file = gr.File(label="파일 (캘린더 .ics / 리포트 PDF)", visible=False)
            with gr.Column(scale=2):
                log_box = gr.Textbox(label="도구 호출 로그", lines=22, interactive=False)
        send.click(respond, [box, chat], [box, chat, log_box, ics_file]).then(show_pending, None, [approve_box, approve_md])
        box.submit(respond, [box, chat], [box, chat, log_box, ics_file]).then(show_pending, None, [approve_box, approve_md])
        clear.click(reset, None, [chat, log_box, ics_file, clock_box]).then(show_pending, None, [approve_box, approve_md])
        ok_btn.click(confirm, [chat], [chat, approve_box, ics_file])
        no_btn.click(cancel, [chat], [chat, approve_box])
        next_button.click(next_time, [chat], [chat, clock_box])
    return demo


def ensure_db():
    # 처방이 없으면(처음 실행, 빈 DB 파일) 가상 데이터(처방 5종, 지난 2주 기록)를 만든다.
    # 파일이 있는지가 아니라 내용으로 판단한다: sqlite는 연결만 해도 빈 파일을 만들기 때문
    database.init_db()
    if not database.get_medications("morning"):
        seed(date.today())


if __name__ == "__main__":
    ensure_db()
    start_day()
    if (INDEX_DIR / "index.faiss").exists():
        load_index()  # 첫 검색 질문에서 임베딩 모델을 올리느라 멈추지 않게 미리 연다
    active_tools = asyncio.run(load_tools())
    print("[도구]", [t.name for t in active_tools])
    build_demo().launch()  # 기본값은 내 컴퓨터에서만 열림 (share=True로 공개 주소를 만들지 않는다)
