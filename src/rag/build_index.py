"""rag/docs/의 문서로 FAISS 인덱스를 만든다. 실행: python3 src/rag/build_index.py"""

import re
import sys
import unicodedata
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # src/를 import 경로에

from langchain_community.document_loaders import PyPDFLoader
from langchain_community.embeddings import HuggingFaceEmbeddings
from langchain_community.vectorstores import FAISS
from langchain_community.vectorstores.utils import DistanceStrategy
from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter

from rag.chunking import MAX_CHARS, clean_lines, join_lines, split_articles

RAG_DIR = Path(__file__).resolve().parent
DOCS_DIR = RAG_DIR / "docs"
INDEX_DIR = RAG_DIR / "index"
EMBEDDING_MODEL = "BAAI/bge-m3"
# 저장할 때와 열 때 같아야 한다. 정규화한 벡터의 내적 = 코사인 유사도(클수록 비슷)
DISTANCE = DistanceStrategy.MAX_INNER_PRODUCT

DOC_TYPES = {"EE": "효능·효과", "UD": "용법·용량", "NB": "사용상의 주의사항"}

# 학회 진료지침은 환자 안내에 필요한 쪽만 쓴다(약물치료·용량·시술 장은 뺌).
# 파일 이름의 낱말 → (출처 이름, [(시작 쪽, 끝 쪽, 주제)]). 쪽은 PDF 뷰어 기준(1부터)
GUIDELINE_PAGES = {
    "고혈압": ("대한고혈압학회 2026 고혈압 진료지침", [
        (21, 22, "고혈압의 정의와 혈압 분류"), (27, 27, "소금 섭취와 고혈압"),
        (43, 45, "가정혈압 측정"), (72, 79, "고혈압 생활요법"),
    ]),
    "당뇨병": ("대한당뇨병학회 2025 당뇨병 진료지침", [
        (23, 24, "혈당조절 목표"), (46, 48, "저혈당 관리"),
    ]),
    "부정맥": ("대한부정맥학회 2024 부정맥 진료지침", [
        (19, 20, "심방세동의 정의와 진단"), (29, 32, "심방세동 선별검사"),
        (86, 87, "심방세동 위험인자와 생활 관리"),
    ]),
    "이상지질혈증": ("대한지질동맥경화학회 2026 이상지질혈증 진료지침", [
        (71, 72, "이상지질혈증 식사요법"), (86, 86, "금연"), (88, 88, "음주 관리"),
        (99, 99, "운동요법"), (124, 125, "스타틴 부작용"),
    ]),
}


def make_embeddings(local_only: bool = False) -> HuggingFaceEmbeddings:
    """저장과 검색에 같이 쓰는 임베딩 모델을 만든다.

    Args:
        local_only: True면 내려받아 둔 모델만 쓴다(시연 중 인터넷이 끊겨도 검색).

    Returns:
        정규화한 벡터를 내는 bge-m3 임베딩.
    """
    return HuggingFaceEmbeddings(
        model_name=EMBEDDING_MODEL,
        model_kwargs={"local_files_only": local_only},
        encode_kwargs={"normalize_embeddings": True},
    )


def load_label(path: Path) -> list[Document]:
    """의약품 허가정보 PDF 하나를 조항 단위 문서로 만든다.

    Args:
        path: "제품명(성분명)/drb_번호_코드.pdf" 경로.

    Returns:
        약 이름·성분·문서 종류·조항명·쪽이 메타데이터인 문서 목록.
    """
    folder = unicodedata.normalize("NFC", path.parent.name)  # Mac은 자모가 분리돼 있다
    drug, ingredient = re.match(r"(.+?)\((.+)\)$", folder).groups()
    pages = PyPDFLoader(str(path)).load()
    lines = [(p.metadata["page"], ln) for p in pages for ln in clean_lines(p.page_content)]
    base = {"drug": drug, "ingredient": ingredient,
            "doc_type": DOC_TYPES[path.stem.split("_")[-1]]}
    return [
        Document(page_content=c.text, metadata={**base, "section": c.section, "page": c.page})
        for c in split_articles(lines)
    ]


def load_guideline(path: Path) -> list[Document]:
    """진료지침 PDF에서 정해 둔 쪽만 문서로 만든다.

    Args:
        path: 파일 이름에 질환 낱말이 들어간 PDF 경로.

    Returns:
        주제·쪽이 메타데이터인 문서 목록.
    """
    name = unicodedata.normalize("NFC", path.name)
    source, ranges = next(v for key, v in GUIDELINE_PAGES.items() if key in name)
    pages = PyPDFLoader(str(path)).load()
    docs = []
    for start, end, topic in ranges:
        for page in pages[start - 1:end]:
            meta = {"drug": source, "ingredient": "", "doc_type": "",
                    "section": topic, "page": page.metadata["page"]}
            text = join_lines(clean_lines(page.page_content))
            docs.append(Document(page_content=text, metadata=meta))
    return docs


def load_documents() -> list[Document]:
    """인덱스에 넣을 문서를 모두 읽는다. IN_*.pdf(그림·중복)는 읽지 않는다.

    Returns:
        자르기 전 문서 목록.
    """
    labels = sorted(DOCS_DIR.glob("*/drb_*.pdf"))
    guidelines = sorted((DOCS_DIR / "질병 정보").glob("*.pdf"))
    if len(guidelines) < len(GUIDELINE_PAGES):
        print("주의: 진료지침 PDF가 모자랍니다. docs/SOURCES.md에서 받아 주세요.")
    docs = [d for path in labels for d in load_label(path)]
    return docs + [d for path in guidelines for d in load_guideline(path)]


def split_documents(docs: list[Document]) -> list[Document]:
    """긴 조각을 500/50으로 다시 자르고, 조각마다 출처 머리말을 붙인다.

    Args:
        docs: 조항 단위(지침은 쪽 단위) 문서.

    Returns:
        임베딩할 조각 목록.
    """
    splitter = RecursiveCharacterTextSplitter(chunk_size=MAX_CHARS, chunk_overlap=50)
    chunks = splitter.split_documents(docs)
    for chunk in chunks:
        # 본문은 "이 약"이라고만 써서, 약 이름을 붙여야 "리바록사반" 질문에 걸린다
        keys = ("drug", "ingredient", "doc_type", "section")
        header = " | ".join(chunk.metadata[k] for k in keys if chunk.metadata[k])
        chunk.page_content = f"[{header}]\n{chunk.page_content}"
    return chunks


def main() -> None:
    """문서를 읽어 인덱스를 만들고 rag/index/에 저장한다."""
    chunks = split_documents(load_documents())
    db = FAISS.from_documents(chunks, make_embeddings(), distance_strategy=DISTANCE)
    db.save_local(str(INDEX_DIR))
    labels = sum(1 for c in chunks if c.metadata["doc_type"])
    print(f"조각 {len(chunks)}개 저장 (허가정보 {labels}, 진료지침 {len(chunks) - labels})")


if __name__ == "__main__":
    main()
