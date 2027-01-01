"""Download the models that read the PDFs while the image is built.

The containers then start without the internet, and no first document has to wait for a
download. The same models as pipeline/digital.py and pipeline/scanned.py.
"""

from docling.datamodel.base_models import InputFormat
from docling.datamodel.layout_model_specs import DOCLING_LAYOUT_EGRET_LARGE, DOCLING_LAYOUT_HERON
from docling.datamodel.pipeline_options import (
    LayoutOptions,
    OcrMode,
    PdfPipelineOptions,
    RapidOcrOptions,
)
from docling.document_converter import DocumentConverter, PdfFormatOption

scans = PdfPipelineOptions(
    do_ocr=True, ocr_options=RapidOcrOptions(backend="torch", mode=OcrMode.FULL_PAGE)
)
digital = [
    PdfPipelineOptions(do_ocr=False, layout_options=LayoutOptions(model_spec=model))
    for model in (DOCLING_LAYOUT_HERON, DOCLING_LAYOUT_EGRET_LARGE)
]
for options in (*digital, scans):
    DocumentConverter(
        format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=options)}
    ).initialize_pipeline(InputFormat.PDF)
