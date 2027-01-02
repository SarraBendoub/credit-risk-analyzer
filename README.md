# Credit Risk Analyzer

[![CI](https://github.com/SarraBendoub/credit-risk-analyzer/actions/workflows/ci.yml/badge.svg)](https://github.com/SarraBendoub/credit-risk-analyzer/actions/workflows/ci.yml)

An application that reads the financial statements of a company from a PDF, calculates its ratios and writes an analysis report. It works on French documents, digital or scanned, and the AI runs on the computer itself.

![From the upload of a PDF to the report](docs/demo/demo.gif)

[Watch the demo](docs/demo/demo.mp4) (1 min 44)

## Why this project

To study a loan request, a credit analyst opens the PDF of the company's financial statements and copies the figures by hand, one by one. It takes hours, and one wrong line changes a ratio.

I discovered this problem during my final-year internship. This project is a new version, built from zero, with two rules:

- **The documents stay private.** Nothing is sent to an online AI service.
- **The analyst decides.** The application prepares the work. It never says whether to accept or refuse a loan.

## What it does

1. Reads the PDF and finds the balance sheet, the income statement and the cash flow statement.
2. Shows each figure next to the page it comes from. The analyst accepts it or corrects it.
3. Calculates 13 ratios (liquidity, debt, profitability).
4. Answers questions about the document and gives the page of the answer.
5. Creates a PDF report with the accepted figures only.

![A table next to its PDF page](docs/images/verify.png)

## How it works

```mermaid
flowchart LR
    A[PDF] --> B[Read the tables]
    B --> C[Name each row]
    C --> D[Check the totals]
    D --> E[Analyst accepts]
    E --> F[Ratios and report]
    B --> G[Questions and answers]
```

The most important choice is that **the AI never gives the figures of the tables**. It only says what a row means, for example "this row is the revenue". Normal code then reads the amount in the table. So the AI cannot invent a figure.

After that, 17 accounting rules check the result. For example, total assets must be equal to equity plus liabilities. The number of failed rules for each document is on the monitoring page. The review screen does not show yet which figure is concerned.

## Results

The real test is a document the application has never seen. I used 10 new ones, with 380 figures to find:

| Right | Missing | Wrong |
|---|---|---|
| **90%** | 8% | 2% |

Every wrong figure made an accounting rule fail. My target was 95%, so it is not reached yet, and the analyst still has to check each page.

For the questions, on 10 test documents:

| Questions about | Right answers |
|---|---|
| Figures and ratios | 35 of 40 |
| Notes (the text after the tables) | 14 of 20 |

The notes are the weak point: a small AI model sometimes finds the right page and misunderstands it. All the tests are explained in the [evaluation](docs/evaluation.md).

## What was difficult

**Scanned pages.** When a page leans a little, the amounts move one line and end up next to the wrong name. The page is now straightened before it is read.

**Choosing the tools.** I compared several tools on the same scanned pages. A classic OCR tool (RapidOCR) found 72% of the amounts and the best vision model 41%.

**Answers that deny something.** The assistant once said a company had given no guarantee, while the document listed them. Invented numbers were blocked, but not this. Now, when it says "none", the document must say it too.

More in [lessons learned](docs/lessons-learned.md).

## Tools

| Part | Tools |
|---|---|
| Reading PDFs | Docling, RapidOCR |
| Local AI | Ollama with Qwen3 4B, LangGraph for the assistant |
| Application | FastAPI, Streamlit |
| Data | PostgreSQL with pgvector |
| Quality and delivery | MLflow, pytest, DVC, Docker, GitHub Actions |

Everything runs on a laptop with a 6 GB graphics card.

## Try it

You need [Docker](https://www.docker.com/products/docker-desktop/) and [Ollama](https://ollama.com).

```powershell
ollama pull qwen3:4b
ollama pull qwen3:4b-instruct-2507-q4_K_M
ollama pull bge-m3
docker compose up
```

Then open http://localhost:8501 and upload a PDF. The first start is long, because it downloads several gigabytes.

To use a graphics card, change the code or run the tests, see the [development guide](docs/development.md).

## Folders

```text
src/credit_risk/
  pipeline/    reads the PDF, finds the figures, checks them
  agent/       answers the questions
  report/      writes the PDF report
  api/         FastAPI service
  ui/          Streamlit screens
evaluation/    scripts and answers used to measure the results
tests/         automatic tests
docs/          architecture, decisions, evaluation
```

To understand the choices: [scope](docs/scope.md), [architecture](docs/architecture.md), [decisions](docs/decisions/).

## Next steps

- Reach 95% on new documents.
- Improve the answers about the notes.
- Add banks, insurance companies and groups. Today, the report is only for single, non-financial companies.

## Author

**Sarra Bendoub** · [GitHub](https://github.com/SarraBendoub)
