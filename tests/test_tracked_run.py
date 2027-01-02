import sys
from pathlib import Path

EVALUATION = Path(__file__).parent.parent / "evaluation"


def test_an_evaluation_run_knows_the_version_of_its_documents(monkeypatch):
    monkeypatch.syspath_prepend(str(EVALUATION))
    sys.modules.pop("tracked_run", None)
    from tracked_run import data_version

    assert data_version().endswith(".dir")  # a whole folder, not one file
