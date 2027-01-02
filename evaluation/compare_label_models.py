"""Compare the LLMs measured by evaluate_llm_labels.py, row by row, with a statistical test.

For each model: precision (fields given that are right) and recall (fields to find that are
found), with a 95 % Wilson interval. For each pair of models: an exact McNemar test on the
rows where one model is right and the other wrong. The models answered the same rows, so
the test compares them on paired answers, not on two separate scores.

The results go to MLflow, where the models are compared: the intervals are added to each
model's run of the "label-mapping" experiment, and a "model comparison" run holds the paired
tests and the table. With --choose MODEL, that model's run is tagged as the chosen one.

    python evaluation/compare_label_models.py development qwen3:4b qwen2.5:7b gemma3:4b qwen3:8b
    python evaluation/compare_label_models.py development ... --choose qwen3:4b "reason"
"""

import json
import math
import sys
from itertools import combinations

import mlflow
from evaluate_llm_labels import ANSWERS
from tracked_run import start_run

from credit_risk.tracing import start_tracing

EXPERIMENT = "label-mapping"


def wilson(successes: int, total: int, z: float = 1.96) -> tuple[float, float]:
    """95 % confidence interval of a proportion; better than ±1.96·σ on small counts."""
    if total == 0:
        return 0.0, 0.0
    p = successes / total
    centre = (p + z * z / (2 * total)) / (1 + z * z / total)
    half = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / (1 + z * z / total)
    return centre - half, centre + half


def mcnemar(only_first: int, only_second: int) -> float:
    """Exact two-sided McNemar p-value: is one model right more often on the rows they split?"""
    n = only_first + only_second
    if n == 0:
        return 1.0
    tail = sum(math.comb(n, k) for k in range(min(only_first, only_second) + 1)) / 2**n
    return min(1.0, 2 * tail)


def load(split: str, model: str) -> list[dict]:
    path = ANSWERS / f"{split}_{model.replace(':', '_')}.json"
    return json.loads(path.read_text("utf-8"))


def model_run(model: str, split: str) -> str | None:
    """The id of the latest MLflow run of evaluate_llm_labels.py for this model and split."""
    runs = mlflow.search_runs(
        experiment_names=[EXPERIMENT],
        filter_string=f"attributes.run_name = '{model} labels {split}'",
        order_by=["attributes.start_time DESC"],
        max_results=1,
        output_format="list",
    )
    return runs[0].info.run_id if runs else None


def main(split: str, models: list[str], chosen: str | None, reason: str) -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    tracking = start_tracing(EXPERIMENT)
    client = mlflow.MlflowClient() if tracking else None
    lines = []  # the table, also saved in MLflow
    answers = {model: load(split, model) for model in models}
    right = {m: [a["answer"] == a["field"] for a in rows] for m, rows in answers.items()}

    header = f"  {'model':12} {'precision':>22} {'recall':>20} {'wrong fields':>13}"
    print(f"== {split}: {len(next(iter(answers.values())))} rows")
    print(header)
    lines.append(header)
    for model, rows in answers.items():
        given = [a for a in rows if a["answer"] != "none"]
        to_find = [a for a in rows if a["field"] != "none"]
        good = sum(a["answer"] == a["field"] for a in given)
        found = sum(a["answer"] == a["field"] for a in to_find)
        low, high = wilson(good, len(given))
        r_low, r_high = wilson(found, len(to_find))
        line = (
            f"  {model:12} {good / len(given):6.0%} [{low:.0%}-{high:.0%}] ({good}/{len(given)})"
            f" {found / len(to_find):5.0%} [{r_low:.0%}-{r_high:.0%}] {len(given) - good:>8}"
        )
        print(line)
        lines.append(line)
        run_id = model_run(model, split) if client else None
        if run_id:
            for name, number in {
                "precision_low": low,
                "precision_high": high,
                "recall_low": r_low,
                "recall_high": r_high,
            }.items():
                client.log_metric(run_id, name, number)
            if model == chosen:
                client.set_tag(run_id, "chosen", "true")
                client.set_tag(run_id, "chosen_reason", reason)

    print("\n  Paired test on rows right (McNemar, exact):")
    lines.append("\nPaired test on rows right (McNemar, exact):")
    p_values = {}
    for first, second in combinations(models, 2):
        pairs = list(zip(right[first], right[second], strict=True))
        only_first = sum(a and not b for a, b in pairs)
        only_second = sum(b and not a for a, b in pairs)
        p = mcnemar(only_first, only_second)
        verdict = "different" if p < 0.05 else "no clear difference"
        line = (
            f"  {first:12} vs {second:12} right only for the first {only_first:3}, "
            f"only for the second {only_second:3}: p = {p:.3g} ({verdict})"
        )
        print(line)
        lines.append(line)
        p_values[f"p_{first}_vs_{second}".replace(":", "_").replace(".", "_")] = p

    if tracking:
        with start_run(run_name=f"model comparison {split}"):
            mlflow.log_params({"split": split, "models": ", ".join(models), "chosen": chosen})
            mlflow.log_metrics(p_values)
            mlflow.log_text("\n".join(lines), "comparison.txt")
            if chosen:
                mlflow.set_tag("chosen_reason", reason)


if __name__ == "__main__":
    arguments = sys.argv[1:]
    chosen, reason = None, ""
    if "--choose" in arguments:
        at = arguments.index("--choose")
        chosen, reason = arguments[at + 1], arguments[at + 2]
        del arguments[at : at + 3]
    main(arguments[0], arguments[1:], chosen, reason)
