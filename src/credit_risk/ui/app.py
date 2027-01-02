"""Review screen: choose or upload a statement and follow its processing, then go through
the work: the document and what was found in it; each statement table next to its PDF page;
the ratios, each made of the printed lines it uses, for the analyst to accept or change;
the report; questions to the agent; and the company over the years. In English or French.

Run with: streamlit run src/credit_risk/ui/app.py (the API must be running).
"""

from io import BytesIO

import streamlit as st
from PIL import Image

from credit_risk.config import settings
from credit_risk.report.content import OUT_OF_SCOPE
from credit_risk.ui import client as api_client
from credit_risk.ui import design, monitoring
from credit_risk.ui.background import workshop
from credit_risk.ui.client import ApiError, ApiUnreachable
from credit_risk.ui.review import (
    GROUPS,
    SCANNED_DOCUMENTS,
    calculation,
    day,
    docling_frames,
    document_details,
    documents_in,
    draw_frames,
    failed_rules,
    figure_table,
    group_of,
    in_words,
    main_figures,
    pages_table,
    period_before,
    period_figures,
    plain_table,
    points_to_look_at,
    printed_in,
    progress_text,
    ratio_badge,
    ratio_text,
    selected_frame,
    split_ratios,
    table_changes,
    term_name,
    terms_table,
    trend_lines,
    why_not_calculable,
)
from credit_risk.ui.texts import LANGUAGES, text, word

SCALE = 2  # pixels per PDF point in the page images
WAITING = {"queued", "processing"}
REFRESH_SECONDS = 3
SUMMARY, QUESTION = "summary", "question"  # what the local LLM works on
MONITORING = "monitoring"  # the view named in the address

st.set_page_config(page_title="Credit Risk Analyzer", layout="wide")
st.html(design.CSS)
api = api_client.make_client()

# The top of the screen: the company on the left, once its document is known, and the
# choice of the document and of the language on the right. Every text uses the language.
st.session_state.setdefault("language", settings.ui_language)
top = st.container(key="top")
company_side, choice_side = top.columns([5, 2], vertical_alignment="top", gap="large")
with choice_side:
    document_side, language_side = st.columns([3, 2], gap="small")
    language = language_side.selectbox(
        "Language · Langue",
        list(LANGUAGES),
        format_func=LANGUAGES.get,
        key="language",
        label_visibility="collapsed",
    )


def t(key: str, **values) -> str:
    return text(language, key, **values)


@st.cache_data(max_entries=40, show_spinner=False)
def page_png(document_id: int, number: int) -> bytes:
    """A page image: the PDF of a document never changes, so it is asked for once."""
    return api.page_image(document_id, number, SCALE)


@st.cache_data(max_entries=100, show_spinner=False)
def printed_table(document_id: int, number: int, answer: str) -> dict | None:
    return api.place(document_id, number, answer)


@st.cache_data(max_entries=4, show_spinner=False)
def pdf_file(document_id: int) -> bytes:
    return api.file(document_id)


@st.fragment(run_every=REFRESH_SECONDS)
def wait_for_the_api() -> None:
    """The page opens by itself once the API answers."""
    try:
        api.documents()
    except ApiUnreachable:
        return
    st.rerun()


@st.fragment(run_every=1)
def follow_work(key: tuple) -> None:
    """What the local LLM is doing now and for how long; the page runs again at the end."""
    work = workshop().running(key)
    if work is None:
        st.rerun()
    doing = t("report.writing") if key[0] == SUMMARY else t(f"questions.step.{work.step}")
    st.info(t("working", doing=doing, seconds=work.seconds), icon=":material/hourglass_top:")
    if workshop().running((SUMMARY if key[0] == QUESTION else QUESTION, key[1])):
        st.caption(t("working_on_both"))


def show_page(document_id: int, number: int, frames: list | None = None) -> None:
    image = draw_frames(page_png(document_id, number), frames or [], SCALE)
    st.image(image, caption=t("page_caption", number=number), width="stretch")


def printed_place(value_id: int) -> tuple[dict, list[dict], dict] | None:
    """Where a value was read: its page, row and cell; none when it has no position."""
    for page in statements:
        for rows in page["tables"]:
            for row in rows:
                for cell in row:
                    if cell["value_id"] == value_id and cell["box"]:
                        return page, row, cell
    return None


def printed_line(
    place: tuple[dict, list[dict], dict] | None, sign: str, name: str, words: str, number: int
) -> str:
    """The line of the PDF an amount comes from, its amount highlighted; in words when it
    has no position on a page."""
    if place is None:
        return design.term_html(sign, None, words, number, SCALE)
    page, row, cell = place
    image = Image.open(BytesIO(page_png(document_id, page["number"]))).convert("RGB")
    line = design.cut_line(image, row, cell, SCALE, design.page_angle(page["tables"]))
    unnamed = None if design.row_label(row, cell) else name
    return design.term_html(sign, line, words, number, SCALE, unnamed)


def ratio_lines(ratio: dict) -> str:
    """The formula of a ratio written with the printed lines of its figures; in words when
    it has no value or cannot be written that way."""
    parts = design.formula_parts(ratio) if ratio["value"] is not None else None
    if parts is None:
        return ""
    ids = {(i["label"], i["page_number"]): i["value_id"] for i in ratio["inputs"]}
    ids |= {i["field"]: i["value_id"] for i in ratio["inputs"]}

    def lines(terms: list[tuple[int, dict]]) -> str:
        written = []
        for index, (sign, term) in enumerate(terms):
            shown = "−" if sign < 0 else "+" if index else ""
            value_id = ids.get(term["name"]) or ids.get((term["label"], term["page_number"]))
            place = printed_place(value_id) if value_id else None
            amount = calculation({**ratio, "formula": term["name"]}, language).split(" = ")[0]
            words = f"{term['label']} : {amount}"
            written.append(printed_line(place, shown, term["label"], words, term["page_number"]))
        return "".join(written)

    above, below = parts
    return lines(above) + ('<div class="cr-line"></div>' + lines(below) if below else "")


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


def ratio_option(ratio: dict) -> str:
    """How a ratio is listed: its name, value, and whether its figures are accepted."""
    name = word(language, "ratio", ratio["ratio"])
    value = ratio_text(ratio["value"], ratio["unit"], language)
    return f"{name} · **{value}** {ratio_badge(ratio)}".rstrip()


def figure_option(key: tuple[str, str], figure: dict | None, ratio: dict) -> str:
    """How a figure is listed: its name, year, amount, page and status."""
    period, field = key
    name = f"{term_name(ratio, field, language)} · {period[:4]}"
    if figure is None:
        return f"{name} · {t('not_found')}"
    badge = " ✓" if figure["accepted"] else ""
    return f"{name} · {figure['raw_text']} · p. {figure['page_number']}{badge}"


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
        show_page(document_id, number, selected_frame(clicked[3] if clicked else proposed))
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


# --- Is the system working well? --------------------------------------------------------------
# For whoever runs it: a page apart from the documents, kept in the address too.
watching = st.query_params.get("view") == MONITORING
with choice_side:
    if st.button(t("monitoring.back" if watching else "monitoring.open"), key="monitoring"):
        if watching:
            del st.query_params["view"]
        else:
            st.query_params["view"] = MONITORING
        st.rerun()
if watching:
    try:
        metrics = api.metrics()
    except ApiUnreachable:
        company_side.html(design.header_html(t("monitoring.title"), t("api_unreachable")))
        wait_for_the_api()
        st.stop()
    company_side.html(design.header_html(t("monitoring.title"), t("monitoring.explained")))
    with st.container(key="body"):
        monitoring.show(metrics, language)
    st.stop()

# --- Choose or upload a document ---------------------------------------------------------
with document_side.popover(t("choose_document"), width="stretch"):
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

    try:
        documents = api.documents()
    except ApiUnreachable:
        company_side.html(design.header_html("Credit Risk Analyzer", t("api_unreachable")))
        wait_for_the_api()
        st.stop()
    if not documents:
        company_side.html(design.header_html("Credit Risk Analyzer", t("no_document")))
        st.stop()
    # The address of the screen names the document: it stays open when the page is refreshed.
    asked = st.query_params.get("document", "")
    current = st.session_state.get("document_id") or (int(asked) if asked.isdigit() else None)
    known = {document["id"]: document for document in documents}
    groups = list(GROUPS)
    # Opened from the company tab: the list follows it, digital or scanned.
    opened = st.session_state.pop("opened", None)
    if opened in known:
        current = opened
        st.session_state.group = group_of(known[opened])
    start = group_of(known[current]) if current in known else groups[0]
    group = st.radio(
        t("type"),
        groups,
        index=groups.index(start),
        horizontal=True,
        format_func=lambda group: t(f"group.{group}"),
        key="group",
    )
    documents = documents_in(documents, group)
    if not documents:
        message = t("no_document_in_group")
        company_side.html(design.header_html("Credit Risk Analyzer", message))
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
        t("document"),
        ids,
        index=ids.index(current) if current in ids else 0,
        format_func=names.get,
    )
    st.session_state.document_id = document_id
    st.query_params["document"] = str(document_id)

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
company = document["company"] or t("company_not_found")
period_end = day(document["period_end"]) or t("period_not_found")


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


if document["status"] in WAITING or document["status"] == "failed":
    company_side.html(design.header_html(company, period_end))
    with st.container(key="body"):
        if document["status"] == "failed":
            st.error(t("processing_failed"))
        else:
            follow_processing(document_id)
    st.stop()

values = {value["id"]: value for value in api.values(document_id)}
statements = api.statements(document_id)
ratios = api.ratios(document_id)
pages = api.pages(document_id)

real = [value for value in values.values() if value["column_type"] == "real"]
latest = document["period_end"] or max((value["period_end"] for value in real), default=None)
accepted_count = sum(1 for value in values.values() if value["accepted"])
company_side.html(
    design.header_html(
        company,
        t("subtitle", period=period_end, accepted=accepted_count, total=len(values)),
    )
)
top.html(design.figures_html(main_figures(period_figures(document, real, latest), language)))

TABS = ("document", "verify", "ratios", "report", "questions", "company")
document_tab, verify_tab, ratios_tab, report_tab, questions_tab, company_tab = st.tabs(
    [t(f"tab.{name}") for name in TABS]
)

# --- The whole PDF and what was found about it ---------------------------------------------
with document_tab:
    if document["kind"] in GROUPS[SCANNED_DOCUMENTS]:
        st.info(t("scanned_notice"))
    for warning in document["warnings"]:
        st.warning(t("warning", warning=word(language, "warning", warning)))
    if document["missing_fields"]:
        names = ", ".join(word(language, "field", field) for field in document["missing_fields"])
        st.warning(t("missing_required", fields=names))
    pdf_side, found_side = st.columns([3, 2])
    with pdf_side:
        st.subheader(t("whole_pdf"))
        try:
            st.pdf(pdf_file(document_id), height=900)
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
    # For whoever checks the pipeline: each page before any processing.
    if st.toggle(t("read_toggle"), key="docling"):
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

# --- Each statement table next to its page ---------------------------------------------------
with verify_tab:
    if not statements:
        st.warning(t("no_statement"))
    else:
        by_number = {page["number"]: page for page in statements}
        rules = failed_rules(list(values.values()), statements, language)
        number = st.radio(
            t("statement_page"),
            list(by_number),
            format_func=lambda n: (
                t(
                    "statement_option",
                    number=n,
                    name=word(language, "kind", by_number[n]["statement"]),
                )
                + (" ⚠" if any(n in rule.pages for rule in rules) else "")
            ),
            horizontal=True,
            label_visibility="collapsed",
            key=f"verify_page_{document_id}",
        )
        page = by_number[number]
        on_page = [rule for rule in rules if number in rule.pages]
        if on_page:
            st.html(design.rules_html(on_page, language))
        explained, correct, accept = st.columns([5, 2, 3], vertical_alignment="center")
        editing = bool(page["tables"]) and correct.toggle(
            t("edit.toggle"), key=f"edit_{document_id}_{number}"
        )
        if not page["tables"]:
            st.warning(t("no_table"))
            show_page(document_id, number)
        elif editing:
            pdf_side, table_side = st.columns(2)
            with pdf_side:
                show_page(document_id, number)
            with table_side:
                for index, rows in enumerate(page["tables"]):
                    edit_table(rows, number, index)
        else:
            explained.caption(t("point_at_a_row"))
            with accept:
                accept_page(number, values)
            st.html(
                design.verify_html(
                    page_png(document_id, number),
                    page["tables"],
                    SCALE,
                    language,
                    t("page_caption", number=number),
                )
            )
            st.caption(t("legend"))

# --- Each ratio, made of the printed lines it uses ---------------------------------------------
with ratios_tab:
    if not ratios:
        st.info(t("no_ratio"))
    else:
        periods = sorted({ratio["period_end"] for ratio in ratios}, reverse=True)
        list_side, ratio_side = st.columns([2, 3], gap="large")
        with list_side:
            # The latest period, next to the one before it, as in the report.
            period = latest if latest in periods else periods[0]
            by_name = {ratio["ratio"]: ratio for ratio in ratios if ratio["period_end"] == period}
            calculable, others = split_ratios(list(by_name.values()))
            earlier = period_before(period, periods)
            before = {r["ratio"]: r for r in ratios if r["period_end"] == earlier}

            done = sum(1 for ratio in calculable if ratio["accepted"])
            st.caption(t("ratios_accepted", accepted=done, total=len(calculable)))
            chosen_list = st.container(key="ratio_list")
            # The others are listed on request only: to click a figure the pipeline missed.
            listed = calculable
            if others:
                with st.expander(t("ratios_left_out", count=len(others))):
                    st.caption(t("ratios_left_out_explained"))
                    for item in others:
                        name = word(language, "ratio", item["ratio"])
                        st.markdown(f"- **{name}** : {why_not_calculable(item, language)}")
                    if st.toggle(t("ratios_show_others"), key="ratio_others") or not calculable:
                        listed = calculable + others
            ratio = by_name[
                chosen_list.radio(
                    t("ratio"),
                    [item["ratio"] for item in listed],
                    format_func=lambda name: ratio_option(by_name[name]),
                    key=f"ratio_{period}",
                    label_visibility="collapsed",
                )
            ]

        with ratio_side:
            points = points_to_look_at(
                period_figures(document, real, period), calculable, list(before.values()), language
            )
            if points:
                st.html(design.points_html(points, language))
            with st.container(key="sheet"):
                bars = [
                    (item["period_end"][:4], ratio_text(item["value"], item["unit"], language),
                     float(item["value"]))
                    for item in (ratio, before.get(ratio["ratio"]))
                    if item and item["value"] is not None
                ]  # fmt: skip
                st.html(
                    design.ratio_html(
                        word(language, "ratio", ratio["ratio"]),
                        ratio_text(ratio["value"], ratio["unit"], language),
                        bars,
                    )
                )
                st.write(word(language, "meaning", ratio["ratio"]))
                # Both years are on the sheet, so the lines of both are shown and accepted.
                shown = [ratio]
                compared = before.get(ratio["ratio"])
                if ratio["value"] is not None and compared and compared["value"] is not None:
                    shown.append(compared)
                printed = [(item, lines) for item in shown if (lines := ratio_lines(item))]
                for item, lines in printed:
                    st.markdown(f"**{day(item['period_end'])}**")
                    st.html(lines)
                if printed:
                    st.caption(t("cut_from_the_pdf"))
                if "negative_divisor" in ratio["warnings"]:
                    st.warning(t("negative_divisor"))
                if ratio["value"] is None:
                    st.info(why_not_calculable(ratio, language))

                # Accept every figure of the ratio, or open them one by one to change one.
                figures = {
                    (item["period_end"], field): next(
                        (figure for figure in item["inputs"] if figure["field"] == field), None
                    )
                    for item in (ratio, compared)
                    if item
                    for field in item["needs"]
                }
                waiting = [f for item in shown for f in item["inputs"] if not f["accepted"]]
                if waiting and ratio["value"] is not None:
                    if st.button(
                        t("accept_figures", count=len(waiting)),
                        type="primary",
                        key="accept_ratio",
                    ):
                        try:
                            for figure in waiting:
                                api.accept(figure["value_id"])
                            st.rerun()
                        except ApiError as error:
                            st.error(str(error))
                elif ratio["value"] is not None:
                    st.success(t("ratio_accepted"))
                with st.expander(t("terms_explained")):
                    show_formula(ratio)

        if statements and st.toggle(t("change_figure"), key="change_figure", value=not calculable):
            accepted = sum(1 for figure in figures.values() if figure and figure["accepted"])
            st.caption(t("figures_accepted", accepted=accepted, total=len(figures)))
            figure_period, field = st.radio(
                t("figure"),
                list(figures),
                format_func=lambda key: figure_option(key, figures[key], ratio),
                key=f"figure_{period}_{ratio['ratio']}",
            )
            review_figure(field, figures[figure_period, field], figure_period, statements)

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
            newest = split_ratios([r for r in ratios if r["period_end"] == latest])[0]
            verified = sum(1 for r in newest if r["accepted"])
            st.caption(t("report.verified", verified=verified, total=len(newest)))
            earlier = period_before(latest, sorted({r["period_end"] for r in ratios}))
            to_accept = {
                r["ratio"]
                for r in ratios
                if r["period_end"] == earlier and r["value"] is not None and not r["accepted"]
            }
            names = [
                word(language, "ratio", r["ratio"])
                for r in newest
                if r["accepted"] and r["ratio"] in to_accept
            ]
            if names:
                st.warning(
                    t(
                        "report.accept_before",
                        year=earlier[:4],
                        count=len(names),
                        names=", ".join(names),
                    )
                )
        summary_key, llm_key = f"summary_{document_id}", f"summary_llm_{document_id}"
        draft_key, work_key = f"summary_draft_{document_id}", (SUMMARY, document_id)
        failure_key = f"summary_failure_{document_id}"  # kept on the screen until asked again
        accepted_now = {value["id"]: value["value"] for value in real if value["accepted"]}
        if work := workshop().take(work_key):
            before, used = work.about
            if work.error:
                st.session_state[failure_key] = work.error
            elif not work.result["text"]:
                problems = "; ".join(work.result["problems"])
                st.session_state[failure_key] = t("report.summary_refused", problems=problems)
            else:
                st.toast(t("report.summary_ready"))
                text_now = st.session_state.get(summary_key) or ""
                if text_now == before or not text_now:
                    st.session_state[summary_key] = work.result["text"]
                else:  # the analyst wrote something meanwhile: it is not replaced
                    st.session_state[draft_key] = work.result["text"]
                st.session_state[llm_key] = (work.result["text"], work.result["model"], used)
        if workshop().running(work_key):
            follow_work(work_key)
        elif st.button(t("report.write_summary"), key="write_summary"):
            st.session_state.pop(failure_key, None)
            workshop().start(
                work_key,
                lambda follow: api.summary(document_id, language),
                (st.session_state.get(summary_key) or "", accepted_now),
            )
            st.rerun()
        if failure_key in st.session_state:
            st.warning(st.session_state[failure_key])
        if draft_key in st.session_state:
            st.info(t("report.other_draft", draft=st.session_state[draft_key]))
            take, drop = st.columns(2)
            if take.button(t("report.use_draft"), key="use_draft"):
                st.session_state[summary_key] = st.session_state.pop(draft_key)
                st.rerun()
            if drop.button(t("report.keep_mine"), key="keep_mine"):
                del st.session_state[draft_key]
                st.rerun()
        summary = st.text_area(t("report.summary_text"), key=summary_key, height=200)
        written, model, used = st.session_state.get(llm_key, (None, None, None))
        by_llm = bool(summary) and summary == written
        if by_llm and used != accepted_now:
            st.warning(t("report.figures_changed"))
        if st.button(t("report.create"), type="primary", key="create_report"):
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
    work_key = (QUESTION, document_id)
    typed = st.chat_input(t("questions.ask"), key="question", max_chars=500)
    if question := (typed or chosen_example):

        def answer(follow, question=question):
            return api.ask(document_id, question, language, notes_only, follow)

        if workshop().start(work_key, answer, question):
            st.session_state.pop(page_key, None)
        else:
            st.warning(t("questions.one_at_a_time"))
    if work := workshop().take(work_key):
        found = {"error": work.error} if work.error else work.result
        history.insert(0, {"question": work.about, **found})
    if work := workshop().running(work_key):
        st.chat_message("user").write(work.about)
        follow_work(work_key)
    for index, item in enumerate(history):  # the latest first
        number = len(history) - index
        st.chat_message("user").write(item["question"])
        with st.chat_message("assistant"):
            if "error" in item:
                st.error(item["error"])
                continue
            if item["checked"]:
                st.write(item["text"])
            else:
                st.warning(item["text"])
            if not item["notes_searchable"]:
                st.warning(t("questions.no_notes"))
            if item["not_verified"]:
                st.caption(t("questions.not_verified"))
            for page, row, cell in printed_in(item["text"], item["pages"], statements):
                name = row[0]["text"] or row[0].get("added_label") or ""
                place, words = (page, row, cell), f"{name} : {cell['text']}"
                st.html(printed_line(place, "", name, words, page["number"]))
            for cited in item["pages"] if item["checked"] else []:
                if place := printed_table(document_id, cited, item["text"]):
                    image = Image.open(BytesIO(page_png(document_id, cited))).convert("RGB")
                    st.image(
                        design.cut_table(image, place, SCALE),
                        caption=t("questions.extract", number=cited),
                    )
            for cited in item["pages"]:
                if st.button(t("questions.page", number=cited), key=f"cited_{number}_{cited}"):
                    st.session_state[page_key] = (number, cited)
            opened, cited = st.session_state.get(page_key, (None, None))
            if opened == number:
                show_page(document_id, cited)

# --- The company over the years, from all its documents ------------------------------------------
with company_tab:
    if document["company_id"] is None:
        st.info(t("company.unknown"))
    else:
        over_years = api.company(document["company_id"])
        trends = over_years["trends"]
        years = [point["period_end"][:4] for point in trends[0]["points"]] if trends else []
        if len(years) < 2:
            st.info(t("company.no_trend"))
        else:
            st.caption(t("company.explained", first=years[0], last=years[-1]))
            st.html(design.trends_html(trend_lines(trends, language)))
        st.subheader(t("company.documents", count=len(over_years["documents"])))
        for item in over_years["documents"]:
            name_side, open_side = st.columns([5, 1], vertical_alignment="center")
            kind = word(language, "doc_kind", item["kind"]) if item["kind"] else ""
            shown = [day(item["period_end"]) or t("period_not_found"), kind]
            if item["left_out"]:
                reasons = ", ".join(word(language, "left_out", why) for why in item["left_out"])
                shown.append(t("company.left_out", reasons=reasons))
            name_side.write(" · ".join(part for part in shown if part))
            if item["id"] != document_id and open_side.button(
                t("company.open"), key=f"open_{item['id']}"
            ):
                st.session_state.opened = item["id"]
                st.rerun()
