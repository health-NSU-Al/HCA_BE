"""DB 저장 함수 테스트 (이슈 #7, 시나리오 ⑤ 중복 체크·⑧ 늦게 복용)."""

from datetime import date
from pathlib import Path

import pytest

from db import database
from db.seed_fake_data import seed

TODAY = date(2026, 12, 10)


@pytest.fixture(autouse=True)
def temp_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """테스트마다 빈 임시 DB에 가짜 데이터를 넣는다. 실제 DB 파일은 건드리지 않는다.

    Args:
        tmp_path: pytest가 주는 임시 폴더.
        monkeypatch: DB 경로를 바꿔 끼우는 pytest 도구.
    """
    monkeypatch.setattr(database, "DB_PATH", tmp_path / "test.db")
    seed(TODAY)


def test_처음_먹었다고_하면_기록한다() -> None:
    """Given 오늘 아침 기록 없음 / When 복용 기록 / Then True이고 조회된다."""
    assert database.get_dose("2026-12-10", "morning") is None

    assert database.record_dose("2026-12-10", "morning", "taken") is True

    dose = database.get_dose("2026-12-10", "morning")
    assert dose is not None
    assert dose["status"] == "taken"
    assert len(dose["checked_at"]) == len("YYYY-MM-DD HH:MM:SS")


@pytest.mark.parametrize("status", ["taken", "late"])
def test_이미_먹었으면_다시_기록하지_않는다(status: str) -> None:
    """Given 이미 복용 기록 있음 / When 또 복용 기록 / Then False이고 기록 그대로.

    Args:
        status: 먼저 저장해 둔 복용 상태.
    """
    database.record_dose("2026-12-10", "morning", status)
    before = database.get_dose("2026-12-10", "morning")

    assert database.record_dose("2026-12-10", "morning", "taken") is False

    assert database.get_dose("2026-12-10", "morning") == before


def test_놓침_뒤에_먹었다고_하면_늦게_복용이_된다() -> None:
    """Given 저녁 약이 놓침 / When 먹었어 / Then True이고 late로 바뀐다."""
    database.record_dose("2026-12-10", "evening", "missed")

    assert database.record_dose("2026-12-10", "evening", "taken") is True

    assert database.get_dose("2026-12-10", "evening")["status"] == "late"


def test_놓침을_두_번_기록하지_않는다() -> None:
    """Given 놓침 기록 있음 / When 또 놓침 / Then False이고 놓침 그대로."""
    database.record_dose("2026-12-10", "evening", "missed")

    assert database.record_dose("2026-12-10", "evening", "missed") is False

    assert database.get_dose("2026-12-10", "evening")["status"] == "missed"


def test_먹은_기록은_놓침으로_덮어쓰지_않는다() -> None:
    """Given 복용 기록 있음 / When 놓침 기록 / Then False이고 복용 그대로."""
    database.record_dose("2026-12-10", "evening", "taken")

    assert database.record_dose("2026-12-10", "evening", "missed") is False

    assert database.get_dose("2026-12-10", "evening")["status"] == "taken"


def test_처방은_아침_3종_저녁_2종이다() -> None:
    """Given 가짜 데이터 / When 시간대별 처방 조회 / Then 3종과 2종."""
    assert len(database.get_medications("morning")) == 3
    assert len(database.get_medications("evening")) == 2


def test_가짜_데이터는_지난_2주만_채우고_오늘은_비운다() -> None:
    """Given 가짜 데이터 / When 어제·15일 전·오늘 조회 / Then 어제만 기록이 있다."""
    assert database.get_dose("2026-12-09", "evening") is not None
    assert database.get_dose("2026-11-25", "evening") is None
    assert database.get_dose("2026-12-10", "morning") is None


def test_다시_채워도_중복_없이_초기화된다() -> None:
    """Given 오늘 기록 있음 / When 가짜 데이터를 다시 채움 / Then 오늘 기록이 지워진다."""
    database.record_dose("2026-12-10", "morning", "taken")

    seed(TODAY)

    assert database.get_dose("2026-12-10", "morning") is None
    assert len(database.get_medications("morning")) == 3
