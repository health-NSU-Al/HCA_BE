"""가상 측정기 MCP 서버 (혈압·혈당·심박). 실행: python src/mcp_server/device_server.py

측정기는 "여러 곳(에이전트, 플로우 B, 리포트)이 같은 값을 보는 외부 기기"라 MCP 서버로 둔다.
실제 기기 API 서버로 바꿔 끼워도 에이전트 코드는 그대로다 (docs/reference/mcp.md).
MEASUREMENT·RHYTHM_EVENT 테이블은 이 서버만 읽고 쓴다 (ERD.md).
"""
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

if __name__ == "__main__":  # 파일로 직접 실행할 때 src/를 import 경로에 넣는다
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mcp.server.fastmcp import FastMCP

import config
from db.database import connect

mcp = FastMCP("device", host="127.0.0.1", port=8000)

# 시나리오 ⑦ 정해진 문구. 리듬은 판단하지 않고 기록 사실과 응급 안내만 그대로 낸다 (safety.md: 문구는 상수로)
RHYTHM_NOTICE = "기록해 두었어요. 진료 때 보여 드릴게요. 가슴 통증이나 숨이 차면 바로 119에 연락하세요."


def _now() -> datetime:
    # 서버는 별도 프로세스라 앱의 가상 시계를 볼 수 없다. 시연 값의 시각은 앱이 measured_at으로 넘긴다
    return datetime.now()


def _rows(sql: str, days: int) -> list:
    """최근 days일의 행을 시간순으로 읽는다. 환자 ID는 서버가 넣는다."""
    since = str(_now().date() - timedelta(days=days))
    with connect() as conn:
        return conn.execute(sql, (config.PATIENT_ID, since)).fetchall()


def _bad_days(days: int) -> str | None:
    if not 1 <= days <= 31:
        return "기간은 1~31일 사이로 다시 요청하세요. 예: days=7"
    return None


def _avg(values: list) -> int:
    return round(sum(values) / len(values))  # 통계는 코드가 계산한다 (LLM이 계산하지 않음)


@mcp.tool()
def get_blood_pressure(days: int = 7) -> str:
    """최근 며칠간의 혈압 측정값과 평균을 조회한다. 예: "이번 주 혈압 어땠어?" → days=7

    Args:
        days: 조회할 기간(일). 1~31. 생략하면 7.
    """
    if msg := _bad_days(days):
        return msg
    rows = _rows("SELECT systolic, diastolic, pulse, measured_at, judgement FROM measurement "
                 "WHERE patient_id = ? AND kind = 'bp' AND measured_at >= ? ORDER BY measured_at", days)
    if not rows:
        return f"최근 {days}일 혈압 기록이 없어요."
    # 오류 의심(suspect) 값은 평균에서 뺀다 (ERD: 재측정 전 값은 통계 제외)
    ok = [r for r in rows if r["judgement"] != "suspect"]
    ok = ok or rows  # 전부 오류 의심이면 평균을 낼 값이 없으니 그대로 쓴다
    lines = []
    for r in rows:
        line = f"- {r['measured_at'][5:16]} {r['systolic']}/{r['diastolic']}"
        if r["pulse"]:
            line += f" 맥박 {r['pulse']}"
        if r["judgement"] == "suspect":
            line += " (오류 의심)"
        lines.append(line)
    head = (f"최근 {days}일 혈압 {len(rows)}회, 평균 "
            f"{_avg([r['systolic'] for r in ok])}/{_avg([r['diastolic'] for r in ok])}")
    return head + "\n" + "\n".join(lines)


@mcp.tool()
def get_glucose(days: int = 7) -> str:
    """최근 며칠간의 혈당 측정값과 평균을 조회한다.

    Args:
        days: 조회할 기간(일). 1~31. 생략하면 7.
    """
    if msg := _bad_days(days):
        return msg
    rows = _rows("SELECT glucose, measured_at, judgement FROM measurement "
                 "WHERE patient_id = ? AND kind = 'glucose' AND measured_at >= ? ORDER BY measured_at", days)
    if not rows:
        return f"최근 {days}일 혈당 기록이 없어요."
    ok = [r for r in rows if r["judgement"] != "suspect"]
    ok = ok or rows  # 전부 오류 의심이면 그대로 쓴다
    lines = [f"- {r['measured_at'][5:16]} {r['glucose']} mg/dL" for r in rows]
    return f"최근 {days}일 혈당 {len(rows)}회, 평균 {_avg([r['glucose'] for r in ok])} mg/dL\n" + "\n".join(lines)


@mcp.tool()
def get_heart_rate(days: int = 7) -> str:
    """최근 며칠간의 맥박과 워치의 불규칙 리듬 알림 기록을 조회한다. 리듬을 판단하지 않고 기록만 보여 준다.

    Args:
        days: 조회할 기간(일). 1~31. 생략하면 7.
    """
    if msg := _bad_days(days):
        return msg
    pulses = _rows("SELECT pulse, measured_at FROM measurement "
                   "WHERE patient_id = ? AND pulse IS NOT NULL AND measured_at >= ? ORDER BY measured_at", days)
    events = _rows("SELECT heart_rate, occurred_at FROM rhythm_event "
                   "WHERE patient_id = ? AND occurred_at >= ? ORDER BY occurred_at", days)
    if not pulses and not events:
        return f"최근 {days}일 맥박·리듬 알림 기록이 없어요."
    lines = [f"최근 {days}일 맥박 {len(pulses)}회"
             + (f", 평균 {_avg([r['pulse'] for r in pulses])}회/분" if pulses else "")]
    lines += [f"- 맥박 {r['measured_at'][5:16]} {r['pulse']}회/분" for r in pulses]
    # 부정맥 판단은 하지 않는다 (절대 원칙 1). 건수와 시각만 사실로 돌려준다
    lines.append(f"불규칙 리듬 알림 {len(events)}건")
    lines += [f"- 알림 {r['occurred_at'][5:16]} 심박 {r['heart_rate']}" for r in events]
    if events:
        lines.append(RHYTHM_NOTICE)
    return "\n".join(lines)


@mcp.tool()
def push_reading(kind: str, systolic: int | None = None, diastolic: int | None = None,
                 glucose: int | None = None, pulse: int | None = None, measured_at: str | None = None) -> str:
    """측정기·플로우 B 전용: 새 측정값을 저장한다. (LLM 도구 목록에는 넣지 않는다)

    Args:
        kind: "bp"(혈압: systolic·diastolic, pulse 선택) / "glucose"(혈당: glucose) /
            "hr"(맥박: pulse) / "rhythm"(워치 불규칙 리듬 알림: pulse=그때 심박)
        systolic: 수축기 혈압. 예: 138
        diastolic: 이완기 혈압. 예: 86
        glucose: 혈당 mg/dL. 예: 195
        pulse: 맥박(회/분). 예: 72
        measured_at: 측정 시각 "YYYY-MM-DD HH:MM:SS". 생략하면 지금(실제 시각)
    """
    need = {"bp": (systolic, diastolic), "glucose": (glucose,), "hr": (pulse,), "rhythm": (pulse,)}
    if kind not in need:
        return '측정 종류를 알 수 없어요. "bp", "glucose", "hr", "rhythm" 중 하나로 다시 보내세요.'
    values = [v for v in (systolic, diastolic, glucose, pulse) if v is not None]
    if any(v is None for v in need[kind]) or any(not 0 < v < 1000 for v in values):
        return f"{kind}에 필요한 값이 없거나 범위를 벗어났어요. 값을 확인해 다시 보내세요."
    now = measured_at or _now().strftime("%Y-%m-%d %H:%M:%S")
    with connect() as conn:
        if kind == "rhythm":
            cur = conn.execute("INSERT INTO rhythm_event (patient_id, occurred_at, heart_rate) VALUES (?, ?, ?)",
                               (config.PATIENT_ID, now, pulse))
            return f"불규칙 리듬 알림을 기록했어요 (rhythm_event id={cur.lastrowid})."
        # judgement는 비워 둔다. 판정은 rules의 judge_bp·judge_glucose를 부르는 플로우 B(민영)가 채운다
        cur = conn.execute(
            "INSERT INTO measurement (patient_id, kind, systolic, diastolic, glucose, pulse, measured_at, source) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, 'device')",
            (config.PATIENT_ID, kind, systolic, diastolic, glucose, pulse, now))
        return f"{kind} 측정값을 저장했어요 (measurement id={cur.lastrowid})."


DEMO_CUFF = (185, 115)  # 시연용 가상 혈압계 값. 위험 기준 180/110 이상


@mcp.tool()
def read_cuff() -> str:
    """앱 전용: 가상 혈압계가 지금 잰 값을 "수축기/이완기"로 돌려준다. (LLM 도구 목록에는 넣지 않는다)"""
    # 저장하지 않는다. 판정과 저장은 값을 받은 앱의 판정 플로우가 한 번만 한다
    return f"{DEMO_CUFF[0]}/{DEMO_CUFF[1]}"


# 시연 장면의 기기 값 (시나리오 ⑥ ⑦). ① 재측정은 플로우 B가 있어야 해서 넣지 않는다
DEMO_READINGS = {
    "14:00": ({"kind": "glucose", "glucose": 195}, "혈당 195 mg/dL 측정값이 들어왔어요."),
    "15:20": ({"kind": "rhythm", "pulse": 128}, f"워치 불규칙 리듬 알림: {RHYTHM_NOTICE}"),
}


def push_demo_reading(moment: datetime) -> str | None:
    """가상 시각이 장면 시각이면 그 값을 한 번만 저장하고 화면에 띄울 문장을 돌려준다."""
    found = DEMO_READINGS.get(f"{moment:%H:%M}")
    if not found:
        return None
    reading, notice = found
    at = f"{moment:%Y-%m-%d %H:%M}:00"
    table, column = (("rhythm_event", "occurred_at") if reading["kind"] == "rhythm"
                     else ("measurement", "measured_at"))
    with connect() as conn:
        # 앱을 다시 켜고 같은 시각을 지나도 중복 저장하지 않는다
        exists = conn.execute(f"SELECT 1 FROM {table} WHERE patient_id = ? AND {column} = ?",
                              (config.PATIENT_ID, at)).fetchone()
    if not exists:
        push_reading(**reading, measured_at=at)
    return notice


if __name__ == "__main__":
    from db.database import get_medications, init_db
    from db.seed_fake_data import seed

    init_db()  # 앱보다 서버를 먼저 켜도 가상 데이터가 있게 한다 (app.ensure_db와 같은 기준)
    if not get_medications("morning"):
        seed(date.today())
    mcp.run(transport="streamable-http")  # 주소: http://127.0.0.1:8000/mcp
