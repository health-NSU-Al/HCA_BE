"""캘린더 도구: 병원 진료 예약을 .ics 파일로 만든다. 시나리오 ⓪.

되돌리기 어려운 외부 반영이라 NEED_APPROVAL에 들어 있다. 화면의 [등록] 버튼을 눌러야 실행된다.
.ics는 OAuth 없이 구글·애플 캘린더에서 열린다 (기술스택.md).
구글 로그인을 해 두면 구글 캘린더 MCP로도 바로 등록한다. 실패해도 .ics는 남는다.
"""
from datetime import datetime, timedelta, timezone
from pathlib import Path

from langchain_core.tools import tool

import config
from db.database import connect
from sim.virtual_clock import clock
from tools import google_calendar

TITLE = "병원 진료"  # 일정 제목에 질환명을 넣지 않는다. 모델이 정할 수 없게 코드가 고정
REMINDERS = "전날 19:00, 1시간 전"
OUTPUT_DIR = Path(__file__).resolve().parents[2] / "outputs"  # .gitignore 대상


def _now() -> datetime:
    return clock.now()  # 가상 시계: 알림 플로우와 같은 날짜·시각을 쓴다


def _utc(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")  # 이 컴퓨터 시간대 → UTC


def ics_path(when: datetime) -> Path:
    return OUTPUT_DIR / f"appointment_{when:%Y%m%d_%H%M}.ics"


def parse_start(start: str) -> datetime | None:
    """'2026-12-04 10:00', '2026-12-04T10:00:00' 모두 받는다. 모델이 형식을 조금 바꿔도 등록이 실패하지 않게"""
    try:
        return datetime.fromisoformat(start.strip()).replace(second=0, microsecond=0, tzinfo=None)
    except (AttributeError, ValueError):
        return None


def make_ics(when: datetime) -> str:
    """진료 1시간짜리 일정 + 알림 2개(전날 19:00, 1시간 전)를 .ics 글로 만든다."""
    evening_before = (when - timedelta(days=1)).replace(hour=19, minute=0)
    lines = [
        "BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//health-agent//KO",
        "BEGIN:VEVENT",
        f"UID:{when:%Y%m%dT%H%M}-{int(_now().timestamp())}@health-agent",
        f"DTSTAMP:{_utc(_now())}",
        f"DTSTART:{_utc(when)}",
        f"DTEND:{_utc(when + timedelta(hours=1))}",
        f"SUMMARY:{TITLE}",
        "BEGIN:VALARM", "ACTION:DISPLAY", f"DESCRIPTION:내일 {TITLE}",
        f"TRIGGER;VALUE=DATE-TIME:{_utc(evening_before)}", "END:VALARM",
        "BEGIN:VALARM", "ACTION:DISPLAY", f"DESCRIPTION:1시간 뒤 {TITLE}",
        "TRIGGER:-PT1H", "END:VALARM",
        "END:VEVENT", "END:VCALENDAR",
    ]
    return "\r\n".join(lines) + "\r\n"  # .ics 표준은 줄 끝이 CRLF


def _google_note(when: datetime) -> str:
    """구글 캘린더에도 등록하고 결과 문장을 돌려준다. 실패가 .ics 등록을 되돌리지 않는다."""
    if not google_calendar.is_configured():
        return "구글 캘린더는 연결돼 있지 않아 파일만 만들었어요."
    try:
        google_calendar.create_event(TITLE, when)
    except Exception as e:  # 원문에는 토큰 등이 섞일 수 있어 종류만 출력한다
        print(f"[구글 캘린더] 등록 실패 ({type(e).__name__})")
        # shortcut: 재시도 없음(같은 시각은 "이미 등록"으로 끝남). 재시도가 필요하면 구글 등록 여부를 DB에 남긴다
        return "구글 캘린더 등록은 실패했어요. 캘린더 파일을 직접 가져와 주세요."
    return "구글 캘린더에도 등록했어요."


@tool(parse_docstring=True)
def add_calendar_event(start: str) -> str:
    """병원 진료 예약을 캘린더 파일(.ics)로 등록한다. 되돌리기 어려운 작업이라 사용자가 화면에서 승인해야 실행된다.

    Args:
        start: 진료 시작 시각 "YYYY-MM-DD HH:MM". "내일 10시"면 오늘 날짜에서 계산한다. 예: "2026-12-04 10:00"
    """
    when = parse_start(start)
    if when is None:
        return '시각 형식을 알 수 없어요. "2026-12-04 10:00"처럼 다시 요청하세요.'
    if when <= _now():
        return "이미 지난 시각이에요. 진료 날짜와 시각을 다시 확인해 주세요."
    start_at = f"{when:%Y-%m-%d %H:%M}:00"
    with connect() as conn:
        # 쓰기 전에 대상 확인: 같은 시각을 두 번 승인해도 일정이 두 개 생기지 않게 (리포트는 맨 위 일정 하나를 읽는다)
        if conn.execute("SELECT 1 FROM appointment WHERE patient_id = ? AND start_at = ?",
                        (config.PATIENT_ID, start_at)).fetchone():
            return f"{when:%m월 %d일 %H:%M} '{TITLE}' 일정은 이미 등록돼 있어요."
        OUTPUT_DIR.mkdir(exist_ok=True)
        path = ics_path(when)
        path.write_text(make_ics(when), encoding="utf-8", newline="")  # newline="": CRLF를 그대로 쓴다
        conn.execute(
            "INSERT INTO appointment (patient_id, title, start_at, reminders, ics_path, approved) "
            "VALUES (?, ?, ?, ?, ?, 1)",
            (config.PATIENT_ID, TITLE, start_at, REMINDERS, str(path)))
    # DB 저장이 끝난 뒤(with 밖) 외부에 보낸다
    return f"{when:%m월 %d일 %H:%M} '{TITLE}' 일정을 캘린더 파일로 만들었어요 (알림: {REMINDERS}). {_google_note(when)}"
