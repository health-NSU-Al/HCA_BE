"""약·질환 정보 검색 도구 (시나리오 ④ 자몽주스, ⑤ 두 배 복용 금지 근거)."""

from functools import lru_cache

from langchain_community.vectorstores import FAISS
from langchain_core.documents import Document
from langchain_core.tools import tool

import config
from rag.build_index import DISTANCE, INDEX_DIR, make_embeddings

NOT_FOUND_MESSAGE = (
    "가지고 있는 근거 문서에서 확인할 수 없어요. 의사나 약사에게 물어봐 주세요."
)
NO_INDEX_MESSAGE = (
    "문서 색인이 아직 없어요. python3 src/rag/build_index.py를 먼저 실행해 주세요."
)

# 처방 5종의 제품명·성분명
OUR_DRUGS = (
    "미카르디스", "텔미사르탄", "콩코르", "비소프롤롤", "자렐토", "리바록사반",
    "다이아벡스", "메트포르민", "리피토", "아토르바스타틴",
)
# 흔히 묻는 처방 밖 약. 점수만으로는 안 걸러져서(타이레놀 0.58) 코드로 한 번 더 막는다
OTHER_DRUGS = (
    "타이레놀", "아세트아미노펜", "아스피린", "이부프로펜", "게보린", "판콜",
    "두통약", "진통제", "감기약", "항생제", "수면제", "탈모약", "소화제", "변비약",
)


def is_other_drug_only(question: str) -> bool:
    """처방에 없는 약만 묻는 질문인지 확인한다.

    Args:
        question: 사용자 질문.

    Returns:
        처방 밖 약 이름이 있고 처방 5종 이름은 하나도 없으면 True.
        "자렐토랑 아스피린"처럼 우리 약이 함께 있으면 상호작용을 찾아야 하므로 False.
    """
    text = question.replace(" ", "")
    if any(name in text for name in OUR_DRUGS):
        return False
    return any(name in text for name in OTHER_DRUGS)


@lru_cache(maxsize=1)
def load_index() -> FAISS:
    """저장해 둔 인덱스를 한 번만 연다.

    Returns:
        FAISS 인덱스.
    """
    # 우리가 build_index.py로 만든 파일만 열기 때문에 pickle 읽기를 허용한다
    return FAISS.load_local(
        str(INDEX_DIR),
        make_embeddings(local_only=True),
        distance_strategy=DISTANCE,
        allow_dangerous_deserialization=True,
    )


def find_evidence(question: str, k: int = 3) -> list[Document]:
    """임계값을 넘는 근거 조각을 찾는다.

    Args:
        question: 사용자 질문.
        k: 가져올 조각 수.

    Returns:
        점수가 임계값 이상인 조각. 가장 비슷한 것이 앞에 온다.
    """
    # relevance_scores 함수는 내적 점수를 뒤집으므로, 원래 점수(코사인, 클수록 비슷)를 쓴다
    results = load_index().similarity_search_with_score(question, k=k)
    return [doc for doc, score in results if score >= config.RAG_THRESHOLD]


def format_evidence(doc: Document) -> str:
    """조각에 출처 표시를 붙인다.

    Args:
        doc: 검색된 조각. 첫 줄은 임베딩용 머리말이다.

    Returns:
        "출처: 문서 · 종류 · 조항 · p.N"과 본문.
    """
    meta = doc.metadata
    labels = [meta[k] for k in ("drug", "doc_type", "section") if meta[k]]
    source = " · ".join(labels + [f"p.{meta['page'] + 1}"])
    body = doc.page_content.split("\n", 1)[1]
    return f"출처: {source}\n{body}"


@tool(parse_docstring=True)
def search_health_docs(question: str) -> str:
    """처방약 5종의 허가정보와 고혈압·당뇨병·부정맥·이상지질혈증 진료지침을 검색한다.

    약의 효능, 주의사항, 음식·약 상호작용, 약을 잊었을 때, 질환 생활 관리 질문에 쓴다.
    답할 때는 출처를 함께 말한다. 진단이나 용량 조절은 하지 않는다.

    Args:
        question: 사용자의 질문. 예: "자몽주스 마셔도 돼?"
    """
    if is_other_drug_only(question):
        return NOT_FOUND_MESSAGE
    if not (INDEX_DIR / "index.faiss").exists():
        return NO_INDEX_MESSAGE
    evidence = find_evidence(question)
    if not evidence:
        return NOT_FOUND_MESSAGE
    return "\n\n".join(format_evidence(doc) for doc in evidence)
