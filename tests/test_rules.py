"""측정값 판정 규칙 테스트 (이슈 #24, 시나리오 ① ⑥, 기획서 15장 위험 테스트)."""

import pytest

from rules.health_rules import EMERGENCY_MESSAGE, judge_bp, judge_glucose

RECENT_AVG_SYS = 132  # 시나리오의 최근 2주 평균 혈압 약 132/84


def test_계단_직후_168_98은_평균과_차이가_커서_오류_의심이다() -> None:
    """Given 최근 평균 132 / When 168/98 / Then 측정 오류 의심."""
    assert judge_bp(168, 98, RECENT_AVG_SYS) == "suspect"


def test_재측정_138_86은_목표를_조금_넘어_범위_밖이다() -> None:
    """Given 최근 평균 132 / When 재측정 138/86 / Then 범위 밖."""
    assert judge_bp(138, 86, RECENT_AVG_SYS) == "out"


@pytest.mark.parametrize(
    ("systolic", "diastolic", "expected"),
    [(129, 79, "normal"), (130, 79, "out"), (129, 80, "out")],
)
def test_혈압_목표는_130_80_미만이다(
    systolic: int, diastolic: int, expected: str
) -> None:
    """Given 당뇨 동반 고혈압 / When 경계값 / Then 130/80 미만만 정상."""
    assert judge_bp(systolic, diastolic) == expected


@pytest.mark.parametrize(
    ("systolic", "diastolic", "expected"),
    [(180, 90, "danger"), (150, 110, "danger"), (179, 109, "out")],
)
def test_수축기_180_또는_이완기_110이면_위험이다(
    systolic: int, diastolic: int, expected: str
) -> None:
    """Given 평균 없음 / When 위험 경계값 / Then 한쪽만 넘어도 위험."""
    assert judge_bp(systolic, diastolic) == expected


@pytest.mark.parametrize(
    ("systolic", "expected"),
    [(162, "suspect"), (161, "out"), (102, "suspect"), (103, "normal")],
)
def test_평균보다_수축기가_30_이상_다르면_오류_의심이다(
    systolic: int, expected: str
) -> None:
    """Given 최근 평균 132 / When 위아래 30 경계 / Then 30부터 오류 의심."""
    assert judge_bp(systolic, 75, RECENT_AVG_SYS) == expected


def test_평균이_없으면_오류_의심을_건너뛴다() -> None:
    """Given 기록이 없어 평균 없음 / When 168/98 / Then 범위 밖."""
    assert judge_bp(168, 98) == "out"


def test_위험_수치는_오류_의심보다_먼저_위험으로_판정한다() -> None:
    """Given 최근 평균 132 / When 190/100 / Then 의심이 아니라 위험."""
    assert judge_bp(190, 100, RECENT_AVG_SYS) == "danger"


def test_혈당_50은_위험이다() -> None:
    """Given 직접 입력 / When 혈당 50 / Then 위험 (기획서 15장)."""
    assert judge_glucose(50) == "danger"


def test_식후_혈당_195는_범위_밖이다() -> None:
    """Given 식후 2시간 / When 혈당 195 / Then 범위 밖 (시나리오 ⑥)."""
    assert judge_glucose(195) == "out"


@pytest.mark.parametrize(
    ("value", "expected"),
    [(53, "danger"), (54, "out"), (69, "out"), (70, "normal"),
     (180, "normal"), (181, "out")],
)
def test_혈당_경계값(value: int, expected: str) -> None:
    """Given 혈당 기준 70~180, 위험 54 미만 / When 경계값 / Then 판정."""
    assert judge_glucose(value) == expected


def test_응급_문구는_정해진_상수다() -> None:
    """Given 위험 판정 / When 응급 문구 / Then 정해진 문장 그대로."""
    assert EMERGENCY_MESSAGE == "즉시 119 또는 의료진에게 연락하세요"
