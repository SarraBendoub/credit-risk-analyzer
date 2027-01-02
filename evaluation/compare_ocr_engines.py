"""Compare the engines that read scanned pages, and log each one as an MLflow run.

The pages are the statements of SFBT and Telnet (pages 2-5) in three versions: the real
scan, and the simulated "medium" and "poor" scans of the digital PDF. The right answers are
the amount cells of the digital tables, as in check_simulated_scans.py. An engine scores
the share of those amounts it reads in its table cells, with its seconds per page.

Two kinds of engines:
- OCR engines run inside Docling, which then finds the tables (rapidocr, easyocr, ...).
- Vision models served by Ollama read the page image and write the tables themselves,
  as Markdown or HTML (deepseek-ocr, qwen2.5vl:3b, glm-ocr).

What each engine read is saved in data/test/ocr_engines/, so a run can be measured again
without reading the pages again. EasyOCR is not a project dependency: install it first.

    python evaluation/compare_ocr_engines.py rapidocr easyocr deepseek-ocr
    python evaluation/compare_ocr_engines.py rapidocr easyocr --choose rapidocr "reason"
"""

import argparse
import json
import re
import sys
import tempfile
import time
from io import BytesIO
from itertools import combinations
from pathlib import Path

import mlflow
import ollama
import pypdfium2
from check_simulated_scans import DOCUMENTS, amounts, digital_amounts, real_scan
from compare_label_models import mcnemar, wilson
from lxml import html
from simulate_scans import DATA, simulate, simulated_path
from tracked_run import start_run

from credit_risk.config import settings
from credit_risk.pipeline.scanned import OCR_OPTIONS, read_scanned_pages
from credit_risk.tracing import start_tracing

EXPERIMENT = "ocr-engines"
READ = DATA / "test" / "ocr_engines"  # git-ignored, like the rest of data/
VERSIONS = ["real scan", "simulated medium", "simulated poor"]

# Each vision model is asked with the prompt it was trained on.
VISION_PROMPTS = {
    "deepseek-ocr": "<|grounding|>Convert the document to markdown.",
    "glm-ocr": "Table Recognition:",
}
VISION_PROMPT = "Convert this page to markdown. Write every table as a markdown table."
VISION_DPI = 200


def page_images(path: Path, pages: list[int]) -> dict[int, bytes]:
    """The pages of a PDF as PNG images, keyed by page number from 1."""
    pdf = pypdfium2.PdfDocument(str(path))
    images = {}
    for n in pages:
        buffer = BytesIO()
        pdf[n - 1].render(scale=VISION_DPI / 72).to_pil().save(buffer, format="PNG")
        images[n] = buffer.getvalue()
    pdf.close()
    return images


def table_cells(text: str) -> list[str]:
    """The cells of the HTML and Markdown tables a vision model wrote."""
    cells = []
    for fragment in re.findall(r"<table.*?(?:</table>|$)", text, flags=re.S):
        tree = html.fromstring(fragment)
        cells += [cell.text_content().strip() for cell in tree.iter("td", "th")]
    for line in text.splitlines():
        if line.strip().startswith("|"):
            cells += [cell.strip() for cell in line.strip().strip("|").split("|")]
    return [cell for cell in cells if cell]


def read_with_vision_model(model: str, path: Path, pages: list[int]) -> dict[int, dict]:
    client = ollama.Client(settings.ollama_url)
    prompt = VISION_PROMPTS.get(model, VISION_PROMPT)
    read = {}
    for n, image in page_images(path, pages).items():
        start = time.perf_counter()
        try:
            answer = client.chat(
                model=model,
                messages=[{"role": "user", "content": prompt, "images": [image]}],
                options={"temperature": 0, "num_predict": 8000},
            )
            page = {"cells": table_cells(answer.message.content), "error": None}
        except (ollama.ResponseError, ConnectionError) as error:
            page = {"cells": [], "error": str(error)}
        read[n] = page | {"seconds": time.perf_counter() - start}
    return read


def read_with_docling(engine: str, path: Path, pages: list[int]) -> dict[int, dict]:
    read_scanned_pages(str(path), pages[:1], engine)  # load the models before timing
    start = time.perf_counter()
    contents = read_scanned_pages(str(path), pages, engine)
    seconds = (time.perf_counter() - start) / len(pages)
    return {
        n: {
            "cells": [cell["text"] for table in contents[n].tables for cell in table["cells"]],
            "error": None,
            "seconds": seconds,
        }
        for n in pages
    }


def simulated(file: str, level: str) -> Path:
    """The simulated scan, made only if it does not exist yet."""
    path = simulated_path(file, level)
    return path if path.exists() else simulate(file, level)


def version_pdf(version: str, file: str, pages: list[int], folder: Path) -> Path:
    if version == "real scan":
        return real_scan(file, pages, folder)
    return simulated(file, version.removeprefix("simulated "))


def saved_path(engine: str) -> Path:
    return READ / f"{engine.replace(':', '_')}.json"


def read_pages(engine: str) -> dict:
    """What the engine read: {version: {file: {page: {cells, error, seconds}}}}."""
    path = saved_path(engine)
    saved = json.loads(path.read_text("utf-8")) if path.exists() else {}
    reader = read_with_docling if engine in OCR_OPTIONS else read_with_vision_model
    with tempfile.TemporaryDirectory() as folder:
        for file, pages in DOCUMENTS.items():
            for version in VERSIONS:
                if file in saved.get(version, {}):
                    continue
                print(f"  {engine}: {version}, {Path(file).stem}", flush=True)
                read = reader(engine, version_pdf(version, file, pages, Path(folder)), pages)
                saved.setdefault(version, {})[file] = {str(n): page for n, page in read.items()}
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps(saved, ensure_ascii=False, indent=1), "utf-8")
    return saved


def outcomes(saved: dict) -> dict[tuple, bool]:
    """For every expected amount, whether the engine read it."""
    result = {}
    for version in VERSIONS:
        for file, pages in DOCUMENTS.items():
            expected = digital_amounts(file, pages)
            for n in pages:
                page = saved[version][file][str(n)]
                got = amounts([{"cells": [{"text": cell} for cell in page["cells"]]}])
                for value, count in expected[n].items():
                    for k in range(count):
                        result[version, file, n, str(value), k] = k < got[value]
    return result


def scores(saved: dict, read: dict[tuple, bool]) -> dict[str, float]:
    pages = [
        page for version in VERSIONS for doc in saved[version].values() for page in doc.values()
    ]
    found = sum(read.values())
    low, high = wilson(found, len(read))
    metrics = {
        "found_share": found / len(read),
        "found_low": low,
        "found_high": high,
        "seconds_per_page": sum(page["seconds"] for page in pages) / len(pages),
        "pages_failed": sum(page["error"] is not None for page in pages),
    }
    for version in VERSIONS:
        mine = [ok for key, ok in read.items() if key[0] == version]
        metrics[f"found_share_{version.replace(' ', '_')}"] = sum(mine) / len(mine)
    return metrics


def engine_run(engine: str) -> str | None:
    runs = mlflow.search_runs(
        experiment_names=[EXPERIMENT],
        filter_string=f"tags.mlflow.runName = '{engine} ocr'",
        order_by=["start_time DESC"],
        max_results=1,
        output_format="list",
    )
    return runs[0].info.run_id if runs else None


def main(engines: list[str], chosen: str | None, reason: str) -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    tracking = start_tracing(EXPERIMENT)
    results = {}
    for engine in engines:
        saved = read_pages(engine)
        results[engine] = outcomes(saved)
        metrics = scores(saved, results[engine])
        line = " | ".join(
            f"{version} {metrics['found_share_' + version.replace(' ', '_')]:.0%}"
            for version in VERSIONS
        )
        print(
            f"{engine:14} found {metrics['found_share']:.0%} "
            f"[{metrics['found_low']:.0%}-{metrics['found_high']:.0%}] ({line}) "
            f"{metrics['seconds_per_page']:.1f} s/page, {metrics['pages_failed']} pages failed"
        )
        if tracking:
            with start_run(run_name=f"{engine} ocr"):
                mlflow.log_params(
                    {"engine": engine, "kind": "docling" if engine in OCR_OPTIONS else "vision"}
                )
                mlflow.log_metrics(metrics)
                mlflow.log_artifact(str(saved_path(engine)))

    lines = []
    for first, second in combinations(engines, 2):
        only_first = sum(results[first][k] and not results[second][k] for k in results[first])
        only_second = sum(results[second][k] and not results[first][k] for k in results[first])
        p_value = mcnemar(only_first, only_second)
        lines.append(
            f"{first} vs {second}: {only_first} vs {only_second} amounts, p = {p_value:.2g}"
        )
    print("\n".join(lines))
    if not tracking:
        return
    with start_run(run_name="ocr engine comparison"):
        mlflow.log_param("engines", ", ".join(engines))
        mlflow.log_text("\n".join(lines), "comparison.txt")
        if chosen:
            mlflow.log_param("chosen_engine", chosen)
    if chosen and (run_id := engine_run(chosen)):
        mlflow.MlflowClient().set_tag(run_id, "chosen", "true")
        mlflow.MlflowClient().set_tag(run_id, "reason", reason)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("engines", nargs="+")
    parser.add_argument("--choose", nargs=2, metavar=("ENGINE", "REASON"))
    arguments = parser.parse_args()
    chosen, reason = arguments.choose or (None, "")
    main(arguments.engines, chosen, reason)
