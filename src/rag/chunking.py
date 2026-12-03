"""허가정보 글을 조항 단위로 자른다. 파일·모델을 쓰지 않는 순수 함수만 둔다."""

import re
from dataclasses import dataclass

MAX_CHARS = 500  # 이보다 짧은 조항은 항목까지 한 조각으로 둔다
WRAP_LENGTH = 40  # 이보다 긴 줄은 PDF에서 줄바꿈된 것으로 보고 이어 붙인다

# "6. 상호작용" 같은 조항과 "17) 자몽주스" 같은 항목. "5.00" 같은 숫자는 걸러진다
TOP_HEADING = re.compile(r"^\d{1,2}\.\s*(?=[가-힣A-Z‘'「(])")
ITEM_HEADING = re.compile(r"^\d{1,2}\)\s*(?=\S)")


@dataclass
class Chunk:
    """조항 하나(또는 항목 하나)의 조각.

    Attributes:
        section: 조항명 (예: "6. 상호작용 > 17) 자몽주스").
        page: 조각이 시작하는 쪽 (0부터).
        text: 본문.
    """

    section: str
    page: int
    text: str


def clean_lines(raw: str) -> list[str]:
    """PDF에서 뽑은 글을 줄 목록으로 정리한다.

    Args:
        raw: PyPDFLoader가 뽑은 한 쪽의 글.

    Returns:
        빈 줄과 연속 중복 줄을 뺀 줄 목록. 줄 끝 공백은 이어 붙일 때 쓰려고 남긴다.
    """
    lines: list[str] = []
    # 우리 허가정보 PDF는 띄어쓰기가 널 문자(\x00)로 나온다
    for line in raw.replace("\x00", " ").split("\n"):
        line = line.lstrip()
        if not line or (lines and lines[-1].strip() == line.strip()):
            continue
        lines.append(line)
    return lines


def join_lines(lines: list[str]) -> str:
    """줄바꿈으로 끊긴 낱말이 다시 붙도록 줄을 합친다.

    Args:
        lines: 정리된 줄 목록.

    Returns:
        합친 본문.
    """
    parts = [ln if len(ln) >= WRAP_LENGTH else ln.rstrip() + "\n" for ln in lines]
    return "".join(parts).strip()


def _title(line: str) -> str:
    """제목 줄에서 조항명만 뽑는다.

    Args:
        line: 번호로 시작하는 줄.

    Returns:
        ":" 앞부분. 최대 40자.
    """
    return line.split(" : ")[0].strip()[:40].strip()


def drop_repeats(lines: list[tuple[int, str]]) -> list[tuple[int, str]]:
    """쪽이 바뀌며 한 번 더 나오는 줄을 뺀다.

    Args:
        lines: (쪽, 줄) 목록.

    Returns:
        바로 앞 줄과 같은 줄을 뺀 목록.
    """
    kept: list[tuple[int, str]] = []
    for page, line in lines:
        if not kept or kept[-1][1].strip() != line.strip():
            kept.append((page, line))
    return kept


def _group_articles(lines: list[tuple[int, str]]) -> list[list[Chunk]]:
    """줄을 조항(N.) 묶음으로 나누고, 묶음 안은 항목(N))으로 나눈다.

    Args:
        lines: (쪽, 줄) 목록.

    Returns:
        조항별 항목 목록. 각 묶음의 첫 칸은 조항 머리 부분이다.
    """
    groups: list[list[tuple[str, int, list[str]]]] = [[("", 0, [])]]
    for page, line in lines:
        if TOP_HEADING.match(line):
            groups.append([(_title(line), page, [line])])
        elif ITEM_HEADING.match(line):
            groups[-1].append((_title(line), page, [line]))
        else:
            groups[-1][-1][2].append(line)
    return [
        [Chunk(title, page, join_lines(body)) for title, page, body in group if body]
        for group in groups
    ]


def split_articles(lines: list[tuple[int, str]]) -> list[Chunk]:
    """조항 단위로 자른다. 긴 조항만 항목 단위로 더 나눈다.

    Args:
        lines: (쪽, 줄) 목록. 여러 쪽에 걸친 조항이 이어지도록 문서 전체를 넣는다.

    Returns:
        조각 목록. 500자를 넘는 조각은 호출한 쪽에서 다시 자른다.
    """
    chunks: list[Chunk] = []
    for group in _group_articles(drop_repeats(lines)):
        if not group:
            continue
        top = group[0].section
        whole = "\n".join(item.text for item in group)
        if len(whole) <= MAX_CHARS:
            chunks.append(Chunk(top, group[0].page, whole))
            continue
        for item in group:
            section = " > ".join(dict.fromkeys(s for s in (top, item.section) if s))
            chunks.append(Chunk(section, item.page, item.text))
    # 문서 제목이나 "6. 상호작용"처럼 제목만 있는 조각은 근거가 안 되므로 뺀다
    return [c for c in chunks if len(c.text) >= 20]
