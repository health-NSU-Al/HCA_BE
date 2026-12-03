"""플로우 A(복약 알림) 테스트 (이슈 #26, 시나리오 ③ 아침 약 알림·⑧ 무응답 → 보호자 알림)."""

from collections.abc import Iterator
from datetime import date, datetime
from pathlib import Path

import pytest

from db import database
from db.seed_fake_data import seed
from graph import reminder_flow as flow
from sim.virtual_clock import clock

TODAY = date(2026, 12, 10)
DAY = "2026-12-10"


@pytest.fixture(autouse=True)
def temp_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """테스트마다 임시 DB와 새 그래프를 쓰고, 끝나면 가상 시계를 되돌린다.

    Args:
        tmp_path: pytest가 주는 임시 폴더.
        monkeypatch: DB 경로와 그래프를 바꿔 끼우는 pytest 도구.

    Yields:
        없음. 테스트가 도는 동안 설정을 유지한다.
    """
    monkeypatch.setattr(database, "DB_PATH", tmp_path / "test.db")
    # 왜: 체크포인터가 메모리에 남아 같은 thread_id의 이전 테스트 상태가 섞이지 않게
    monkeypatch.setattr(flow, "reminder_graph", flow.build_reminder_graph())
    seed(TODAY)
    yield
    clock.reset()


@pytest.fixture
def sent(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str]]:
    """디스코드를 가짜로 바꾸고 보낸 (channel, kind) 목록을 돌려준다.

    Args:
        monkeypatch: send_discord를 바꿔 끼우는 pytest 도구.

    Returns:
        알림을 보낼 때마다 채워지는 목록.
    """
    calls: list[tuple[str, str]] = []

    def fake_send(channel: str, kind: str) -> bool:
        calls.append((channel, kind))
        return True

    monkeypatch.setattr(flow, "send_discord", fake_send)
    return calls


def at(hour: int, minute: int) -> None:
    """가상 시계를 시연 날짜의 해당 시각으로 맞춘다.

    Args:
        hour: 시.
        minute: 분.
    """
    clock.set_time(datetime(2026, 12, 10, hour, minute))


def no_reply_after_30_minutes() -> dict | None:
    """30분이 지나도 저녁 약 응답이 없는 상황을 만든다.

    Returns:
        다음 대기 정보. 플로우가 끝났으면 None.
    """
    clock.advance(30)
    return flow.resume_reminder(DAY, "evening", "no_reply")


def test_알림_후_먹었어라고_하면_복용으로_기록하고_알림은_한_번이다(sent: list) -> None:
    """③ Given 08:00 아침 약 알림 / When 08:02 "먹었어" / Then taken 기록, 알림 1번."""
    at(8, 0)
    waiting = flow.start_reminder(DAY, "morning")
    assert waiting is not None
    assert database.get_dose(DAY, "morning") is None

    clock.advance(2)
    assert flow.resume_reminder(DAY, "morning", "taken") is None

    dose = database.get_dose(DAY, "morning")
    assert dose["status"] == "taken"
    assert dose["checked_at"] == "2026-12-10 08:02:00"
    # 재개해도 전송 노드가 다시 실행되지 않는다 (전송·interrupt 노드 분리)
    assert sent == [("patient", "reminder")]


def test_무응답_1회면_다시_알리고_아직_기록하지_않는다(sent: list) -> None:
    """⑧ Given 19:00 저녁 약 알림 / When 30분 무응답 / Then 재알림, 기록 없음."""
    at(19, 0)
    flow.start_reminder(DAY, "evening")

    waiting = no_reply_after_30_minutes()

    assert waiting["no_reply_count"] == 1
    assert database.get_dose(DAY, "evening") is None
    assert sent == [("patient", "reminder"), ("patient", "retry")]


def test_무응답_2회면_보호자에게_알리고_놓침으로_기록한다(sent: list) -> None:
    """⑧ Given 재알림까지 보냄 / When 또 30분 무응답 / Then 보호자 알림, missed."""
    at(19, 0)
    flow.start_reminder(DAY, "evening")
    no_reply_after_30_minutes()

    assert no_reply_after_30_minutes() is None

    dose = database.get_dose(DAY, "evening")
    assert dose["status"] == "missed"
    assert dose["checked_at"] == "2026-12-10 20:00:00"
    assert sent == [("patient", "reminder"), ("patient", "retry"), ("guardian", "guardian")]


def test_놓침_뒤에_먹었다고_하면_늦게_복용이_된다(sent: list) -> None:
    """⑧ Given 20:00 missed 기록 / When 20:10 "먹었어" / Then late, 알림 추가 없음."""
    at(19, 0)
    flow.start_reminder(DAY, "evening")
    no_reply_after_30_minutes()
    no_reply_after_30_minutes()

    clock.advance(10)
    # 플로우는 이미 끝났으므로 재개할 것이 없고, 복약 도구가 record_dose를 부른다
    assert flow.resume_reminder(DAY, "evening", "taken") is None
    assert database.record_dose(DAY, "evening", "taken") is True

    dose = database.get_dose(DAY, "evening")
    assert dose["status"] == "late"
    assert dose["checked_at"] == "2026-12-10 20:10:00"
    assert len(sent) == 3


def test_재알림_뒤에_먹었어라고_하면_복용으로_기록한다(sent: list) -> None:
    """Given 재알림 1번 / When "먹었어" / Then taken, 보호자 알림 없음."""
    at(19, 0)
    flow.start_reminder(DAY, "evening")
    no_reply_after_30_minutes()

    flow.resume_reminder(DAY, "evening", "taken")

    assert database.get_dose(DAY, "evening")["status"] == "taken"
    assert ("guardian", "guardian") not in sent


def test_이미_기록된_약은_알림을_보내지_않는다(sent: list) -> None:
    """Given 알림 전에 "먹었어"로 기록 / When 알림 시각 도달 / Then 알림 없음."""
    database.record_dose(DAY, "evening", "taken")

    assert flow.start_reminder(DAY, "evening") is None

    assert sent == []


def test_기다리는_중에_채팅으로_기록되면_보호자에게_알리지_않는다(sent: list) -> None:
    """Given 알림 대기 중 복약 도구가 기록 / When 시간 경과 / Then 재알림·보호자 알림 없음."""
    at(19, 0)
    flow.start_reminder(DAY, "evening")
    database.record_dose(DAY, "evening", "taken")

    assert no_reply_after_30_minutes() is None

    assert database.get_dose(DAY, "evening")["status"] == "taken"
    assert sent == [("patient", "reminder")]


def test_디스코드가_실패해도_흐름은_끝까지_간다(monkeypatch: pytest.MonkeyPatch) -> None:
    """Given 디스코드 발송 실패 / When 무응답 2회 / Then 놓침 기록까지 완료."""
    monkeypatch.setattr(flow, "send_discord", lambda channel, kind: False)
    at(19, 0)
    assert flow.start_reminder(DAY, "evening") is not None
    no_reply_after_30_minutes()
    no_reply_after_30_minutes()

    assert database.get_dose(DAY, "evening")["status"] == "missed"
