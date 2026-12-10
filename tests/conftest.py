from pathlib import Path

import pytest

from openui_streamlit import lang


@pytest.fixture(scope="session")
def library():
    path = Path(__file__).parent / "fixtures" / "1.0" / "library.json"
    return lang.LibrarySpec.load(path)
