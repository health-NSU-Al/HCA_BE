"""측정값 판정 규칙. LLM은 이 결과를 바꿀 수 없다.

판정값은 DB의 measurement.judgement와 같다:
"normal"(정상) / "out"(범위 밖) / "suspect"(측정 오류 의심) / "danger"(위험)
"""

# 위험 판정이면 LLM을 거치지 않고 이 문장을 그대로 보여 준다.
EMERGENCY_MESSAGE = "즉시 119 또는 의료진에게 연락하세요"

# 대한고혈압학회 2026 고혈압 진료지침 PDF 15쪽: 당뇨병 동반 고혈압은 130/80 미만
BP_TARGET_SYS = 130
BP_TARGET_DIA = 80
# 같은 지침 PDF 13쪽: 급성 중증 고혈압 정의(180/110 이상).
# 이 수치에서 응급 문구를 내는 것은 안전 쪽으로 정한 우리 팀 규칙이다.
BP_DANGER_SYS = 180
BP_DANGER_DIA = 110
# 지침이 아닌 우리 팀 규칙: 최근 2주 평균과 수축기가 이만큼 다르면 다시 재게 한다
BP_SUSPECT_DIFF = 30

# 대한당뇨병학회 2025 당뇨병 진료지침 PDF 23쪽: 연속혈당측정 목표범위 70~180 mg/dL.
# 1회 측정값에도 이 범위를 적용하는 것은 우리 팀 규칙이다.
GLUCOSE_LOW = 70
GLUCOSE_HIGH = 180
# 같은 지침 PDF 27쪽: 54 mg/dL 미만은 부정맥·사망 위험이 커지는 저혈당
GLUCOSE_DANGER = 54


def judge_bp(
    systolic: int, diastolic: int, recent_avg_sys: float | None = None
) -> str:
    """혈압 측정값을 판정한다.

    위험을 가장 먼저 본다. 측정 오류일 수 있어도 응급 안내가 먼저이기 때문이다.

    Args:
        systolic: 수축기 혈압 (예: 138).
        diastolic: 이완기 혈압 (예: 86).
        recent_avg_sys: 최근 2주 수축기 평균. 없으면 오류 의심 판정을 건너뛴다.

    Returns:
        "normal" / "out" / "suspect" / "danger" 중 하나.
    """
    if systolic >= BP_DANGER_SYS or diastolic >= BP_DANGER_DIA:
        return "danger"
    if recent_avg_sys is not None:
        if abs(systolic - recent_avg_sys) >= BP_SUSPECT_DIFF:
            return "suspect"
    if systolic >= BP_TARGET_SYS or diastolic >= BP_TARGET_DIA:
        return "out"
    return "normal"


def judge_glucose(value: int) -> str:
    """혈당 측정값을 판정한다.

    Args:
        value: 혈당 mg/dL (예: 195).

    Returns:
        "normal" / "out" / "danger" 중 하나.
    """
    if value < GLUCOSE_DANGER:
        return "danger"
    if value < GLUCOSE_LOW or value > GLUCOSE_HIGH:
        return "out"
    return "normal"
