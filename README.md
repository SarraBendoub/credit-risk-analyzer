# Credit Risk Analyzer

[![CI](https://github.com/SarraBendoub/credit-risk-analyzer/actions/workflows/ci.yml/badge.svg)](https://github.com/SarraBendoub/credit-risk-analyzer/actions/workflows/ci.yml)

Extracts, checks and analyzes Tunisian company financial statements for credit risk analysts, using an LLM that runs locally.

Project documents: [scope](docs/scope.md) · [architecture](docs/architecture.md) · [decisions](docs/decisions/) · [data audit](docs/data-audit.md)

## Development setup

Requires Python 3.12 or newer.

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
```

On Linux or macOS, activate with `source .venv/bin/activate`.

## Checks

```powershell
python -m pytest   # run the tests
ruff check .       # check code style
```

The database tests need the services running (see below). On Windows, use `python -m pytest` rather than the `pytest` command: the `pytest.exe` launcher can make each test that uses a temporary folder about 30 seconds slower.

The default run uses small documents built by the tests, so it is fast and needs no private data. Tests on the original sample PDFs run the real reading models and take about a minute; they need the sample documents in `data/pdf/`, which are not in the repository, and are skipped when the folder is missing:

```bash
python -m pytest -m real_pdfs
```

Run them before changing how documents are read.

## Configuration

Settings are read from environment variables starting with `CREDIT_RISK_`, or from a `.env` file. Copy `.env.example` to `.env` and change what you need. The defaults work for local development.


## Services

PostgreSQL (with pgvector) and MLflow run in Docker. Start Docker Desktop, then:

```powershell
docker compose up -d     # start the services
docker compose ps        # check they are running
docker compose stop      # stop them
```

| Service | Address |
|---|---|
| PostgreSQL | `localhost:5433` (user, password and database: `credit_risk`) |
| MLflow | http://localhost:5000 |
## Running the application

With the services running, start each part in its own terminal (virtual environment activated):

```powershell
uvicorn credit_risk.api.main:app --reload   # the API; try it at http://localhost:8000/docs
python -m credit_risk.worker                # processes the uploaded documents
python -m credit_risk.watch                 # shows the jobs in progress, refreshed every 2 seconds
streamlit run src/credit_risk/ui/app.py     # the review screen, at http://localhost:8501
```

Restart the worker after changing the code: it keeps the code it started with.
