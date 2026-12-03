"""RAG 테스트 (시나리오 ④ 자몽주스, ⑤ 두 배 복용 금지).

위쪽은 글자 자르기만 확인해 모델 없이 돈다.
아래쪽 검색 테스트는 인덱스가 있어야 돈다: python3 src/rag/build_index.py
"""

from pathlib import Path

import pytest

from rag.chunking import clean_lines, split_articles

INDEX_FILE = Path(__file__).resolve().parents[1] / "src" / "rag" / "index" / "index.faiss"
need_index = pytest.mark.skipif(
    not INDEX_FILE.exists(), reason="인덱스 없음: python3 src/rag/build_index.py"
)


def test_PDF의_널문자와_연속_중복_줄을_정리한다() -> None:
    """Given PDF에서 뽑은 글 / When 정리 / Then 띄어쓰기가 살고 중복 줄은 하나."""
    raw = "4)\x00이\x00약의\x00전환\n4)\x00이\x00약의\x00전환\n\n본문"

    assert clean_lines(raw) == ["4) 이 약의 전환", "본문"]


def test_긴_조항은_항목_단위로_자르고_조항명을_남긴다() -> None:
    """Given 500자를 넘는 상호작용 조항 / When 자름 / Then 자몽주스 항목이 한 조각."""
    lines = [
        (7, "6. 상호작용"),
        (7, "1) 다른 약 : " + "가" * 600),
        (8, "17) 자몽주스 : 자몽주스는 CYP3A4를 억제한다."),
    ]

    chunks = split_articles(lines)

    grapefruit = chunks[-1]
    assert grapefruit.section == "6. 상호작용 > 17) 자몽주스"
    assert grapefruit.page == 8
    assert "CYP3A4" in grapefruit.text


def test_짧은_조항은_항목을_묶어_한_조각으로_둔다() -> None:
    """Given 짧은 항목만 있는 조항 / When 자름 / Then 조항 전체가 한 조각."""
    lines = [
        (0, "2. 다음 환자에는 투여하지 말 것."),
        (0, "1) 과민반응 환자"),
        (0, "2) 근질환 환자"),
    ]

    chunks = split_articles(lines)

    assert len(chunks) == 1
    assert chunks[0].section == "2. 다음 환자에는 투여하지 말 것."
    assert "근질환" in chunks[0].text


def test_쪽이_바뀌며_반복되는_줄은_한_번만_넣는다() -> None:
    """Given 앞쪽 끝 줄이 다음 쪽 처음에 다시 나옴 / When 자름 / Then 한 번만."""
    sentence = "만약 이 약의 복용을 잊었을 경우, 다음과 같이 놓친 용량을 복용한다."
    lines = [(0, "4) 이 약의 복용을 잊었을 경우"), (0, sentence), (1, sentence)]

    chunks = split_articles(lines)

    assert chunks[0].text.count("놓친 용량") == 1


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("타이레놀은 하루에 몇 알까지 먹어?", True),
        ("탈모약 부작용", True),
        ("자렐토랑 아스피린 같이 먹어도 돼?", False),
        ("자몽주스 마셔도 돼?", False),
    ],
)
def test_처방에_없는_약만_묻는_질문을_가려낸다(question: str, expected: bool) -> None:
    """Given 처방 5종 / When 약 질문 / Then 처방 밖 약만 묻는지 판단.

    Args:
        question: 사용자 질문.
        expected: 처방 밖 약만 묻는 질문이면 True.
    """
    from rag.search import is_other_drug_only

    assert is_other_drug_only(question) is expected


@need_index
def test_자몽주스_질문은_리피토_주의사항을_출처와_함께_찾는다() -> None:
    """Given 리피토 허가정보 인덱스 / When 자몽주스 질문 / Then 조항명·쪽수 출처."""
    from rag.search import search_health_docs

    answer = search_health_docs.invoke({"question": "점심에 자몽주스 마셔도 돼?"})

    assert "리피토" in answer
    assert "자몽주스" in answer
    assert "p." in answer


@need_index
def test_두배_복용_질문은_자렐토_용법용량을_찾는다() -> None:
    """Given 자렐토 인덱스 / When 놓친 약 질문 / Then 두 배 금지 근거."""
    from rag.search import search_health_docs

    answer = search_health_docs.invoke(
        {"question": "리바록사반 먹는 걸 잊었는데 두 배로 먹어도 돼?"}
    )

    assert "자렐토" in answer
    assert "두배" in answer.replace(" ", "")


@need_index
def test_관련_문서가_없으면_확인할_수_없다고_답한다() -> None:
    """Given 우리 문서에 없는 주제 / When 질문 / Then 정해진 문구."""
    from rag.search import NOT_FOUND_MESSAGE, search_health_docs

    answer = search_health_docs.invoke({"question": "내일 서울에 비 와?"})

    assert answer == NOT_FOUND_MESSAGE
