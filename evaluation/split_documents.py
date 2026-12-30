"""Split the collected documents between development and test, at random, before measuring.

The draw is stratified: each kind of document (digital, scanned, interim or
consolidated, out of scope) goes half to development and half to test, so the
random draw cannot put all scanned documents on one side. The seed is fixed, so
running the script again gives the same split. The 7 original samples stay in
development: the rules were designed on them. A test document used later to correct a
rule moves to development (MOVED), as it no longer measures anything honestly.

    python evaluation/split_documents.py
"""

import random
import re
from collections import defaultdict
from pathlib import Path

import yaml

DOCUMENTS = Path(__file__).with_name("documents.yaml")
SEED = 12
ORIGINAL_SAMPLES = "pdf/"
MOVED = {"test/cellcom_efd31122025.pdf"}  # columns given to the wrong year


def kind(document: dict) -> str:
    if document["scope"] == "out":
        return "out of scope"
    if document["scanned"] != "none":
        return "scanned"
    if re.match(r"(interim|consolidated)", document.get("remark", "")):
        return "interim or consolidated"
    return "digital"


def main() -> None:
    text = DOCUMENTS.read_text("utf-8")
    documents = yaml.safe_load(text)
    groups = defaultdict(list)
    for document in documents:
        if not document["file"].startswith(ORIGINAL_SAMPLES):
            groups[kind(document)].append(document["file"])

    rng = random.Random(SEED)
    development = set()
    for name, files in sorted(groups.items()):
        files = sorted(files)
        rng.shuffle(files)
        chosen = files[: len(files) // 2]
        development.update(chosen)
        print(f"{name}: {len(chosen)} development, {len(files) - len(chosen)} test")

    development |= MOVED
    for document in documents:
        file = document["file"]
        if file.startswith(ORIGINAL_SAMPLES):
            continue
        split = "development" if file in development else "test"
        pattern = rf"(- file: {re.escape(file)}\n  split: )\w+"
        text, count = re.subn(pattern, rf"\g<1>{split}", text)
        assert count == 1, file
    DOCUMENTS.write_text(text, "utf-8")


if __name__ == "__main__":
    main()
