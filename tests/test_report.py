"""진료 리포트 PDF 도구 테스트 (이슈 #19, 시나리오 ⑨). LLM·네트워크를 부르지 않는다.

DB는 임시 파일, PDF 저장 폴더(OUTPUT_DIR)는 tmp_path로 바꿔 실제 health.db·outputs/를 건드리지 않는다.
"""
from datetime import date, timedelta

import gradio as gr
import pytest

import app
import config
import tools.report_tools as rt
from agent.run_agent import NEED_APPROVAL
from agent.tool_registry import TOOLS
from db import database
from db.seed_fake_data import BP_CYCLE, GLUCOSE_CYCLE, HISTORY_DAYS, seed
from tools.question_tools import save_doctor_question
from tools.report_tools import collect, make_report

TODAY = date.today()
PID = config.PATIENT_ID


@pytest.fixture(autouse=True)
def out_dir(tmp_path, monkeypatch):
    # 왜: 테스트가 실제 outputs/ 폴더에 PDF를 남기지 않게 저장 위치를 임시 폴더로 바꾼다
    out = tmp_path / "outputs"
    monkeypatch.setattr(rt, "OUTPUT_DIR", out)
    monkeypatch.setattr(database, "DB_PATH", tmp_path / "test.db")
    return out


@pytest.fixture
def seeded():
    seed(TODAY)


@pytest.fixture
def pdf_text(monkeypatch):
    # PDF 안 글자는 폰트 부분집합+압축이라 그대로 읽을 수 없다(pypdf 미설치).
    # 대신 PDF에 쓰는 함수(cell·multi_cell)에 들어간 글자를 모은다
    texts = []
    for name in ("cell", "multi_cell"):
        original = getattr(rt.FPDF, name)

        def spy(self, *args, _original=original, **kwargs):
            text = kwargs.get("text", args[2] if len(args) > 2 else "")
            texts.append(str(text))
            return _original(self, *args, **kwargs)

        monkeypatch.setattr(rt._ReportPDF, name, spy)
    return texts


def add(sql, *args):
    with database.connect() as conn:
        return conn.execute(sql, args).lastrowid


def day(offset):
    return f"{TODAY + timedelta(days=offset)}"


def stats(values):
    # 기대값은 리포트 코드와 별개로 여기서 직접 계산한다
    return f"평균 {round(sum(values) / len(values))} (최저 {min(values)}, 최고 {max(values)}, {len(values)}회)"


# ----- 1. 정상: PDF 생성 -----

def test_리포트_PDF를_만들고_파일이름과_통계를_문장으로_돌려준다(seeded, out_dir, pdf_text):
    # 왜: 시나리오 ⑨의 핵심. 파일이 실제로 생기고, 모델이 그대로 읽을 문장에 코드가 계산한 숫자가 있어야 한다
    result = make_report.invoke({})
    path = rt.report_path()
    assert path.parent == out_dir and path.exists()
    data = path.read_bytes()
    assert data.startswith(b"%PDF") and len(data) > 10_000  # 그래프 그림이 들어가 크기가 크다
    assert b"NanumGothic" in data  # 한글 폰트가 PDF에 들어갔다 (기본 폰트면 한글이 깨짐)
    assert path.name in result
    assert "최근 14일" in result
    assert stats([s for s, _ in (BP_CYCLE * 3)[:HISTORY_DAYS]]) in result
    assert "물어볼 질문 0개" in result
    joined = "\n".join(pdf_text)
    assert "가상 데이터" in joined and rt.NOTICE in joined  # 모든 쪽 아래 안내 문구 (footer)
    assert "진료 리포트" in joined and "제때 먹음 28회" in joined


# ----- 2. 통계가 seed에서 직접 계산한 값과 같음, suspect·재측정 전 값 제외 -----

def test_통계는_seed_값과_같다(seeded):
    # 왜: 숫자는 LLM이 아니라 코드가 계산해야 하고, 그 계산이 맞는지 원본 값으로 확인한다
    data = collect(14)
    sys_ = [BP_CYCLE[i % 5][0] for i in range(HISTORY_DAYS)]
    dia_ = [BP_CYCLE[i % 5][1] for i in range(HISTORY_DAYS)]
    glu_ = [GLUCOSE_CYCLE[i % 5] for i in range(HISTORY_DAYS)]
    assert data["systolic"] == stats(sys_)
    assert data["diastolic"] == stats(dia_)
    assert data["glucose"] == stats(glu_)
    assert data["pulse"] == "기록 없음"  # seed에 맥박이 없다
    assert (data["taken"], data["late"], data["missed"]) == (HISTORY_DAYS * 2, 0, 0)


def test_오류_의심_값과_재측정_전_값은_통계에서_빠진다(seeded):
    # 왜: 측정 오류(250)나 다시 잰 원래 값(200)이 평균·최고에 들어가면 의사에게 잘못된 숫자를 보여 준다
    t = f"{day(0)} 06:00:00"
    add("INSERT INTO measurement (patient_id, kind, systolic, diastolic, pulse, measured_at, source, judgement) "
        "VALUES (?, 'bp', 250, 150, 70, ?, 'device', 'suspect')", PID, t)
    first = add("INSERT INTO measurement (patient_id, kind, systolic, diastolic, pulse, measured_at, source, judgement) "
                "VALUES (?, 'bp', 200, 120, 80, ?, 'device', 'out')", PID, t)
    add("INSERT INTO measurement (patient_id, kind, systolic, diastolic, pulse, measured_at, source, judgement, retake_of) "
        "VALUES (?, 'bp', 140, 90, 76, ?, 'device', 'normal', ?)", PID, t, first)
    data = collect(14)
    sys_ = [BP_CYCLE[i % 5][0] for i in range(HISTORY_DAYS)] + [140]
    assert data["systolic"] == stats(sys_)
    assert "250" not in data["systolic"] and "200" not in data["systolic"]
    assert data["pulse"] == stats([76])  # 맥박도 같은 규칙으로 뺀다
    assert all(r["systolic"] not in (200, 250) for r in data["bp_rows"])  # 그래프에도 안 들어감


def test_기간_밖_측정은_빠진다(seeded):
    # 왜: "최근 N일" 리포트에 더 오래된 값이 섞이면 안 된다
    data = collect(3)
    assert data["systolic"] == stats([BP_CYCLE[i % 5][0] for i in range(3)])


# ----- 3. 복약·리듬·다음 진료·질문 -----

def test_복약_상태별_횟수와_리듬_건수(seeded):
    # 왜: 늦게 먹음·놓침 횟수는 의사가 보는 핵심 숫자이고, 기간 밖 기록은 세지 않아야 한다
    add("INSERT INTO dose_log (patient_id, dose_date, slot, status, checked_at) VALUES (?, ?, 'morning', 'late', ?)",
        PID, day(0), f"{day(0)} 10:30:00")
    add("INSERT INTO dose_log (patient_id, dose_date, slot, status, checked_at) VALUES (?, ?, 'evening', 'missed', ?)",
        PID, day(0), f"{day(0)} 23:00:00")
    add("INSERT INTO dose_log (patient_id, dose_date, slot, status, checked_at) VALUES (?, ?, 'morning', 'missed', ?)",
        PID, day(-20), f"{day(-20)} 23:00:00")  # 기간 밖
    for offset in (-1, -2, -20):
        add("INSERT INTO rhythm_event (patient_id, occurred_at, heart_rate) VALUES (?, ?, 120)",
            PID, f"{day(offset)} 03:00:00")
    data = collect(14)
    assert (data["taken"], data["late"], data["missed"]) == (HISTORY_DAYS * 2, 1, 1)
    assert data["rhythm"] == 2
    result = make_report.invoke({"days": 14})
    assert "늦게 1회, 복용 여부 미확인 1회" in result and "불규칙 리듬 기록 2건" in result


def test_다음_진료는_승인된_미래_일정_중_가장_가까운_것(seeded):
    # 왜: 지난 일정이나 승인 안 된 일정을 "다음 진료"로 보여 주면 환자가 잘못 찾아간다
    add("INSERT INTO appointment (patient_id, title, start_at, approved) VALUES (?, '지난 진료', ?, 1)",
        PID, f"{day(-1)} 10:00:00")
    add("INSERT INTO appointment (patient_id, title, start_at, approved) VALUES (?, '승인 안 됨', ?, 0)",
        PID, f"{day(1)} 10:00:00")
    add("INSERT INTO appointment (patient_id, title, start_at, approved) VALUES (?, '병원 진료', ?, 1)",
        PID, f"{day(7)} 10:00:00")
    add("INSERT INTO appointment (patient_id, title, start_at, approved) VALUES (?, '병원 진료', ?, 1)",
        PID, f"{day(3)} 09:30:00")
    assert collect(14)["appointment"] == f"{day(3)} 09:30 병원 진료"


def test_일정이_없으면_안내_문장(seeded):
    # 왜: 일정이 없을 때 빈칸·None이 PDF에 찍히면 안 된다
    assert collect(14)["appointment"] == "등록된 일정 없음"


def test_저장한_질문이_순서와_원문_그대로_리포트에_나온다(seeded, pdf_text):
    # 왜: 시나리오 ② → ⑨ 연결. 대화 중 저장한 질문을 진료 때 그대로 물어볼 수 있어야 한다
    qs = ["혈압이 높을 때 약을 더 먹어도 되나요?", "메트포르민은 식후에 먹어야 하나요?  (밤에 잊으면?)"]
    for q in qs:
        save_doctor_question.invoke({"question": q})
    assert collect(14)["questions"] == [q.strip() for q in qs]
    result = make_report.invoke({})
    assert "물어볼 질문 2개" in result
    joined = "\n".join(pdf_text)
    assert f"1. {qs[0]}\n2. {qs[1]}" in joined


# ----- 4. 빈 DB -----

def test_기록이_없어도_예외_없이_PDF를_만든다(pdf_text, monkeypatch):
    # 왜: 첫 사용자처럼 기록이 하나도 없어도 리포트가 죽지 않아야 하고, 빈 그래프를 그리지 않아야 한다
    database.init_db()
    drawn = []
    monkeypatch.setattr(rt.FPDF, "image", lambda *a, **k: drawn.append(1))
    result = make_report.invoke({})
    assert rt.report_path().exists()
    assert drawn == []
    data = collect(14)
    assert data["systolic"] == data["glucose"] == data["pulse"] == "기록 없음"
    assert (data["taken"], data["late"], data["missed"], data["rhythm"]) == (0, 0, 0, 0)
    assert "기록 없음" in result and "물어볼 질문 0개" in result
    assert "저장된 질문 없음" in "\n".join(pdf_text)


# ----- 5. 잘못된 값 -----

@pytest.mark.parametrize("days", [0, 32, -1])
def test_기간이_범위_밖이면_안내하고_파일을_만들지_않는다(seeded, out_dir, days):
    # 왜: 도구 오류는 예외가 아니라 다시 요청할 방법을 알려 주는 문장이어야 한다
    result = make_report.invoke({"days": days})
    assert "1~31" in result
    assert not out_dir.exists() or not any(out_dir.iterdir())


@pytest.mark.parametrize("days", [1, 31])
def test_기간_경계값은_만든다(seeded, days):
    # 왜: 범위 검사가 한 칸 어긋나면(< 대신 <=) 1일·31일 요청이 막힌다
    assert "PDF를 만들었어요" in make_report.invoke({"days": days})


# ----- 6. 도구 등록·권한 -----

def test_환자ID는_인자에_없고_승인_없이_실행되는_도구():
    # 왜: 환자 ID를 모델이 고르면 남의 리포트를 만들 수 있다. 리포트는 되돌릴 수 있는 쓰기라 승인 버튼이 필요 없다
    assert list(make_report.args) == ["days"]
    assert not any("patient" in k for k in make_report.args)
    assert make_report in TOOLS
    assert "make_report" not in NEED_APPROVAL


# ----- 7. 화면: 다운로드 칸 -----

def test_리포트를_만들었으면_다운로드_칸에_파일을_띄운다(seeded):
    # 왜: 사용자가 화면에서 바로 PDF를 받아야 시연(⑨)이 끝난다
    result = make_report.invoke({})
    update = app.report_file([{"tool": "make_report", "args": {}, "result": result}])
    assert update == gr.update(value=str(rt.report_path()), visible=True)


def test_다시_만들다_실패하면_예전_PDF를_띄우지_않는다(seeded):
    # 왜: 같은 날 두 번째 생성이 실패했는데 아침 PDF가 새 것처럼 보이면 안 된다 (QA 지적)
    make_report.invoke({})  # 아침에 만든 오늘 날짜 PDF가 이미 있음
    failed = "[도구 실행 오류] PermissionError. 아니면 다시 부르지 말고 지금은 확인할 수 없다고 사용자에게 알리세요."
    assert app.report_file([{"tool": "make_report", "args": {}, "result": failed}]) == gr.skip()


def test_리포트_도구가_없거나_파일이_없으면_다운로드_칸을_그대로_둔다(seeded):
    # 왜: 다른 질문에 답할 때마다 다운로드 칸이 바뀌거나, 없는 파일을 띄우면 안 된다
    assert app.report_file([]) == gr.skip()
    assert app.report_file([{"tool": "check_medication", "args": {}, "result": "기록"}]) == gr.skip()
    # make_report가 범위 오류로 파일을 안 만든 경우
    make_report.invoke({"days": 0})
    assert app.report_file([{"tool": "make_report", "args": {"days": 0}, "result": "1~31"}]) == gr.skip()
