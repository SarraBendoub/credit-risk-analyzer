"""An MLflow run that says which version of the evaluation documents it used.

The documents are versioned with DVC: data.dvc holds the fingerprint of the whole folder,
so two scores can be compared only when their runs carry the same data version.
"""

from pathlib import Path

import mlflow
import yaml

DATA_VERSION = Path(__file__).parent.parent / "data.dvc"


def data_version(path: Path = DATA_VERSION) -> str:
    return yaml.safe_load(path.read_text(encoding="utf-8"))["outs"][0]["md5"]


def start_run(run_name: str) -> mlflow.ActiveRun:
    return mlflow.start_run(run_name=run_name, tags={"data_version": data_version()})
