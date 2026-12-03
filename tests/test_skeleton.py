"""공통 뼈대 확인 테스트."""

import importlib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("name", ["db", "rules", "rag", "graph", "sim"])
def test_담당_패키지를_import할_수_있다(name: str) -> None:
    """src/ 아래의 담당 패키지가 import된다.

    Args:
        name: 확인할 패키지 이름.
    """
    module = importlib.import_module(name)

    # 같은 이름의 설치 라이브러리가 아니라 우리 폴더여야 한다.
    # Path로 비교해야 Windows(현진)에서도 통과한다
    assert module.__file__ is not None
    assert Path(module.__file__).resolve().parent == ROOT / "src" / name
