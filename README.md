# Credit Risk Analyzer

[![CI](https://github.com/SarraBendoub/credit-risk-analyzer/actions/workflows/ci.yml/badge.svg)](https://github.com/SarraBendoub/credit-risk-analyzer/actions/workflows/ci.yml)

Extracts, checks and analyzes Tunisian company financial statements for credit risk analysts, using an LLM that runs locally.

Project documents: [scope](docs/scope.md) · [architecture](docs/architecture.md) · [decisions](docs/decisions/) · [data audit](docs/data-audit.md)

## Start the application

Requires [Docker](https://www.docker.com/products/docker-desktop/) and [Ollama](https://ollama.com). Get the local models once:

```powershell
ollama pull qwen3:4b                          # maps unknown labels, writes the report summary
ollama pull qwen3:4b-instruct-2507-q4_K_M     # answers the analyst's questions
ollama pull bge-m3                            # embeds the notes for search
```

Then start everything:

```powershell
docker compose up
```

Open the review screen at http://localhost:8501 and upload a PDF. The first start builds the images and downloads several gigabytes; the next ones do not. Stop with Ctrl+C; the documents and the figures are kept.

| Service | Role | Address |
|---|---|---|
| `ui` | Review screen | http://localhost:8501 |
| `api` | Receives the requests of the screen | http://localhost:8000/docs |
| `worker` | Reads the uploaded documents | |
| `migrate` | Creates or updates the tables, then stops | |
| `db` | PostgreSQL with pgvector | `localhost:5433` (user, password and database: `credit_risk`) |
| `mlflow` | Experiments and traces of the LLM calls | http://localhost:5000 |

Every address is open to this machine only, because the application has no login.

**NVIDIA GPU:** the worker reads the PDFs on the processor by default, so that it starts on any machine. With a GPU, it is much faster:

```powershell
docker compose -f docker-compose.yml -f docker-compose.gpu.yml up
```

**Without building:** the images of every version merged into `main` are published to GitHub Container Registry.

```powershell
docker compose -f docker-compose.yml -f docker-compose.published.yml up
```

Set `VERSION` to a commit to run the version built from it instead of the latest.

**After changing the code or getting a new version:** `docker compose up --build`.

**On Linux**, Ollama only listens to the machine itself by default, and the containers cannot reach it: start it with `OLLAMA_HOST=0.0.0.0`, behind a firewall.

## Development setup

Requires Python 3.12 or newer.

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
```

On Linux or macOS, activate with `source .venv/bin/activate`.

**NVIDIA GPU (recommended).** pip installs the CPU-only build of PyTorch, and Docling then reads the pages on the processor, about 13 times slower (Office Plast, 29 pages: 259 s instead of 19.5 s). Replace it with the CUDA build, choosing the CUDA version your driver supports (`nvidia-smi`):

```powershell
python -m pip install --force-reinstall --no-deps "torch==2.15.0+cu132" "torchvision==0.29.2+cu132" --index-url https://download.pytorch.org/whl/cu132
python -c "import torch; print(torch.cuda.is_available())"   # True
```

The local models run in [Ollama](https://ollama.com): `qwen3:4b` maps unknown labels and writes the report summary, `bge-m3` embeds the notes for search.

```powershell
ollama pull qwen3:4b
ollama pull bge-m3
```

Ollama uses the GPU on its own. If `ollama ps` shows `100% CPU` with a free GPU, its GPU check failed at start-up (the server log says "GPU discovery watchdog timed out"): quit Ollama and start it again.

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

To work on the code, run only PostgreSQL (with pgvector) and MLflow in Docker:

```powershell
docker compose up -d db mlflow   # start them
docker compose ps                # check they are running
docker compose stop              # stop everything
```

## Running the application without Docker

With these two services running, and the `api`, `worker` and `ui` containers stopped, start each part in its own terminal (virtual environment activated):

```powershell
alembic upgrade head                        # creates or updates the tables
uvicorn credit_risk.api.main:app --reload --reload-dir src   # the API; try it at http://localhost:8000/docs
python -m credit_risk.worker                # processes the uploaded documents
python -m credit_risk.watch                 # shows the jobs in progress, refreshed every 2 seconds
streamlit run src/credit_risk/ui/app.py     # the review screen, at http://localhost:8501
```

Restart the worker after changing the code: it keeps the code it started with.
