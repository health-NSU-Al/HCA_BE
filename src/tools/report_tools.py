"""진료 리포트 도구: 최근 기록을 PDF 한 장으로 정리한다. 시나리오 ⑨.

숫자(평균·최저·최고·횟수)는 모두 코드가 SQL로 계산한다. LLM은 도구를 부르고 요약 문장을 전달만 한다.
판정(정상·위험)은 하지 않는다. 저장된 judgement로 오류 의심 값만 통계에서 뺀다.
"""
import io
from datetime import datetime, timedelta
from pathlib import Path

import matplotlib

matplotlib.use("Agg")  # 화면 창 없이 그림만 만든다 (Gradio 서버 안에서 돌아가도 안전)
import matplotlib.pyplot as plt
from fpdf import FPDF
from langchain_core.tools import tool
from matplotlib import font_manager

import config
from db.database import connect
from sim.virtual_clock import clock

ROOT = Path(__file__).resolve().parents[2]
OUTPUT_DIR = ROOT / "outputs"  # .gitignore 대상
FONT = ROOT / "assets" / "fonts" / "NanumGothic.ttf"  # 한글이 깨지지 않게 폰트 파일을 직접 쓴다 (OS마다 기본 폰트가 다름)
NOTICE = "가상 데이터로 만든 리포트입니다. 진단이 아니며, 판단은 의료진과 상의하세요."

# 그래프 한글 폰트는 불러올 때 한 번만 등록한다 (리포트마다 등록하면 폰트 목록이 계속 늘어난다)
font_manager.fontManager.addfont(str(FONT))
plt.rcParams["font.family"] = font_manager.FontProperties(fname=str(FONT)).get_name()

# 통계에서 뺄 값: 오류 의심(suspect)과, 재측정으로 대체된 원래 측정 (ERD: retake_of)
VALID = ("patient_id = ? AND measured_at >= ? AND COALESCE(judgement, '') != 'suspect' "
         "AND id NOT IN (SELECT retake_of FROM measurement WHERE retake_of IS NOT NULL)")


def _now() -> datetime:
    return clock.now()  # 가상 시계: 알림 플로우와 같은 날짜·시각을 쓴다


def report_path(day: datetime | None = None) -> Path:
    return OUTPUT_DIR / f"report_{day or _now():%Y%m%d}.pdf"


def _stats(values: list) -> str:
    if not values:
        return "기록 없음"
    return f"평균 {round(sum(values) / len(values))} (최저 {min(values)}, 최고 {max(values)}, {len(values)}회)"


def collect(days: int) -> dict:
    """리포트에 들어갈 숫자와 목록을 DB에서 읽어 계산한다. 그림·PDF와 나눠 두어 테스트하기 쉽게 했다."""
    pid, now = config.PATIENT_ID, _now()
    since = f"{now.date() - timedelta(days=days)}"
    with connect() as conn:
        def rows(sql, *args):
            return conn.execute(sql, (pid, *args)).fetchall()

        bp = rows(f"SELECT measured_at, systolic, diastolic FROM measurement WHERE {VALID} AND kind = 'bp' "
                  "ORDER BY measured_at", since)
        glucose = rows(f"SELECT measured_at, glucose FROM measurement WHERE {VALID} AND kind = 'glucose' "
                       "ORDER BY measured_at", since)
        pulse = rows(f"SELECT pulse FROM measurement WHERE {VALID} AND pulse IS NOT NULL", since)
        doses = dict(rows("SELECT status, COUNT(*) FROM dose_log WHERE patient_id = ? AND dose_date >= ? "
                          "GROUP BY status", since))
        rhythm = rows("SELECT COUNT(*) FROM rhythm_event WHERE patient_id = ? AND occurred_at >= ?", since)[0][0]
        nxt = rows("SELECT start_at, title FROM appointment WHERE patient_id = ? AND approved = 1 AND start_at >= ? "
                   "ORDER BY start_at LIMIT 1", f"{now:%Y-%m-%d %H:%M:%S}")
        questions = [r[0] for r in rows("SELECT question FROM doctor_question WHERE patient_id = ? "
                                        "AND created_at >= ? ORDER BY created_at", since)]
    return {
        "days": days,
        "appointment": f"{nxt[0]['start_at'][:16]} {nxt[0]['title']}" if nxt else "등록된 일정 없음",
        "bp_rows": bp,
        "glucose_rows": glucose,
        "systolic": _stats([r["systolic"] for r in bp]),
        "diastolic": _stats([r["diastolic"] for r in bp]),
        "glucose": _stats([r["glucose"] for r in glucose]),
        "pulse": _stats([r["pulse"] for r in pulse]),
        "taken": doses.get("taken", 0), "late": doses.get("late", 0), "missed": doses.get("missed", 0),
        "rhythm": rhythm,
        "questions": questions,
    }


def _chart(data: dict) -> io.BytesIO | None:
    """혈압·혈당 추이 그래프를 PNG로 만든다. 기록이 없으면 그리지 않는다."""
    if not data["bp_rows"] and not data["glucose_rows"]:
        return None
    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(8, 5), sharex=False)
    when = [r["measured_at"][5:16] for r in data["bp_rows"]]  # 날짜+시각: 하루 2번 재도 점이 겹치지 않게
    ax1.plot(when, [r["systolic"] for r in data["bp_rows"]], marker="o", label="수축기")
    ax1.plot(when, [r["diastolic"] for r in data["bp_rows"]], marker="o", label="이완기")
    ax1.set_title("혈압 (mmHg)")
    ax1.legend()
    ax2.plot([r["measured_at"][5:16] for r in data["glucose_rows"]], [r["glucose"] for r in data["glucose_rows"]],
             marker="o", color="tab:green")
    ax2.set_title("혈당 (mg/dL)")
    for ax in (ax1, ax2):
        ax.tick_params(axis="x", labelrotation=45, labelsize=7)
    fig.tight_layout()
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=120)
    plt.close(fig)  # 닫지 않으면 리포트를 만들 때마다 메모리에 그림이 쌓인다
    buf.seek(0)
    return buf


class _ReportPDF(FPDF):
    def footer(self):
        # 모든 쪽 아래에 "가상 데이터" 표기 (시나리오 ⑨, 기획서 안전장치)
        self.set_y(-15)
        self.set_font("Nanum", size=8)
        self.cell(0, 8, NOTICE, align="C")


def write_pdf(data: dict, path: Path) -> None:
    pdf = _ReportPDF()
    pdf.add_font("Nanum", fname=str(FONT))
    pdf.add_page()

    def line(text, size=11, gap=7):
        pdf.set_font("Nanum", size=size)
        pdf.multi_cell(0, gap, text, new_x="LMARGIN", new_y="NEXT")

    line(f"진료 리포트 (최근 {data['days']}일, 가상 데이터)", size=16, gap=10)
    line(f"작성: {_now():%Y-%m-%d %H:%M}", size=9)
    line(f"\n다음 진료: {data['appointment']}", size=13, gap=8)
    line("\n[측정 통계] 오류 의심·재측정으로 표시된 값은 뺐어요", size=13, gap=8)
    line(f"수축기 혈압: {data['systolic']}\n이완기 혈압: {data['diastolic']}\n"
         f"혈당: {data['glucose']}\n맥박: {data['pulse']}")
    chart = _chart(data)
    if chart:
        pdf.image(chart, w=170)
    line("\n[복약]", size=13, gap=8)
    line(f"제때 먹음 {data['taken']}회 · 늦게 먹음 {data['late']}회 · 복용 여부 미확인 {data['missed']}회")
    line(f"\n[불규칙 리듬 기록] {data['rhythm']}건", size=13, gap=8)
    line("\n[진료 때 물어볼 질문]", size=13, gap=8)
    line("\n".join(f"{i}. {q}" for i, q in enumerate(data["questions"], 1)) or "저장된 질문 없음")
    OUTPUT_DIR.mkdir(exist_ok=True)
    pdf.output(str(path))


@tool(parse_docstring=True)
def make_report(days: int = 14) -> str:
    """진료 때 보여 줄 리포트 PDF를 만든다. 다음 진료 일정, 혈압·혈당·맥박 통계와 그래프, 복약 횟수, 불규칙 리듬 기록, 물어볼 질문 목록이 들어간다.

    Args:
        days: 리포트에 넣을 기간(일). 1~31. 생략하면 14(2주). 오늘 기록도 함께 넣는다.
    """
    if not 1 <= days <= 31:
        return "기간은 1~31일 사이로 다시 요청하세요. 예: days=14"
    data = collect(days)
    path = report_path()
    write_pdf(data, path)
    return (f"최근 {days}일 진료 리포트 PDF를 만들었어요 ({path.name}). "
            f"다음 진료: {data['appointment']}. 수축기 혈압 {data['systolic']}, 이완기 혈압 {data['diastolic']}, "
            f"혈당 {data['glucose']}, 맥박 {data['pulse']}. "
            f"복약: 늦게 {data['late']}회, 복용 여부 미확인 {data['missed']}회. 불규칙 리듬 기록 {data['rhythm']}건. "
            f"물어볼 질문 {len(data['questions'])}개.")
