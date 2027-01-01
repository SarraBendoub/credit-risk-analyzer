"""Tests of the OCR reading helpers (the OCR models are tested on real scans separately)."""

import pytest
from pydantic import ValidationError

from credit_risk.config import Settings
from credit_risk.pipeline.digital import consecutive_runs
from credit_risk.pipeline.scanned import OCR_OPTIONS


def test_consecutive_runs():
    assert consecutive_runs([]) == []
    assert consecutive_runs([5]) == [(5, 5)]
    assert consecutive_runs([8, 1, 2, 3, 7, 3]) == [(1, 3), (7, 8)]


def test_every_allowed_engine_has_options():
    allowed = Settings.model_fields["ocr_engine"].annotation.__args__
    assert set(allowed) == set(OCR_OPTIONS)


def test_unknown_engine_is_refused():
    with pytest.raises(ValidationError):
        Settings(_env_file=None, ocr_engine="unknown")
