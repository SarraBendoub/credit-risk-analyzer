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
pytest          # run the tests
ruff check .    # check code style
```