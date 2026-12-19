"""Traces of the LLM calls in MLflow: the question, the answer, the model and the time.

Tracing is off until start_tracing() is called (by the worker and the evaluation scripts),
and stays off when the MLflow server cannot be reached: the pipeline never waits for it.
The server runs on the same machine, so no document text leaves it.
"""

import logging
import urllib.request
from collections.abc import Iterator
from contextlib import contextmanager

import mlflow
from mlflow.entities import SpanType

from credit_risk.config import settings

log = logging.getLogger(__name__)
EXPERIMENT = "llm-calls"
enabled = False


def start_tracing(experiment: str = EXPERIMENT) -> bool:
    """Send the traces to the MLflow server of the settings; False when it is not running."""
    global enabled
    try:
        with urllib.request.urlopen(f"{settings.mlflow_tracking_uri}/health", timeout=2):
            pass
        mlflow.set_tracking_uri(settings.mlflow_tracking_uri)
        mlflow.set_experiment(experiment)
        enabled = True
    except OSError as error:
        log.warning("MLflow is not reachable, LLM calls are not traced: %s", error)
        enabled = False
    return enabled


@contextmanager
def llm_span(name: str, inputs: dict) -> Iterator:
    """A span for one LLM call, or None when tracing is off."""
    if not enabled:
        yield None
        return
    with mlflow.start_span(name=name, span_type=SpanType.LLM) as span:
        span.set_inputs(inputs)
        yield span
