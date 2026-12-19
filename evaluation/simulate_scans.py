"""Turn digital evaluation PDFs into simulated scans, at three levels of quality.

Few real scans of company statements exist in the evaluation set, too few to compare OCR
engines. The digital documents already have their key amounts written by hand
(documents.yaml), so a degraded copy of each one is a scanned document whose right answers
are known. Every page is rendered as an image (no text layer left), then degraded like a
printed page put through an office scanner:

- clean:  rendered at 200 dpi, in grey; nothing else;
- medium: a slight rotation, a little blur, grey paper with noise, lighter ink, JPEG;
          calibrated on the "_moyen" scans of data/scanned/;
- poor:   150 dpi, a larger rotation, more blur and noise, low contrast, specks, strong JPEG.

The copies are written to data/simulated/<level>/<name>_simulated_<level>.pdf (not in git),
with the same page numbers as the original, so its entry in documents.yaml still applies.
The randomness is seeded by the file name and the page, so a run gives the same files.

    python evaluation/simulate_scans.py                   # development documents with values
    python evaluation/simulate_scans.py --split test
"""

import hashlib
import io
import sys
from pathlib import Path

import cv2
import numpy as np
import pypdfium2 as pdfium
import yaml
from PIL import Image

from credit_risk.pipeline.pages import detect_page_types

DATA = Path("data")
DOCUMENTS = Path(__file__).with_name("documents.yaml")
SIMULATED = DATA / "simulated"
LEVELS = {
    #          dpi, rotation (degrees), blur, noise, paper, ink, specks, jpeg quality
    "clean": dict(dpi=200, rotation=0.0, blur=0.0, noise=0, paper=255, ink=0, specks=0, jpeg=95),
    "medium": dict(dpi=200, rotation=1.0, blur=0.8, noise=8, paper=238, ink=40, specks=0, jpeg=70),
    "poor": dict(dpi=150, rotation=2.0, blur=1.3, noise=16, paper=215, ink=90, specks=300, jpeg=35),
}


def simulated_path(file: str, level: str) -> Path:
    """Where the simulated copy of an evaluation document is written."""
    return SIMULATED / level / f"{Path(file).stem}_simulated_{level}.pdf"


def simulated_documents(documents: list[dict], split: str, level: str) -> list[dict]:
    """The documents.yaml entries of the simulated copies: same pages and right answers as
    the original, with the simulated file, read as a fully scanned document."""
    return [
        {**d, "file": simulated_path(d["file"], level).relative_to(DATA).as_posix(),
         "scanned": "full", "simulated_from": d["file"]}
        for d in documents
        if d["split"] == split and "values" in d and d.get("scanned", "none") == "none"
    ]  # fmt: skip


def degrade(page: np.ndarray, level: str, rng: np.random.Generator) -> np.ndarray:
    """A grey page image (0 black, 255 white) made to look scanned at `level`."""
    settings = LEVELS[level]
    image = page.astype(np.float32)
    # Ink lighter and paper greyer: map 0..255 to ink..paper.
    image = settings["ink"] + image * (settings["paper"] - settings["ink"]) / 255
    if settings["rotation"]:
        angle = rng.uniform(-settings["rotation"], settings["rotation"])
        height, width = image.shape
        matrix = cv2.getRotationMatrix2D((width / 2, height / 2), angle, 1.0)
        image = cv2.warpAffine(image, matrix, (width, height), borderValue=float(settings["paper"]))
    if settings["blur"]:
        image = cv2.GaussianBlur(image, (0, 0), settings["blur"])
    if settings["noise"]:
        image += rng.normal(0, settings["noise"], image.shape)
    for _ in range(settings["specks"]):
        y, x = rng.integers(0, image.shape[0]), rng.integers(0, image.shape[1])
        cv2.circle(
            image, (int(x), int(y)), int(rng.integers(1, 3)), float(rng.integers(0, 120)), -1
        )
    image = np.clip(image, 0, 255).astype(np.uint8)
    # A scanner saves JPEG: the compression blurs thin strokes and adds block noise.
    buffer = io.BytesIO()
    Image.fromarray(image).save(buffer, "JPEG", quality=settings["jpeg"])
    return np.array(Image.open(buffer))


def seed(file: str, page: int) -> int:
    return int.from_bytes(hashlib.sha256(f"{file}:{page}".encode()).digest()[:8], "little")


def simulate(file: str, level: str) -> Path:
    """Write the simulated copy of one document at one level; return its path."""
    target = simulated_path(file, level)
    target.parent.mkdir(parents=True, exist_ok=True)
    dpi = LEVELS[level]["dpi"]
    pdf = pdfium.PdfDocument(str(DATA / file))
    pages = []
    try:
        for number, page in enumerate(pdf, start=1):
            grey = np.array(page.render(scale=dpi / 72, grayscale=True).to_pil().convert("L"))
            image = degrade(grey, level, np.random.default_rng(seed(file, number)))
            pages.append(Image.fromarray(image))
    finally:
        pdf.close()
    pages[0].save(target, save_all=True, append_images=pages[1:], resolution=dpi)
    if not all(detect_page_types(str(target))):
        raise RuntimeError(f"{target}: a page still reads as digital")
    return target


def main(split: str) -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    documents = yaml.safe_load(DOCUMENTS.read_text("utf-8"))
    chosen = [d["simulated_from"] for d in simulated_documents(documents, split, "clean")]
    for file in chosen:
        for level in LEVELS:
            if not simulated_path(file, level).exists():
                simulate(file, level)
        print(file, flush=True)
    print(f"{len(chosen)} documents, {len(LEVELS)} levels: {SIMULATED}")


if __name__ == "__main__":
    main(sys.argv[sys.argv.index("--split") + 1] if "--split" in sys.argv else "development")
