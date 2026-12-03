"""Gradio 화면: 왼쪽 채팅, 오른쪽 도구 호출 로그. 실행: python src/app.py

화면(껍데기)과 에이전트(두뇌)를 나눠 두어 에이전트만 갈아 끼울 수 있다 (수업 3장 16-1단계).
"""
import asyncio
from datetime import date

import gradio as gr

from agent.memory import Conversation
from agent.tool_registry import TOOLS, load_tools
from db import database
from db.seed_fake_data import seed
from sim.demo_schedule import go_to_next_time, start_day, sync_after_chat, time_label

# shortcut: 대화 기억이 전역 하나라 사용자 1명(시연)만 가정. 여러 명이 쓰면 gr.State로 옮긴다
conv = Conversation()
active_tools = list(TOOLS)  # 실행할 때 load_tools()가 MCP 측정기 도구까지 채운다


def approve(call) -> bool:
    # TODO(캘린더 이슈): 승인 버튼 [등록][취소]로 바꾼다. 지금은 승인 필요한 도구가 없어 항상 거절
    return False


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


async def respond(message, chat_history):
    if not message.strip():
        return "", chat_history, gr.skip()
    try:
        answer, log = await conv.process(message, active_tools, approve)
        log_text = format_log(log)
    except Exception as e:  # 실패한 턴은 기억에 남지 않는다 (process가 끝나야 history를 바꿈)
        answer = error_message(e)
        # 도구가 실행된 뒤 LLM이 실패했을 수도 있어 "도구를 안 썼다"고 말하지 않는다
        log_text = "(오류가 나서 이번 도구 기록을 가져오지 못했어요. 도구가 이미 실행됐을 수 있어요)"
    sync_after_chat()  # 채팅에서 복용을 기록했으면 알림 플로우를 끝낸다. 오류가 난 턴에도 확인한다
    chat_history = chat_history + [{"role": "user", "content": message},
                                   {"role": "assistant", "content": answer}]
    return "", chat_history, log_text


def next_time(chat_history):
    """가상 시계를 다음 시연 시각으로 넘기고, 알림을 토스트와 채팅창에 보여 준다."""
    for notice in go_to_next_time():
        gr.Info(notice, duration=10)
        chat_history = chat_history + [{"role": "assistant",
                                        "content": f"🔔 [{time_label()}] {notice}"}]
    return chat_history, time_label()


def reset():
    conv.clear()
    return [], ""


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
            with gr.Column(scale=2):
                log_box = gr.Textbox(label="도구 호출 로그", lines=22, interactive=False)
        send.click(respond, [box, chat], [box, chat, log_box])
        box.submit(respond, [box, chat], [box, chat, log_box])
        clear.click(reset, None, [chat, log_box])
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
    active_tools = asyncio.run(load_tools())
    print("[도구]", [t.name for t in active_tools])
    build_demo().launch()  # 기본값은 내 컴퓨터에서만 열림 (share=True로 공개 주소를 만들지 않는다)
