"""Review screen: upload a statement, follow its processing, then check the extracted
values against the page they come from, correct them and validate the document.

Run with: streamlit run src/credit_risk/ui/app.py (the API must be running).
"""

from datetime import date

import streamlit as st

from credit_risk.pipeline.numbers import AmountError, parse_amount
from credit_risk.ui import client as api_client
from credit_risk.ui.client import ApiError
from credit_risk.ui.review import flagged_first, highlight, table_rows, value_label

SCALE = 2  # pixels per PDF point in the page images
WAITING = {"queued", "processing"}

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


def show_page(document_id: int, number: int, box: list[float] | None = None) -> None:
    png = api.page_image(document_id, number, SCALE)
    st.image(highlight(png, box, SCALE), caption=f"Page {number}", width="stretch")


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
    ids = [document["id"] for document in documents]
    names = {
        document["id"]: (
            f"#{document['id']} {document['company'] or 'Company not found'}"
            f" · {document['period_end'] or 'period not found'} · {document['status']}"
        )
        for document in documents
    }
    current = st.session_state.get("document_id")
    document_id = st.selectbox(
        "Document", ids, index=ids.index(current) if current in ids else 0, format_func=names.get
    )
    st.session_state.document_id = document_id

# --- The document ----------------------------------------------------------------------
document = api.document(document_id)
st.title(document["company"] or "Company not found")
st.caption(
    f"Period ending {document['period_end'] or 'not found'} · unit: "
    f"{document['unit'] or 'not found'} · status: {document['status']}"
)
for warning in document["warnings"]:
    st.warning(f"Warning: {warning.replace('_', ' ')}")

if document["status"] in WAITING:
    st.info("The document is being processed. This takes a few minutes per document.")
    st.button("Refresh")
    st.stop()
if document["status"] == "failed":
    st.error("Processing failed. The error is recorded in the job's steps.")
    st.stop()

values = api.values(document_id)
flagged = [value for value in values if value["check_status"] == "failed"]
reviewing = document["status"] == "awaiting_review"

counts = st.columns(3)
counts[0].metric("Values", len(values))
counts[1].metric("Flagged by the checks", len(flagged))
counts[2].metric("Required fields missing", len(document["missing_fields"]))

table, page = st.columns([3, 2])

# --- Values, flagged first ---------------------------------------------------------------
with table:
    only_flagged = st.toggle("Show flagged values only", value=bool(flagged))
    shown = flagged_first(flagged if only_flagged else values)
    if shown:
        st.dataframe(
            table_rows(shown),
            hide_index=True,
            width="stretch",
            column_config={"Page": st.column_config.NumberColumn(format="%d")},
        )
    else:
        st.info("No value to show.")

# --- One value next to its page ----------------------------------------------------------
with page:
    if shown:
        value = st.selectbox("Value to review", shown, format_func=value_label)
        for check in value["failed_checks"]:
            detail = check["detail"]
            amounts = (
                f" ({detail['left']:,.0f} vs {detail['right']:,.0f})".replace(",", " ")
                if "left" in detail
                else ""
            )
            st.error(f"{check['description']}{amounts}")
        show_page(document_id, value["page_number"], value["box"])

        if reviewing:
            with st.form("correction", clear_on_submit=True):
                st.subheader("Correct this value")
                new_value = amount_input("Correct amount, as printed", "correct_amount")
                reason = st.text_input("Reason", key="correct_reason")
                if st.form_submit_button("Save the correction"):
                    if new_value is None or not reason:
                        st.error("Give the correct amount and the reason.")
                    else:
                        api.correct(value["id"], new_value, reason)
                        st.rerun()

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
            reason = st.text_input("Reason", value="Not found by the pipeline", key="add_reason")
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
