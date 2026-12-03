"""디스코드 웹훅 알림. 그래프(민영)가 send_discord만 부른다. LLM 도구로는 노출하지 않는다."""
import os
import sqlite3

import requests

import config  # .env를 먼저 읽어 웹훅 URL을 환경변수로 올린다
from db.database import connect
from notify.messages import MESSAGES
from sim.virtual_clock import clock

# 채널 → .env 변수 이름. URL 자체는 코드에 두지 않는다
WEBHOOK_ENV = {"patient": "DISCORD_WEBHOOK_PATIENT", "guardian": "DISCORD_WEBHOOK_GUARDIAN"}
TIMEOUT_SEC = 3  # 시연 중 디스코드가 느려도 화면이 오래 멈추지 않게 짧게


def add_notification_log(channel, kind, success, error):
    # 기록 실패(DB 없음, CHECK 제약 위반)가 알림 흐름을 죽이면 안 되므로 출력만 하고 넘어간다
    try:
        with connect() as conn:
            conn.execute("INSERT INTO notification_log (patient_id, channel, kind, sent_at, success, error) "
                         "VALUES (?, ?, ?, ?, ?, ?)",
                         (config.PATIENT_ID, channel, kind, f"{clock.now():%Y-%m-%d %H:%M:%S}", success, error))
    except sqlite3.Error as e:
        print(f"[알림] 발송 기록 저장 실패 ({type(e).__name__})")


def send_discord(channel: str, kind: str) -> bool:
    """디스코드로 알림을 보낸다. 성공하면 True, 실패하면 예외 없이 False (합의한 모양).

    channel: "patient"(#복약알림) | "guardian"(#보호자알림)
    kind: "reminder" | "retry" | "guardian" | "emergency"
    """
    error = None
    url = os.getenv(WEBHOOK_ENV.get(channel, ""), "")  # 기본값 ""로 읽어 타입을 str로 고정
    if channel not in WEBHOOK_ENV or kind not in MESSAGES:
        error = f"알 수 없는 channel/kind: {channel}/{kind}"
    elif not url:
        error = f"{WEBHOOK_ENV[channel]}이(가) .env에 없음"
    else:
        try:
            r = requests.post(url, json={"content": MESSAGES[kind]}, timeout=TIMEOUT_SEC)
            r.raise_for_status()
        except requests.RequestException as e:
            # str(e)에는 웹훅 URL(=비밀값)이 들어갈 수 있어 종류와 상태 코드만 남긴다
            status = getattr(e.response, "status_code", "")
            error = f"{type(e).__name__} {status}".strip()
    # 성공·실패 모두 기록한다. 실패해도 그래프는 멈추지 않고 Gradio 알림은 그대로 뜬다
    add_notification_log(channel, kind, error is None, error)
    return error is None
