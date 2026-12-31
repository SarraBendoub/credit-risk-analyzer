"""Review screen: upload a statement, follow its processing, then check the work: the whole
PDF with what was found about it, what Docling read on each page, then each statement table
after processing, next to its PDF page, then the ratios: the analyst accepts the line
proposed for each figure or chooses another one; then the report, and questions to the agent.
In English or French.

Run with: streamlit run src/credit_risk/ui/app.py (the API must be running).
"""

import streamlit as st

from credit_risk.config import settings
from credit_risk.report.content import OUT_OF_SCOPE
from credit_risk.ui import client as api_client
from credit_risk.ui.client import ApiError
from credit_risk.ui.review import (
    GROUPS,
    SCANNED_DOCUMENTS,
    calculation,
    day,
    docling_frames,
    document_details,
    documents_in,
    draw_frames,
    figure_table,
    group_of,
    in_words,
    page_frames,
    pages_table,
    plain_table,
    progress_text,
    ratio_badge,
    ratio_figures,
    ratio_text,
    selected_cell,
    split_ratios,
    styled_table,
    table_changes,
    term_name,
    terms_table,
    why_not_calculable,
)
from credit_risk.ui.texts import LANGUAGES, text, word

SCALE = 2  # pixels per PDF point in the page images
WAITING = {"queued", "processing"}
REFRESH_SECONDS = 3

st.set_page_config(page_title="Credit Risk Analyzer", layout="wide")
api = api_client.make_client()

# The language is chosen first, in the sidebar: every text below uses it.
st.session_state.setdefault("language", settings.ui_language)
with st.sidebar:
    language = st.selectbox(
        "Language · Langue", list(LANGUAGES), format_func=LANGUAGES.get, key="language"
    )


def t(key: str, **values) -> str:
    return text(language, key, **values)


def show_page(document_id: int, number: int, frames: list | None = None) -> None:
    png = api.page_image(document_id, number, SCALE)
    image = draw_frames(png, frames or [], SCALE)
    st.image(image, caption=t("page_caption", number=number), width="stretch")


def show_cell(cell: dict | None, values: dict[int, dict], page_number: int) -> None:
    """What the analyst needs about the cell picked in the table."""
    if cell is None:
        st.info(t("click_amount"))
        return
    if cell["printed"] is not None:
        st.success(t("edit.corrected", text=cell["text"], printed=cell["printed"] or "—"))
    if cell["value_id"] is None:
        if cell["not_read"]:
            reason = word(language, "reason", cell["not_read"])
            st.warning(t("not_read_cell", text=cell["text"], reason=reason, page=page_number))
        else:
            st.caption(t("not_an_amount", text=cell["text"]))
        return
    value = values[cell["value_id"]]
    column = (
        ""
        if value["column_type"] == "real"
        else t("other_column", type=word(language, "column_type", value["column_type"]))
    )
    st.markdown(
        t(
            "value_details",
            label=value["label"],
            period=value["period_end"],
            column=column,
            raw=value["raw_text"],
            source=word(language, "source", value["source"]),
        )
    )


def edit_table(rows: list[list[dict]], page_number: int, index: int) -> None:
    """A statement table the analyst can correct, cell by cell."""
    st.caption(t("edit.explained"))
    corrected = st.data_editor(
        plain_table(rows),
        hide_index=True,
        width="stretch",
        height=35 * (len(rows) + 1) + 3,
        key=f"editor_{document_id}_{page_number}_{index}",
    )
    changes = table_changes(rows, corrected)
    if changes:
        st.info(t("edit.count", count=len(changes)))
    if st.button(
        t("edit.save"),
        type="primary",
        disabled=not changes,
        key=f"save_table_{page_number}_{index}",
    ):
        try:
            api.correct_table(document_id, page_number, index, changes)
            st.rerun()
        except ApiError as error:
            st.error(str(error))


def accept_page(page_number: int, values: dict[int, dict]) -> None:
    """Accept every figure of a page at once, after comparing it with the PDF."""
    on_page = [value for value in values.values() if value["page_number"] == page_number]
    waiting = sum(1 for value in on_page if not value["accepted"])
    if not on_page:
        return
    if not waiting:
        st.success(t("page_accepted", count=len(on_page)))
    elif st.button(t("accept_page", count=waiting), key=f"accept_page_{page_number}"):
        try:
            api.accept_page(document_id, page_number)
            st.rerun()
        except ApiError as error:
            st.error(str(error))


def show_formula(ratio: dict) -> None:
    """The formula in the words of the tables, its calculation, and what each term is."""
    st.markdown(f"**{t('formula')}** : {in_words(ratio, ratio['formula'], language)}")
    numbers = calculation(ratio, language)
    if numbers:
        st.markdown(f"**{t('calculation')}** : {numbers}")
    # A static table: it wraps the long texts, which a dataframe cuts.
    st.table(terms_table(ratio, language).set_index(t("column.term")))


def show_ratio(ratio: dict) -> None:
    """One ratio: its value, meaning and formula, the figures it uses with their page and
    whether they are accepted, and its warnings."""
    with st.expander(ratio_option(ratio)):
        st.write(word(language, "meaning", ratio["ratio"]))
        show_formula(ratio)
        if "negative_divisor" in ratio["warnings"]:
            st.warning(t("negative_divisor"))
        if ratio["inputs"]:
            st.dataframe(ratio_figures(ratio["inputs"], language), hide_index=True)


def ratio_option(ratio: dict) -> str:
    """How a ratio is listed: its status, name and value."""
    name = word(language, "ratio", ratio["ratio"])
    return f"{ratio_badge(ratio)} {name} · {ratio_text(ratio['value'], ratio['unit'], language)}"


def figure_option(item: tuple[str, dict | None], ratio: dict) -> str:
    """How a figure is listed: its status, name, amount and page."""
    field, figure = item
    name = term_name(ratio, field, language)
    if figure is None:
        return f"❓ {name} · {t('not_found')}"
    badge = "✅" if figure["accepted"] else "🔵"
    return f"{badge} {name} · {figure['raw_text']} · p. {figure['page_number']}"


def review_figure(field: str, figure: dict | None, period: str, statements: list[dict]) -> None:
    """The proposed line of a figure in its statement table, next to its PDF page: the
    analyst accepts it, or refuses it and clicks the right cell, which replaces it."""
    numbers = [page["number"] for page in statements]
    if figure and figure["page_number"] in numbers:
        number = figure["page_number"]
    else:
        number = st.selectbox(
            t("statement_page"),
            numbers,
            format_func=lambda n: t(
                "statement_option",
                number=n,
                name=word(language, "kind", statements[numbers.index(n)]["statement"]),
            ),
            key=f"figure_page_{field}_{period}",
        )
    page = statements[numbers.index(number)]
    value_id = figure["value_id"] if figure else None
    pdf_side, table_side = st.columns(2)
    clicked = None  # (table, row, column, cell)
    with table_side:
        st.caption(t("figure_explained"))
        for index, rows in enumerate(page["tables"]):
            event = st.dataframe(
                figure_table(rows, value_id),
                hide_index=True,
                width="stretch",
                height=35 * (len(rows) + 1) + 3,
                on_select="rerun",
                selection_mode="single-cell",
                key=f"figure_table_{field}_{period}_{number}_{index}",
            )
            for row, column in event.selection.cells:
                clicked = (index, row, int(column) - 1, rows[row][int(column) - 1])
    proposed = next(
        (
            cell
            for rows in page["tables"]
            for row in rows
            for cell in row
            if value_id is not None and cell["value_id"] == value_id
        ),
        None,
    )
    with pdf_side:
        show_page(
            document_id, number, page_frames(page["tables"], clicked[3] if clicked else proposed)
        )
    with table_side:
        try:
            if clicked and clicked[3]["value_id"] != value_id:
                st.info(t("cell_clicked", text=clicked[3]["text"]))
                if st.button(t("use_cell", label=word(language, "field", field)), type="primary"):
                    table, row, column, _ = clicked
                    api.choose(document_id, field, period, number, table, row, column)
                    st.rerun()
            elif figure and st.session_state.get(f"refused_{value_id}"):
                st.warning(t("choose_other_line", label=word(language, "field", field)))
            elif figure:
                accept, refuse = st.columns(2)
                if not figure["accepted"] and accept.button(
                    t("accept_line"), type="primary", key=f"accept_{value_id}"
                ):
                    api.accept(value_id)
                    st.rerun()
                if figure["accepted"]:
                    accept.success(t("line_accepted"))
                if refuse.button(t("refuse_line"), key=f"refuse_{value_id}"):
                    # Nothing is deleted: the analyst clicks the right cell, which replaces it.
                    st.session_state[f"refused_{value_id}"] = True
                    st.rerun()
            else:
                st.warning(t("figure_not_found"))
        except ApiError as error:
            st.error(str(error))


# --- Choose or upload a document ---------------------------------------------------------
with st.sidebar:
    st.header(t("documents"))
    uploaded = st.file_uploader(t("upload"), type="pdf")
    if uploaded is not None and st.button(t("process"), type="primary"):
        try:
            st.session_state.document_id = api.upload(uploaded.name, uploaded.getvalue())
            st.success(t("uploaded"))
        except ApiError as error:
            if error.document_id is None:
                st.error(str(error))
            else:  # the same file was uploaded before: open that document
                st.session_state.document_id = error.document_id
                st.info(t("already_uploaded", id=error.document_id))

    documents = api.documents()
    if not documents:
        st.info(t("no_document"))
        st.stop()
    current = st.session_state.get("document_id")
    known = {document["id"]: document for document in documents}
    groups = list(GROUPS)
    start = group_of(known[current]) if current in known else groups[0]
    group = st.radio(
        t("type"),
        groups,
        index=groups.index(start),
        horizontal=True,
        format_func=lambda group: t(f"group.{group}"),
    )
    documents = documents_in(documents, group)
    if not documents:
        st.info(t("no_document_in_group"))
        st.stop()
    ids = [document["id"] for document in documents]
    names = {
        document["id"]: t(
            "document_option",
            id=document["id"],
            company=document["company"] or t("company_not_found"),
            period=document["period_end"] or t("period_not_found"),
            status=word(language, "status", document["status"]),
        )
        for document in documents
    }
    document_id = st.selectbox(
        t("document"), ids, index=ids.index(current) if current in ids else 0, format_func=names.get
    )
    st.session_state.document_id = document_id

    with st.expander(t("delete_title")):
        st.write(t("delete_explained"))
        if st.button(t("delete"), type="primary", key="delete_document"):
            try:
                api.delete(document_id)
                del st.session_state.document_id
                st.rerun()
            except ApiError as error:
                st.error(str(error))

# --- The document ----------------------------------------------------------------------
document = api.document(document_id)
st.title(document["company"] or t("company_not_found"))
if document["kind"] in GROUPS[SCANNED_DOCUMENTS]:
    st.info(t("scanned_notice"))
for warning in document["warnings"]:
    st.warning(t("warning", warning=word(language, "warning", warning)))


@st.fragment(run_every=REFRESH_SECONDS)
def follow_processing(document_id: int) -> None:
    """Show where the processing is, asked again every few seconds; the review opens by
    itself when it is done."""
    document = api.document(document_id)
    if document["status"] not in WAITING:
        st.rerun()
    share, now = progress_text(document["progress"], language)
    st.progress(share, text=now)
    st.caption(t("follows_itself"))


if document["status"] in WAITING:
    follow_processing(document_id)
    st.stop()
if document["status"] == "failed":
    st.error(t("processing_failed"))
    st.stop()

values = {value["id"]: value for value in api.values(document_id)}

counts = st.columns(2)
counts[0].metric(t("values"), len(values))
counts[1].metric(t("missing"), len(document["missing_fields"]))
if document["missing_fields"]:
    names = ", ".join(word(language, "field", field) for field in document["missing_fields"])
    st.warning(t("missing_required", fields=names))

document_tab, read_tab, processed_tab, ratios_tab, report_tab, questions_tab = st.tabs(
    [
        t(f"tab.{name}")
        for name in ("document", "read", "processed", "ratios", "report", "questions")
    ]
)
pages = api.pages(document_id)

# --- The whole PDF and what was found about it ---------------------------------------------
with document_tab:
    pdf_side, found_side = st.columns([3, 2])
    with pdf_side:
        st.subheader(t("whole_pdf"))
        try:
            st.pdf(api.file(document_id), height=900)
        except ApiError:
            st.warning(t("pdf_gone"))
    with found_side:
        st.subheader(t("found"))
        st.table(dict(document_details(document, language)))
        st.subheader(t("pages_held"))
        only_statements = st.toggle(t("statement_pages_only"), value=True, key="statements_only")
        st.dataframe(
            pages_table(pages, language, statements_only=only_statements),
            hide_index=True,
            width="stretch",
        )

# --- Step 1: each page as Docling read it --------------------------------------------------
with read_tab:
    st.caption(t("read_explained"))
    if not pages:
        st.info(t("no_page"))
    else:
        names = {
            page["number"]: t(
                "page_option",
                number=page["number"],
                name=word(language, "kind", page["kind"]),
                read=t("read.scanned" if page["is_scanned"] else "read.digital"),
                count=page["table_count"],
            )
            for page in pages
        }
        statements_first = [p["number"] for p in pages if p["kind"] not in ("notes", "other")]
        numbers = list(names)
        number = st.selectbox(
            t("page"),
            numbers,
            index=numbers.index(statements_first[0]) if statements_first else 0,
            format_func=names.get,
            key=f"docling_page_{document_id}",
        )
        content = api.page(document_id, number)
        st.caption(t("scanned_page" if content["is_scanned"] else "digital_page"))
        pdf_side, read_side = st.columns(2)
        with pdf_side:
            show_page(document_id, number, docling_frames(content["tables"]))
        with read_side:
            if not content["tables"]:
                st.caption(t("no_table_found"))
            for index, rows in enumerate(content["tables"], start=1):
                columns = len(rows[0]) if rows else 0
                st.markdown(t("table_title", index=index, rows=len(rows), columns=columns))
                st.dataframe(
                    plain_table(rows),
                    hide_index=True,
                    width="stretch",
                    height=35 * (len(rows) + 1) + 3,
                )
            with st.expander(t("page_text"), expanded=not content["tables"]):
                st.markdown(content["text"] or t("no_text"))

# --- Step 2: after processing ---------------------------------------------------------------
with processed_tab:
    # --- Each statement table next to its page -----------------------------------------------
    statements = api.statements(document_id)
    if not statements:
        st.warning(t("no_statement"))
    else:
        page = st.selectbox(
            t("statement_page"),
            statements,
            format_func=lambda page: t(
                "statement_option",
                number=page["number"],
                name=word(language, "kind", page["statement"]),
            ),
        )
        st.caption(t("legend"))
        editing = bool(page["tables"]) and st.toggle(
            t("edit.toggle"), key=f"edit_{document_id}_{page['number']}"
        )
        pdf_side, table_side = st.columns(2)
        selected = None
        with table_side:
            if not page["tables"]:
                st.warning(t("no_table"))
            for index, rows in enumerate(page["tables"]):
                if editing:
                    edit_table(rows, page["number"], index)
                    continue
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
            if not editing:
                show_cell(selected, values, page["number"])
                accept_page(page["number"], values)


# --- Step 3: each ratio and the figures it needs ---------------------------------------------
with ratios_tab:
    ratios = api.ratios(document_id)
    if not ratios:
        st.info(t("no_ratio"))
    else:
        st.caption(t("ratios_explained"))
        periods = sorted({ratio["period_end"] for ratio in ratios}, reverse=True)
        period = st.selectbox(t("period"), periods, format_func=day, key="ratio_period")
        shown = [ratio for ratio in ratios if ratio["period_end"] == period]
        calculable, others = split_ratios(shown)
        done = sum(1 for ratio in calculable if ratio["accepted"])
        st.caption(t("ratios_accepted", accepted=done, total=len(calculable)))

        # The others are listed on request only: to click a figure the pipeline missed.
        listed = calculable
        if others and (st.toggle(t("ratios_show_others"), key="ratio_others") or not calculable):
            listed = calculable + others
        ratio = st.selectbox(t("ratio"), listed, format_func=ratio_option, key=f"ratio_{period}")
        st.write(word(language, "meaning", ratio["ratio"]))
        show_formula(ratio)
        if "negative_divisor" in ratio["warnings"]:
            st.warning(t("negative_divisor"))
        if ratio["value"] is None:
            st.info(why_not_calculable(ratio, language))

        # The figures of this ratio: the proposed line of each, to accept or change.
        found = {figure["field"]: figure for figure in ratio["inputs"]}
        figures = [(field, found.get(field)) for field in ratio["needs"]]
        accepted = sum(1 for _, figure in figures if figure and figure["accepted"])
        st.subheader(t("figures"))
        st.caption(t("figures_accepted", accepted=accepted, total=len(figures)))
        field, figure = st.radio(
            t("figure"),
            figures,
            format_func=lambda item: figure_option(item, ratio),
            key=f"figure_{period}_{ratio['ratio']}",
        )
        if statements:
            review_figure(field, figure, period, statements)

        st.divider()
        st.subheader(t("all_ratios"))
        for family in ("liquidity", "solvency", "profitability"):
            in_family = [item for item in calculable if item["family"] == family]
            if in_family:
                st.markdown(f"**{word(language, 'family', family)}**")
                for item in in_family:
                    show_ratio(item)
        if others:
            with st.expander(t("ratios_left_out", count=len(others))):
                st.caption(t("ratios_left_out_explained"))
                for item in others:
                    name = word(language, "ratio", item["ratio"])
                    st.markdown(f"- **{name}** : {why_not_calculable(item, language)}")

# --- The report ----------------------------------------------------------------------------
with report_tab:
    outside = [warning for warning in document["warnings"] if warning in OUT_OF_SCOPE]
    if outside:
        names = ", ".join(word(language, "warning", warning) for warning in outside)
        st.info(t("report.out_of_scope", warnings=names))
    elif not any(value["accepted"] for value in values.values()):
        st.info(t("report.no_figure"))
    else:
        st.caption(t("report.explained"))
        if ratios:
            latest = [r for r in ratios if r["period_end"] == ratios[0]["period_end"]]
            verified = sum(1 for r in latest if r["accepted"])
            st.caption(t("report.verified", verified=verified, total=len(latest)))
        summary_key, llm_key = f"summary_{document_id}", f"summary_llm_{document_id}"
        if st.button(t("report.write_summary"), key="write_summary"):
            try:
                with st.spinner(t("report.writing")):
                    draft = api.summary(document_id, language)
                if draft["text"]:
                    st.session_state[summary_key] = draft["text"]
                    st.session_state[llm_key] = (draft["text"], draft["model"])
                else:
                    st.warning(t("report.summary_refused", problems="; ".join(draft["problems"])))
            except ApiError as error:
                st.error(str(error))
        summary = st.text_area(t("report.summary_text"), key=summary_key, height=200)
        if st.button(t("report.create"), type="primary", key="create_report"):
            written, model = st.session_state.get(llm_key, (None, None))
            by_llm = bool(summary) and summary == written
            try:
                created = api.create_report(
                    document_id,
                    language,
                    summary or None,
                    "llm" if by_llm else "analyst",
                    model if by_llm else None,
                )
                st.success(t("report.created", id=created["id"]))
            except ApiError as error:
                st.error(str(error))
        reports = api.reports(document_id)
        if reports:
            st.subheader(t("report.previous_reports"))
            chosen = st.selectbox(
                t("report.previous_reports"),
                reports,
                format_func=lambda r: t("report.option", id=r["id"], created=r["created_at"][:16]),
                key="report_choice",
                label_visibility="collapsed",
            )
            content = api.report_file(chosen["id"])
            st.download_button(
                t("report.download"),
                content,
                file_name=f"report_{document_id}_{chosen['id']}.pdf",
                mime="application/pdf",
                key="download_report",
            )
            st.pdf(content, height=800)

# --- Questions to the agent ----------------------------------------------------------------
with questions_tab:
    st.caption(t("questions.explained"))
    history_key, page_key = f"questions_{document_id}", f"question_page_{document_id}"
    history = st.session_state.setdefault(history_key, [])
    year = (document["period_end"] or "")[:4]
    examples = ("revenue", "equity", "guarantees", "related_parties")
    chosen_example = None
    sides = st.columns(2)
    for index, name in enumerate(examples):
        example = t(f"questions.example.{name}", year=year)
        if sides[index % 2].button(example, key=f"example_{name}", width="stretch"):
            chosen_example = example
    notes_only = (
        st.radio(
            t("questions.where"),
            ["all", "notes"],
            format_func=lambda choice: t(f"questions.where.{choice}"),
            horizontal=True,
            key="question_where",
        )
        == "notes"
    )
    typed = st.chat_input(t("questions.ask"), key="question", max_chars=500)
    if question := (typed or chosen_example):
        try:
            with st.spinner(t("questions.searching")):
                answer = api.ask(document_id, question, language, notes_only)
            history.insert(0, {"question": question, **answer})
            st.session_state.pop(page_key, None)
        except ApiError as error:
            st.error(str(error))
    for index, item in enumerate(history):  # the latest first
        number = len(history) - index
        st.chat_message("user").write(item["question"])
        with st.chat_message("assistant"):
            if item["checked"]:
                st.write(item["text"])
            else:
                st.warning(item["text"])
            if not item["notes_searchable"]:
                st.warning(t("questions.no_notes"))
            if item["not_verified"]:
                st.caption(t("questions.not_verified"))
            for cited in item["pages"]:
                if st.button(t("questions.page", number=cited), key=f"cited_{number}_{cited}"):
                    st.session_state[page_key] = (number, cited)
            opened, cited = st.session_state.get(page_key, (None, None))
            if opened == number:
                show_page(document_id, cited)
