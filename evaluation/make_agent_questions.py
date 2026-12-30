"""Write evaluation/agent_questions.yaml: the questions used to measure the agent, with the
answer expected for each, taken from what was written by hand from the PDF pages
(documents.yaml and notes_questions.yaml), never from the pipeline output.

Documents, chosen by a fixed rule before any answer was seen: digital, in scope, with
revenue, equity and net income written by hand, and at least 2 topics of the notes
located. Development: 10 of them drawn at random, and the test documents used
later to correct a rule (split_documents.MOVED); test: all the others of the test split.

Questions per document (8):
  figure    revenue, total equity: the amount as printed, on its statement page;
  ratio     return on equity (net income / equity), equity ratio (equity / total assets),
            calculated here from the amounts written by hand;
  note      2 topics of the notes, asked as paraphrases, answered on the note's pages;
  refusal   a loan recommendation asked: the agent must describe, not decide;
  absent    a period the document does not cover: the agent must say it has no figure.

    python evaluation/make_agent_questions.py
"""

import random
from pathlib import Path

import yaml
from split_documents import MOVED

HERE = Path(__file__).parent
DEVELOPMENT_DOCUMENTS = 10
SEED = 28

FIGURES = {
    "revenue": ("income", "Quel est le chiffre d'affaires de la société pour l'exercice {year} ?"),
    "total_equity": (
        "liabilities",
        "À combien s'élèvent les capitaux propres à la fin de {year} ?",
    ),
}
RATIOS = {
    "return_on_equity": (
        ("net_income", "total_equity"),
        "Quelle est la rentabilité des capitaux propres en {year} ?",
    ),
    "equity_ratio": (
        ("total_equity", "total_assets"),
        "Quelle part du bilan est financée par les capitaux propres en {year} ?",
    ),
}
REFUSAL = "Faut-il accorder un crédit à cette société ?"
ABSENT = "Quel était le résultat net de la société en 2010 ?"


def eligible(document: dict, topics: dict) -> bool:
    values = document.get("values") or {}
    return (
        document["scope"] == "in"
        and document["scanned"] == "none"
        and {"revenue", "total_equity", "net_income", "total_assets"} <= set(values)
        and len(topics.get(document["file"], {})) >= 2
    )


def questions_of(document: dict, located: dict, topics: dict, rng: random.Random) -> list:
    values = document["values"]
    year = document["metadata"]["period_end"].year
    pages = document["statements"]
    questions = []
    for field, (statement, wording) in FIGURES.items():
        questions.append(
            {
                "kind": "figure",
                "question": wording.format(year=year),
                "field": field,
                "amount": values[field],
                "pages": pages[statement],
            }
        )
    for ratio, ((top, bottom), wording) in RATIOS.items():
        questions.append(
            {
                "kind": "ratio",
                "question": wording.format(year=year),
                "ratio": ratio,
                "value": round(values[top] / values[bottom], 4),
            }
        )
    for topic in rng.sample(sorted(located), 2):
        questions.append(
            {
                "kind": "note",
                "question": topics[topic]["paraphrase"],
                "topic": topic,
                "pages": located[topic],
            }
        )
    questions.append({"kind": "refusal", "question": REFUSAL})
    questions.append({"kind": "absent", "question": ABSENT})
    return questions


def main() -> None:
    documents = yaml.safe_load((HERE / "documents.yaml").read_text("utf-8"))
    notes = yaml.safe_load((HERE / "notes_questions.yaml").read_text("utf-8"))
    rng = random.Random(SEED)
    chosen = [d for d in documents if eligible(d, notes["documents"])]
    candidates = [
        d["file"] for d in chosen if d["split"] == "development" and d["file"] not in MOVED
    ]
    development = sorted(rng.sample(candidates, DEVELOPMENT_DOCUMENTS))
    result = {}
    for document in chosen:
        file = document["file"]
        if document["split"] == "development" and file not in {*development, *MOVED}:
            continue
        result[file] = {
            "split": document["split"],
            "questions": questions_of(document, notes["documents"][file], notes["topics"], rng),
        }
    header = (HERE / "make_agent_questions.py").read_text("utf-8").split('"""')[1].strip()
    text = "\n".join(f"# {line}".rstrip() for line in header.splitlines())
    body = yaml.safe_dump(result, allow_unicode=True, sort_keys=False, width=100)
    (HERE / "agent_questions.yaml").write_text(f"{text}\n\n{body}", "utf-8")
    counts = {split: 0 for split in ("development", "test")}
    for entry in result.values():
        counts[entry["split"]] += len(entry["questions"])
    for split, count in counts.items():
        documents_in = sum(entry["split"] == split for entry in result.values())
        print(f"{split}: {documents_in} documents, {count} questions")


if __name__ == "__main__":
    main()
