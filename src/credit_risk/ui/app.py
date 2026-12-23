"""Review screen: upload a statement, follow its processing, then check the work in two
steps: what Docling read on each page, then each statement table after processing, next to
its PDF page, where the values are corrected and the document validated.

Run with: streamlit run src/credit_risk/ui/app.py (the API must be running).
"""

from datetime import date

import streamlit as st

from credit_risk.pipeline.numbers import AmountError, parse_amount
from credit_risk.ui import client as api_client
from credit_risk.ui.client import ApiError
from credit_risk.ui.review import (
    CHECK_WORDS,
    GROUPS,
    LEGEND,
    SCANNED_DOCUMENTS,
    docling_frames,
    documents_in,
    draw_frames,
    group_of,
    page_frames,
    plain_table,
    progress_text,
    selected_cell,
    styled_table,
)

SCALE = 2  # pixels per PDF point in the page images
WAITING = {"queued", "processing"}
REFRESH_SECONDS = 3

st.set_page_config(page_title="Credit Risk Analyzer", layout="wide")
api = api_client.make_client()


def amount_input(label: str, key: str) -> str | None:
    """An amount typed as in the statements ("1 234 567,890" or "(12 500)"), read by the
    same parser as the pipeline. None, with the reason shown, when it cannot be read."""
    text = st.text_input(label, key=key)
    if not text:
        return None
    try:
        return str(parse_amount(text))
    except AmountError as error:
        st.error(f"This amount cannot be read: {error}")
        return None


def show_page(document_id: int, number: int, frames: list | None = None) -> None:
    png = api.page_image(document_id, number, SCALE)
    st.image(draw_frames(png, frames or [], SCALE), caption=f"Page {number}", width="stretch")


def show_cell(cell: dict | None, values: dict[int, dict], page_number: int) -> None:
    """What the analyst needs about the cell picked in the table."""
    if cell is None:
        st.info("Click an amount in the table: it is framed in blue on the page.")
        return
    if cell["value_id"] is None:
        if cell["not_read"]:
            st.warning(
                f"**{cell['text']}** was not read by the pipeline ({cell['not_read']}). "
                f"If a required field needs it, add it below with page {page_number}."
            )
        else:
            st.caption(f'"{cell["text"]}" is not an amount read by the pipeline.')
        return
    value = values[cell["value_id"]]
    column = "" if value["column_type"] == "real" else f", {value['column_type']} column"
    st.markdown(
        f"**{value['label']}** · {value['period_end']}{column} · read as "
        f"**{value['raw_text']}** · source: {value['source']} · "
        f"checks: {CHECK_WORDS[value['check_status']]}"
    )
    for check in value["failed_checks"]:
        detail = check["detail"]
        amounts = (
            f" ({detail['left']:,.0f} vs {detail['right']:,.0f})".replace(",", " ")
            if "left" in detail
            else ""
        )
        st.error(f"{check['description']}{amounts}")
    if reviewing:
        with st.form(f"correction_{value['id']}", clear_on_submit=True):
            new_value = amount_input("Correct amount, as printed", "correct_amount")
            reason = st.text_input("Reason", key="correct_reason")
            if st.form_submit_button("Save the correction"):
                if new_value is None or not reason:
                    st.error("Give the correct amount and the reason.")
                else:
                    api.correct(value["id"], new_value, reason)
                    st.rerun()


# --- Choose or upload a document ---------------------------------------------------------
with st.sidebar:
    st.header("Documents")
    uploaded = st.file_uploader("Upload a financial statement (PDF)", type="pdf")
    if uploaded is not None and st.button("Process this file", type="primary"):
        try:
            st.session_state.document_id = api.upload(uploaded.name, uploaded.getvalue())
            st.success("Uploaded: processing has started.")
        except ApiError as error:
            if error.document_id is None:
                st.error(str(error))
            else:  # the same file was uploaded before: open that document
                st.session_state.document_id = error.document_id
                st.info(f"{error} It is shown here.")

    documents = api.documents()
    if not documents:
        st.info("No document yet: upload a statement to start.")
        st.stop()
    current = st.session_state.get("document_id")
    known = {document["id"]: document for document in documents}
    groups = list(GROUPS)
    start = group_of(known[current]) if current in known else groups[0]
    group = st.radio("Type", groups, index=groups.index(start), horizontal=True)
    documents = documents_in(documents, group)
    if not documents:
        st.info(f"No document in {group.lower()} yet.")
        st.stop()
    ids = [document["id"] for document in documents]
    names = {
        document["id"]: (
            f"#{document['id']} {document['company'] or 'Company not found'}"
            f" · {document['period_end'] or 'period not found'} · {document['status']}"
        )
        for document in documents
    }
    document_id = st.selectbox(
        "Document", ids, index=ids.index(current) if current in ids else 0, format_func=names.get
    )
    st.session_state.document_id = document_id

    with st.expander("Delete this document"):
        st.write(
            "Removes the document and everything read from it: pages, values, checks and "
            "corrections. The PDF on your computer is not touched."
        )
        if st.button("Delete it", type="primary", key="delete_document"):
            try:
                api.delete(document_id)
                del st.session_state.document_id
                st.rerun()
            except ApiError as error:
                st.error(str(error))

# --- The document ----------------------------------------------------------------------
document = api.document(document_id)
st.title(document["company"] or "Company not found")
st.caption(
    f"Period ending {document['period_end'] or 'not found'} · unit: "
    f"{document['unit'] or 'not found'} · status: {document['status']}"
)
if document["kind"] in GROUPS[SCANNED_DOCUMENTS]:
    st.info(
        "Scanned document: its pages were read by OCR. Compare each amount and the row it "
        "sits in with the page: OCR can misread a digit or shift a row."
    )
for warning in document["warnings"]:
    st.warning(f"Warning: {warning.replace('_', ' ')}")


@st.fragment(run_every=REFRESH_SECONDS)
def follow_processing(document_id: int) -> None:
    """Show where the processing is, asked again every few seconds; the review opens by
    itself when it is done."""
    document = api.document(document_id)
    if document["status"] not in WAITING:
        st.rerun()
    share, text = progress_text(document["progress"])
    st.progress(share, text=text)
    st.caption(
        "This page follows the processing by itself. About 20 seconds to a minute for a "
        "digital PDF, a few minutes for a long scan."
    )


if document["status"] in WAITING:
    follow_processing(document_id)
    st.stop()
if document["status"] == "failed":
    st.error("Processing failed. The error is recorded in the job's steps.")
    st.stop()

values = {value["id"]: value for value in api.values(document_id)}
flagged = [value for value in values.values() if value["check_status"] == "failed"]
reviewing = document["status"] == "awaiting_review"

counts = st.columns(3)
counts[0].metric("Values", len(values))
counts[1].metric("Flagged by the checks", len(flagged))
counts[2].metric("Required fields missing", len(document["missing_fields"]))

read_tab, processed_tab = st.tabs(["1 · Read by Docling", "2 · After processing"])

# --- Step 1: each page as Docling read it --------------------------------------------------
with read_tab:
    st.caption(
        "What Docling extracted from each page, before any processing: the tables cell by "
        "cell (one frame colour per column on the page) and the text."
    )
    pages = api.pages(document_id)
    if not pages:
        st.info("No page was read.")
    else:
        names = {
            page["number"]: (
                f"Page {page['number']} · {page['name']} · "
                f"{'scanned (OCR)' if page['is_scanned'] else 'digital'} · "
                f"{page['table_count']} table(s)"
            )
            for page in pages
        }
        statements_first = [p["number"] for p in pages if p["kind"] not in ("notes", "other")]
        numbers = list(names)
        number = st.selectbox(
            "Page",
            numbers,
            index=numbers.index(statements_first[0]) if statements_first else 0,
            format_func=names.get,
            key=f"docling_page_{document_id}",
        )
        content = api.page(document_id, number)
        st.caption(
            "Scanned page: layout and tables found by Docling, text read by RapidOCR."
            if content["is_scanned"]
            else "Digital page: layout and tables found by Docling, text from the PDF itself."
        )
        pdf_side, read_side = st.columns(2)
        with pdf_side:
            show_page(document_id, number, docling_frames(content["tables"]))
        with read_side:
            if not content["tables"]:
                st.caption("No table found on this page.")
            for index, rows in enumerate(content["tables"], start=1):
                columns = len(rows[0]) if rows else 0
                st.markdown(f"**Table {index}** · {len(rows)} rows × {columns} columns")
                st.dataframe(
                    plain_table(rows),
                    hide_index=True,
                    width="stretch",
                    height=35 * (len(rows) + 1) + 3,
                )
            with st.expander("Text read on the page", expanded=not content["tables"]):
                st.markdown(content["text"] or "_No text._")

# --- Step 2: after processing ---------------------------------------------------------------
with processed_tab:
    # --- Each statement table next to its page -----------------------------------------------
    statements = api.statements(document_id)
    if not statements:
        st.warning("No statement page was found in this document.")
    else:
        page = st.selectbox(
            "Statement page",
            statements,
            format_func=lambda page: f"Page {page['number']} · {page['name']}",
        )
        st.caption(LEGEND)
        pdf_side, table_side = st.columns(2)
        selected = None
        with table_side:
            if not page["tables"]:
                st.warning("No table was found on this page.")
            for index, rows in enumerate(page["tables"]):
                event = st.dataframe(
                    styled_table(rows),
                    hide_index=True,
                    width="stretch",
                    height=35 * (len(rows) + 1) + 3,  # every row, no scrolling
                    on_select="rerun",
                    selection_mode="single-cell",
                    key=f"table_{document_id}_{page['number']}_{index}",
                )
                selected = selected_cell(rows, event.selection.cells) or selected
        with pdf_side:
            show_page(document_id, page["number"], page_frames(page["tables"], selected))
        with table_side:
            show_cell(selected, values, page["number"])

    # --- Missing values and validation ------------------------------------------------------
    st.divider()
    if document["missing_fields"]:
        st.subheader("Required fields missing")
        st.write(
            "Validation waits for these fields. Find each one in the PDF and add it with its page."
        )
        if reviewing and document["period_end"] is None:
            st.error("The period of the document was not found, so values cannot be added.")
        elif reviewing:
            with st.form("add_value", clear_on_submit=True):
                field = st.selectbox("Field", document["missing_fields"], key="add_field")
                page_number = st.number_input(
                    "Page", min_value=1, max_value=max(document["page_count"], 1), key="add_page"
                )
                amount = amount_input("Amount, as printed", "add_amount")
                reason = st.text_input(
                    "Reason", value="Not found by the pipeline", key="add_reason"
                )
                if st.form_submit_button("Add the value"):
                    if amount is None or not reason:
                        st.error("Give the amount and the reason.")
                    else:
                        period = date.fromisoformat(document["period_end"])
                        try:
                            api.add_value(document_id, field, period, amount, page_number, reason)
                            st.rerun()
                        except ApiError as error:
                            st.error(str(error))
            with st.expander("Browse the pages"):
                number = st.number_input(
                    "Page to show", min_value=1, max_value=max(document["page_count"], 1)
                )
                show_page(document_id, number)

    if reviewing:
        st.subheader("Validation")
        st.write(
            "Validate once the flagged values are reviewed. Validated values are used for the "
            "ratios and the report, and can no longer change."
        )
        if st.button(
            "Validate the document", type="primary", disabled=bool(document["missing_fields"])
        ):
            try:
                api.validate(document_id)
                st.rerun()
            except ApiError as error:
                st.error(str(error))
    elif document["status"] == "validated":
        st.success("Validated: these values are used for the ratios and the report.")
