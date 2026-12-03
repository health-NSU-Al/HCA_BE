"""디스코드 웹훅 알림. 그래프(민영)가 send_discord만 부른다. LLM 도구로는 노출하지 않는다."""
import os
from datetime import datetime

import requests

import config  # noqa: F401  .env를 먼저 읽어 웹훅 URL을 환경변수로 올린다
from notify.messages import MESSAGES

# 채널 → .env 변수 이름. URL 자체는 코드에 두지 않는다
WEBHOOK_ENV = {"patient": "DISCORD_WEBHOOK_PATIENT", "guardian": "DISCORD_WEBHOOK_GUARDIAN"}
TIMEOUT_SEC = 3  # 시연 중 디스코드가 느려도 화면이 오래 멈추지 않게 짧게


# ===== [DB 개발 후 삭제] 민영 db/database.py가 생기면 이 블록을 지우고 아래 한 줄로 바꾼다 =====
# from db.database import add_notification_log
_FAKE_LOGS = []


def add_notification_log(channel, kind, success, error):
    _FAKE_LOGS.append({"channel": channel, "kind": kind, "success": success, "error": error,
                       "sent_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")})
# ===== [DB 개발 후 삭제] 끝 =====


def send_discord(channel: str, kind: str) -> bool:
    """디스코드로 알림을 보낸다. 성공하면 True, 실패하면 예외 없이 False (합의한 모양).

    channel: "patient"(#복약알림) | "guardian"(#보호자알림)
    kind: "reminder" | "retry" | "guardian" | "emergency"
    """
    error = None
    if channel not in WEBHOOK_ENV or kind not in MESSAGES:
        error = f"알 수 없는 channel/kind: {channel}/{kind}"
    elif not os.getenv(WEBHOOK_ENV[channel]):
        error = f"{WEBHOOK_ENV[channel]}이(가) .env에 없음"
    else:
        try:
            r = requests.post(os.getenv(WEBHOOK_ENV[channel]),
                              json={"content": MESSAGES[kind]}, timeout=TIMEOUT_SEC)
            r.raise_for_status()
        except requests.RequestException as e:
            # str(e)에는 웹훅 URL(=비밀값)이 들어갈 수 있어 종류와 상태 코드만 남긴다
            status = getattr(e.response, "status_code", "")
            error = f"{type(e).__name__} {status}".strip()
    # 성공·실패 모두 기록한다. 실패해도 그래프는 멈추지 않고 Gradio 알림은 그대로 뜬다
    add_notification_log(channel, kind, error is None, error)
    return error is None
