"""SQLite 저장·조회 함수. 환자 ID는 인자로 받지 않고 config에서만 넣는다."""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import timedelta
from pathlib import Path

import config
from sim.virtual_clock import clock

DB_PATH = Path(__file__).resolve().parents[2] / "health.db"  # .gitignore의 *.db
SCHEMA_PATH = Path(__file__).with_name("schema.sql")


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    """DB 연결을 열고, 성공하면 저장(commit)한 뒤 반드시 닫는다.

    Yields:
        행을 컬럼 이름으로 읽을 수 있는 SQLite 연결.
    """
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        with conn:  # 예외가 나면 되돌리고, 아니면 commit
            yield conn
    finally:
        conn.close()


def init_db() -> None:
    """테이블이 없으면 schema.sql대로 만든다."""
    with connect() as conn:
        conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))


def get_medications(slot: str) -> list[dict]:
    """해당 시간대에 먹는 약 목록을 돌려준다.

    Args:
        slot: 복용 시간대. "morning" 또는 "evening".

    Returns:
        ingredient, purpose, slot을 담은 dict의 목록.
    """
    query = """
        SELECT ingredient, purpose, slot FROM medication
        WHERE patient_id = ? AND slot = ? ORDER BY id
    """
    with connect() as conn:
        rows = conn.execute(query, (config.PATIENT_ID, slot)).fetchall()
    return [dict(row) for row in rows]


def record_dose(dose_date: str, slot: str, status: str) -> bool:
    """시간대별 복약을 기록한다. 놓침(missed) 뒤의 복용은 늦게 복용(late)이 된다.

    Args:
        dose_date: 복약 날짜 "YYYY-MM-DD".
        slot: 복용 시간대. "morning" 또는 "evening".
        status: "taken" / "late" / "missed".

    Returns:
        새로 기록했거나 놓침을 늦게 복용으로 바꿨으면 True, 이미 있으면 False.
    """
    # 왜 SQL 한 문장인가: "조회 후 저장"으로 나누면 그 사이에 두 번 기록될 수 있다
    query = """
        INSERT INTO dose_log (patient_id, dose_date, slot, status, checked_at)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT (patient_id, dose_date, slot) DO UPDATE
        SET status = 'late', checked_at = excluded.checked_at
        WHERE dose_log.status = 'missed' AND excluded.status != 'missed'
    """
    checked_at = clock.now().strftime("%Y-%m-%d %H:%M:%S")  # 시연 중에는 가상 시각
    values = (config.PATIENT_ID, dose_date, slot, status, checked_at)
    with connect() as conn:
        return conn.execute(query, values).rowcount == 1


def get_dose(dose_date: str, slot: str) -> dict | None:
    """해당 날짜·시간대의 복약 기록을 돌려준다.

    Args:
        dose_date: 복약 날짜 "YYYY-MM-DD".
        slot: 복용 시간대. "morning" 또는 "evening".

    Returns:
        dose_date, slot, status, checked_at, no_reply_count를 담은 dict. 없으면 None.
    """
    query = """
        SELECT dose_date, slot, status, checked_at, no_reply_count FROM dose_log
        WHERE patient_id = ? AND dose_date = ? AND slot = ?
    """
    with connect() as conn:
        row = conn.execute(query, (config.PATIENT_ID, dose_date, slot)).fetchone()
    return dict(row) if row else None


def save_measurement(
    kind: str,
    judgement: str,
    source: str,
    systolic: int | None = None,
    diastolic: int | None = None,
    glucose: int | None = None,
    retake_of: int | None = None,
) -> int:
    """판정이 끝난 측정값을 저장한다.

    Args:
        kind: 측정 종류. "bp" 또는 "glucose".
        judgement: "normal" / "out" / "suspect" / "danger".
        source: 입력 경로. "device" 또는 "manual".
        systolic: 수축기 혈압.
        diastolic: 이완기 혈압.
        glucose: 혈당 mg/dL.
        retake_of: 재측정이면 원래 측정의 id.

    Returns:
        새 기록의 id.
    """
    query = """
        INSERT INTO measurement (patient_id, kind, systolic, diastolic, glucose,
                                 measured_at, source, judgement, retake_of)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
    """
    measured_at = clock.now().strftime("%Y-%m-%d %H:%M:%S")
    values = (config.PATIENT_ID, kind, systolic, diastolic, glucose,
              measured_at, source, judgement, retake_of)
    with connect() as conn:
        return conn.execute(query, values).lastrowid


def get_recent_bp_avg(days: int = 14) -> float | None:
    """최근 수축기 혈압 평균. 오류 의심 값과 다시 잰 원래 값은 뺀다.

    Args:
        days: 지금부터 거슬러 볼 날 수.

    Returns:
        평균. 기록이 없으면 None.
    """
    query = """
        SELECT AVG(systolic) AS average FROM measurement
        WHERE patient_id = ? AND kind = 'bp' AND measured_at >= ? AND measured_at < ?
          AND COALESCE(judgement, '') != 'suspect'
          AND id NOT IN (SELECT retake_of FROM measurement WHERE retake_of IS NOT NULL)
    """
    now = clock.now()
    # 왜 날짜로 자르나: 시각으로 자르면 몇 분 차이로 14일 전 기록이 평균에서 빠진다
    since = str((now - timedelta(days=days)).date())
    values = (config.PATIENT_ID, since, now.strftime("%Y-%m-%d %H:%M:%S"))
    with connect() as conn:
        return conn.execute(query, values).fetchone()["average"]
