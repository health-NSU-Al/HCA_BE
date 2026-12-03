"""가상 데이터 채우기. 실행: cd src && python3 -m db.seed_fake_data (기존 데이터는 지운다)."""

import sqlite3
from datetime import date, timedelta

import config
from db import database

HISTORY_DAYS = 14

# 시나리오.md 2장 가상 처방
MEDICATIONS = [
    ("텔미사르탄", "혈압", "morning"),
    ("비소프롤롤", "심박수·혈압", "morning"),
    ("리바록사반", "심방세동 항응고", "morning"),
    ("메트포르민 서방정", "혈당", "evening"),
    ("아토르바스타틴", "콜레스테롤", "evening"),
]

# 지난 기록에 반복해서 쓰는 가상 혈압 (평균 132/84, 시나리오 ①의 "최근 2주 평균")
BP_CYCLE = [(128, 82), (132, 84), (136, 86), (130, 83), (134, 85)]
GLUCOSE_CYCLE = [118, 126, 134, 122, 130]

# 자식 테이블부터 지워야 외래 키에 걸리지 않는다
TABLES = [
    "notification_log", "doctor_question", "appointment", "rhythm_event",
    "measurement", "dose_log", "medication", "patient",
]


def _insert_patient(conn: sqlite3.Connection) -> None:
    """가상 환자와 처방 5종을 넣는다.

    Args:
        conn: 열려 있는 DB 연결.
    """
    pid = config.PATIENT_ID
    conn.execute("INSERT INTO patient VALUES (?, ?, ?)", (pid, "이○○", 1959))
    conn.executemany(
        "INSERT INTO medication (patient_id, ingredient, purpose, slot) VALUES (?, ?, ?, ?)",
        [(pid, *med) for med in MEDICATIONS],
    )


def _insert_day(conn: sqlite3.Connection, day: date, index: int) -> None:
    """하루치 복약 2건과 측정 2건을 넣는다.

    Args:
        conn: 열려 있는 DB 연결.
        day: 기록 날짜.
        index: 가상 수치를 고를 순번.
    """
    pid = config.PATIENT_ID
    conn.executemany(
        "INSERT INTO dose_log (patient_id, dose_date, slot, status, checked_at) "
        "VALUES (?, ?, ?, 'taken', ?)",
        [(pid, str(day), "morning", f"{day} 08:05:00"),
         (pid, str(day), "evening", f"{day} 19:05:00")],
    )
    systolic, diastolic = BP_CYCLE[index % len(BP_CYCLE)]
    conn.execute(
        "INSERT INTO measurement (patient_id, kind, systolic, diastolic, measured_at, source) "
        "VALUES (?, 'bp', ?, ?, ?, 'device')",
        (pid, systolic, diastolic, f"{day} 07:30:00"),
    )
    conn.execute(
        "INSERT INTO measurement (patient_id, kind, glucose, measured_at, source) "
        "VALUES (?, 'glucose', ?, ?, 'device')",
        (pid, GLUCOSE_CYCLE[index % len(GLUCOSE_CYCLE)], f"{day} 14:00:00"),
    )


def seed(today: date) -> None:
    """DB를 비우고 가상 환자·처방·지난 2주 기록을 넣는다. 오늘 기록은 시연용으로 비운다.

    Args:
        today: 시연 기준 날짜.
    """
    database.init_db()
    with database.connect() as conn:
        for table in TABLES:
            conn.execute(f"DELETE FROM {table}")  # 테이블 이름은 위 상수뿐
        _insert_patient(conn)
        for index in range(HISTORY_DAYS):
            _insert_day(conn, today - timedelta(days=index + 1), index)


if __name__ == "__main__":
    seed(date.today())
    print(f"가상 데이터를 채웠어요: {database.DB_PATH}")
