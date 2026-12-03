"""디스코드 알림 send_discord 테스트 (이슈 #6). 실제 디스코드로는 아무것도 보내지 않는다."""
import inspect
import re
from datetime import date
from types import SimpleNamespace

import pytest
import requests

import notify.discord_notify as dn
from db import database
from db.seed_fake_data import seed
from notify.discord_notify import send_discord
from notify.messages import MESSAGES

FAKE_URL = "https://example.invalid/webhook/test"  # 가짜 주소. 진짜 웹훅 URL은 .env에만 둔다


@pytest.fixture(autouse=True)
def setup(tmp_path, monkeypatch):
    # 왜: 실제 health.db 대신 임시 DB, .env의 진짜 웹훅 대신 가짜 주소를 쓴다
    monkeypatch.setattr(database, "DB_PATH", tmp_path / "test.db")
    seed(date.today())
    monkeypatch.setenv("DISCORD_WEBHOOK_PATIENT", FAKE_URL)
    monkeypatch.setenv("DISCORD_WEBHOOK_GUARDIAN", FAKE_URL)


def saved_logs():
    with database.connect() as conn:
        return conn.execute("SELECT success, error FROM notification_log ORDER BY id").fetchall()


def fake_post(monkeypatch, behavior):
    """requests.post를 가짜로 바꾸고, 호출 기록(calls)을 돌려준다. behavior(url)가 응답을 만든다."""
    calls = []

    def _post(url, **kwargs):
        calls.append({"url": url, **kwargs})
        return behavior(url)

    monkeypatch.setattr(dn.requests, "post", _post)
    return calls


def ok_response(url):
    return SimpleNamespace(status_code=200, raise_for_status=lambda: None)


def never_called(url):
    raise AssertionError("post가 호출되면 안 된다")


# ----- 1. 성공 -----

def test_성공하면_True와_정해진_문구_전송(monkeypatch):
    # 왜: 그래프는 반환값만 보므로 True여야 하고, 문구는 messages.py 것 그대로·짧은 timeout으로 가야 한다
    calls = fake_post(monkeypatch, ok_response)
    assert send_discord("patient", "reminder") is True
    assert len(calls) == 1
    assert calls[0]["json"] == {"content": MESSAGES["reminder"]}
    assert calls[0]["timeout"] == dn.TIMEOUT_SEC
    logs = saved_logs()
    assert len(logs) == 1
    assert logs[0]["success"] == 1 and logs[0]["error"] is None


# ----- 2~3. 보내기 전 실패 -----

def test_웹훅_env_없으면_False_전송_안_함(monkeypatch):
    # 왜: .env 설정이 빠져도 시연이 멈추지 않고, 실패가 로그에 남아야 한다
    monkeypatch.delenv("DISCORD_WEBHOOK_GUARDIAN")
    calls = fake_post(monkeypatch, never_called)
    assert send_discord("guardian", "guardian") is False
    assert calls == []
    assert saved_logs()[-1]["success"] == 0


@pytest.mark.parametrize("channel,kind", [("doctor", "reminder"), ("patient", "hello")])
def test_잘못된_channel_kind는_예외_없이_False(monkeypatch, channel, kind):
    # 왜: 합의한 값 밖이면 엉뚱한 채널로 보내지 말고 조용히 False만 돌려준다
    calls = fake_post(monkeypatch, never_called)
    assert send_discord(channel, kind) is False
    assert calls == []


# ----- 4~5. 보내다 실패 -----

@pytest.mark.parametrize("exc", [requests.ConnectionError, requests.Timeout])
def test_네트워크_오류도_예외_없이_False(monkeypatch, exc):
    # 왜: 디스코드가 끊겨도 그래프가 죽으면 안 된다 (Gradio 알림은 그대로 떠야 함)
    def _raise(url):
        raise exc("연결 실패")

    fake_post(monkeypatch, _raise)
    assert send_discord("patient", "retry") is False
    assert saved_logs()[-1]["success"] == 0
    assert exc.__name__ in saved_logs()[-1]["error"]


def test_HTTP_오류는_상태코드만_남기고_URL은_숨김(monkeypatch):
    # 왜: requests 오류 문장에는 URL(=비밀값)이 들어 있어서, 로그에 그대로 남기면 웹훅이 새어 나간다
    def _not_found(url):
        resp = SimpleNamespace(status_code=404)

        def _raise():
            raise requests.HTTPError(f"404 Client Error for url: {url}", response=resp)

        resp.raise_for_status = _raise
        return resp

    fake_post(monkeypatch, _not_found)
    assert send_discord("guardian", "emergency") is False
    error = saved_logs()[-1]["error"]
    assert "404" in error
    assert FAKE_URL not in error and "example.invalid" not in error


# ----- 6. 최소 정보 문구 -----

def test_문구에_약이름_질환명_숫자가_없다():
    # 왜: 디스코드는 잠금 화면·보호자 폰에도 보이므로 건강 정보를 드러내면 안 된다 (notify 규칙)
    assert set(MESSAGES) == {"reminder", "retry", "guardian", "emergency"}
    banned = ["텔미사르탄", "비소프롤롤", "리바록사반", "메트포르민", "아토르바스타틴",
              "고혈압", "당뇨", "심방세동"]
    for kind, text in MESSAGES.items():
        assert not any(word in text for word in banned), kind
        assert not re.search(r"\d", text), kind


# ----- 7. 합의한 함수 모양 -----

def test_send_discord_모양은_channel_kind():
    # 왜: 민영 그래프가 이 모양으로 부르기로 합의했다. 인자가 바뀌면 그래프가 깨진다
    assert list(inspect.signature(send_discord).parameters) == ["channel", "kind"]
