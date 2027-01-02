# Credit Risk Analyzer

[![CI](https://github.com/SarraBendoub/credit-risk-analyzer/actions/workflows/ci.yml/badge.svg)](https://github.com/SarraBendoub/credit-risk-analyzer/actions/workflows/ci.yml)

Credit analysts retype the figures of financial statements by hand, from PDFs that are often scans. This application reads the statements of Tunisian companies (in French, digital or scanned), lets the analyst compare every figure with the page it comes from, calculates the ratios, answers questions about the notes with their page, and writes the analysis report.

Everything runs on one machine, **with a local LLM: no document leaves the bank**.

![From the upload of a PDF to the report](docs/demo/demo.gif)

[Watch the demonstration](docs/demo/demo.mp4) (1 min 44, captions in English)

![The ratios of a company, each made of the lines cut out of the PDF](docs/images/ratios.png)

## How it works

```mermaid
flowchart LR
    PDF[PDF, digital or scanned] --> R[Read pages and tables<br/>Docling, RapidOCR]
    R --> M[Name each row<br/>dictionary, then local LLM]
    M --> C[Accounting checks]
    C --> A{{Analyst accepts<br/>or corrects}}
    A --> K[Ratios, calculated by code]
    K --> P[PDF report]
    R --> N[Notes, indexed] --> Q[Agent answers<br/>with its pages]
    K --> Q
```

A Streamlit screen calls a FastAPI service; a background worker reads the documents; PostgreSQL with pgvector holds the data, the search index and the job queue; Ollama runs the models; MLflow keeps the experiments and the traces of the LLM calls. Details in the [architecture](docs/architecture.md).

## Key decisions

| Decision | Why |
|---|---|
| [The LLM never gives a number](docs/decisions/003-llm-maps-labels-code-reads-numbers.md): it only says which field a row is, and code reads the amount | An invented figure is impossible by design |
| [The LLM proposes, an accounting check confirms](docs/decisions/004-llm-proposes-checks-confirm.md) | A wrong proposal is refused instead of stored |
| [The summary is written with placeholders](docs/decisions/006-summary-with-placeholders.md), and code puts the values in | The text can be edited; its numbers are the accepted ones |
| The report uses only the figures the analyst accepted, and never recommends granting or refusing a loan | The decision stays with the credit committee |
| [One database for data, vectors and jobs](docs/decisions/002-postgresql-with-pgvector.md), [no orchestrator](docs/decisions/005-no-orchestrator-monitoring-in-database.md) | Fewer services to run for a few documents a day |

## Results

Measured on public statements of Tunisian listed companies, on a laptop with a 6 GB GPU.

| What | Result | On |
|---|---|---|
| Main figures read on **documents never seen before** | **90% right**, 2% wrong, 8% missing | 10 documents, 380 figures read by eye first |
| Wrong figures flagged by a failed accounting check | 8 of 8 | the same documents |
| Agent, figures and ratios | 35 of 40 right | 10 test documents |
| Agent, questions on the notes | 14 of 20 right | 10 test documents |
| Agent, requests for a loan decision left to the analyst | 10 of 10 | 10 test documents |

The faults found on the ten new documents were then repaired (99% right on those same documents), which does not say what the next one will score. Methods, comparisons of models and limits are in the [evaluation](docs/evaluation.md).

**Limits**

- The target of 95% of the fields right on digital PDFs is not shown on new documents: the analyst must still compare each figure with its page, which is what the screen is made for.
- The notes are the weak point of the agent: it can cite the right page and misread it.
- Annual statements of single, non-financial companies only. Consolidated and interim ones are read, but get no report.
- No login: the application is for one machine.

**Version 2:** banks, insurers and funds (new statement types are configuration files), consolidated statements, comparison between companies. The full list is in the [scope](docs/scope.md).

![A statement next to its table: pointing at a row highlights its amounts on the page](docs/images/verify.png)

Project documents: [scope](docs/scope.md) · [architecture](docs/architecture.md) · [decisions](docs/decisions/) · [evaluation](docs/evaluation.md) · [data audit](docs/data-audit.md) · [lessons learned](docs/lessons-learned.md)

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

**Evaluation documents.** They are versioned with [DVC](https://dvc.org): the repository holds their fingerprint (`data.dvc`), and each evaluation run in MLflow is tagged with it, so that two scores are compared on the same documents. The files are kept in a store on the development machine, so `dvc pull` works only where this store is:

```powershell
python -m pip install dvc
dvc remote add --local -d store <folder of the store>
dvc pull                       # restores data/
dvc add data; dvc push         # after adding documents, then commit data.dvc
```

To run the evaluations elsewhere, download the public statements named in `evaluation/documents.yaml` into `data/`.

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
