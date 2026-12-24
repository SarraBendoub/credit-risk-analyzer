"""Every text of the review screen, in English and in French.

The screen picks a language; each text is looked up by its key. The words the pipeline
and the API send (page kinds, reasons a row gave no value, checks, warnings, statuses) are
identifiers, translated here too; one this module does not know is shown as it is.
"""

ENGLISH = "en"
FRENCH = "fr"
LANGUAGES = {ENGLISH: "English", FRENCH: "Français"}

TEXTS: dict[str, dict[str, str]] = {
    ENGLISH: {
        # Sidebar
        "language": "Language",
        "documents": "Documents",
        "upload": "Upload a financial statement (PDF)",
        "process": "Process this file",
        "uploaded": "Uploaded: processing has started.",
        "already_uploaded": "This file was already uploaded: document {id} is shown here.",
        "no_document": "No document yet: upload a statement to start.",
        "type": "Type",
        "group.digital": "Digital PDFs",
        "group.scanned": "Scanned documents",
        "no_document_in_group": "No document in this list yet.",
        "document": "Document",
        "document_option": "#{id} {company} · {period} · {status}",
        "company_not_found": "Company not found",
        "period_not_found": "period not found",
        "delete_title": "Delete this document",
        "delete_explained": (
            "Removes the document and everything read from it: pages, values, checks and "
            "corrections. The PDF on your computer is not touched."
        ),
        "delete": "Delete it",
        # Header and processing
        "scanned_notice": (
            "Scanned document: its pages were read by OCR. Compare each amount and the row it "
            "sits in with the page: OCR can misread a digit or shift a row."
        ),
        "warning": "Warning: {warning}",
        "follows_itself": (
            "This page follows the processing by itself. About 20 seconds to a minute for a "
            "digital PDF, a few minutes for a long scan."
        ),
        "waiting": "Waiting for the worker: {waiting}",
        "documents_before": "{count} document(s) before it",
        "next_in_line": "next in line",
        "starting": "Starting",
        "step": "Step {number} of {count}: {label}",
        "processing_failed": "Processing failed. The error is recorded in the job's steps.",
        "values": "Values",
        "flagged": "Flagged by the checks",
        "missing": "Required fields missing",
        # Tabs
        "tab.document": "Document",
        "tab.read": "1 · Read by Docling",
        "tab.processed": "2 · After processing",
        # Document tab
        "whole_pdf": "The whole PDF",
        "pdf_gone": "The PDF of this document is no longer stored.",
        "found": "What the pipeline found",
        "detail.company": "Company",
        "detail.period_end": "Period end",
        "detail.fiscal_year": "Fiscal year",
        "detail.unit": "Unit",
        "detail.kind": "Kind",
        "detail.pages": "Pages",
        "detail.status": "Status",
        "detail.uploaded": "Uploaded",
        "detail.warnings": "Warnings",
        "not_found": "not found",
        "none": "none",
        "pages_held": "What each page holds",
        "column.page": "Page",
        "column.holds": "Holds",
        "column.read": "Read",
        "column.tables": "Tables",
        "column.columns": "Columns of amounts",
        "statement_pages_only": "Statement pages only",
        # Read by Docling
        "read_explained": (
            "What Docling extracted from each page, before any processing: the tables cell by "
            "cell (one frame colour per column on the page) and the text."
        ),
        "no_page": "No page was read.",
        "page": "Page",
        "page_option": "Page {number} · {name} · {read} · {count} table(s)",
        "read.scanned": "scanned (OCR)",
        "read.digital": "digital",
        "scanned_page": "Scanned page: layout and tables found by Docling, text read by RapidOCR.",
        "digital_page": (
            "Digital page: layout and tables found by Docling, text from the PDF itself."
        ),
        "no_table_found": "No table found on this page.",
        "table_title": "**Table {index}** · {rows} rows × {columns} columns",
        "page_text": "Text read on the page",
        "no_text": "_No text._",
        "page_caption": "Page {number}",
        # After processing
        "no_statement": "No statement page was found in this document.",
        "statement_page": "Statement page",
        "statement_option": "Page {number} · {name}",
        "legend": (
            "Red: to verify, flagged by a check · Orange: amount the pipeline did not read · "
            "Other amounts: read, no problem found"
        ),
        "no_table": "No table was found on this page.",
        "click_amount": "Click an amount in the table: it is framed in blue on the page.",
        "not_read_cell": (
            "**{text}** was not read by the pipeline ({reason}). "
            "If a required field needs it, add it below with page {page}."
        ),
        "not_an_amount": '"{text}" is not an amount read by the pipeline.',
        "value_details": (
            "**{label}** · {period}{column} · read as **{raw}** · source: {source} · "
            "checks: {checks}"
        ),
        "other_column": ", {type} column",
        "compared": "({left} vs {right})",
        "correct_amount": "Correct amount, as printed",
        "reason": "Reason",
        "save_correction": "Save the correction",
        "give_amount_and_reason": "Give the amount and the reason.",
        "unreadable_amount": "This amount cannot be read: {error}",
        # Missing values and validation
        "missing_explained": (
            "Validation waits for these fields. Find each one in the PDF and add it with its page."
        ),
        "no_period": "The period of the document was not found, so values cannot be added.",
        "field": "Field",
        "amount_as_printed": "Amount, as printed",
        "default_reason": "Not found by the pipeline",
        "add_value": "Add the value",
        "browse_pages": "Browse the pages",
        "page_to_show": "Page to show",
        "validation": "Validation",
        "validation_explained": (
            "Validate once the flagged values are reviewed. Validated values are used for the "
            "ratios and the report, and can no longer change."
        ),
        "validate": "Validate the document",
        "validated": "Validated: these values are used for the ratios and the report.",
    },
    FRENCH: {
        # Sidebar
        "language": "Langue",
        "documents": "Documents",
        "upload": "Charger des états financiers (PDF)",
        "process": "Traiter ce fichier",
        "uploaded": "Fichier chargé : le traitement a commencé.",
        "already_uploaded": "Ce fichier a déjà été chargé : le document {id} est affiché ici.",
        "no_document": "Aucun document pour l'instant : chargez des états financiers.",
        "type": "Type",
        "group.digital": "PDF numériques",
        "group.scanned": "Documents scannés",
        "no_document_in_group": "Aucun document dans cette liste pour l'instant.",
        "document": "Document",
        "document_option": "#{id} {company} · {period} · {status}",
        "company_not_found": "Entreprise non trouvée",
        "period_not_found": "période non trouvée",
        "delete_title": "Supprimer ce document",
        "delete_explained": (
            "Supprime le document et tout ce qui en a été lu : pages, valeurs, contrôles et "
            "corrections. Le PDF sur votre ordinateur n'est pas touché."
        ),
        "delete": "Le supprimer",
        # Header and processing
        "scanned_notice": (
            "Document scanné : ses pages ont été lues par OCR. Comparez chaque montant et sa "
            "ligne avec la page : l'OCR peut mal lire un chiffre ou décaler une ligne."
        ),
        "warning": "Attention : {warning}",
        "follows_itself": (
            "Cette page suit le traitement d'elle-même. Environ 20 secondes à une minute pour "
            "un PDF numérique, quelques minutes pour un long scan."
        ),
        "waiting": "En attente du worker : {waiting}",
        "documents_before": "{count} document(s) avant lui",
        "next_in_line": "le prochain",
        "starting": "Démarrage",
        "step": "Étape {number} sur {count} : {label}",
        "processing_failed": (
            "Le traitement a échoué. L'erreur est enregistrée dans les étapes du traitement."
        ),
        "values": "Valeurs",
        "flagged": "Signalées par les contrôles",
        "missing": "Champs obligatoires manquants",
        # Tabs
        "tab.document": "Document",
        "tab.read": "1 · Lu par Docling",
        "tab.processed": "2 · Après traitement",
        # Document tab
        "whole_pdf": "Le PDF complet",
        "pdf_gone": "Le PDF de ce document n'est plus stocké.",
        "found": "Ce que le pipeline a trouvé",
        "detail.company": "Entreprise",
        "detail.period_end": "Date de clôture",
        "detail.fiscal_year": "Exercice",
        "detail.unit": "Unité",
        "detail.kind": "Type",
        "detail.pages": "Pages",
        "detail.status": "Statut",
        "detail.uploaded": "Chargé le",
        "detail.warnings": "Avertissements",
        "not_found": "non trouvé",
        "none": "aucun",
        "pages_held": "Contenu de chaque page",
        "column.page": "Page",
        "column.holds": "Contenu",
        "column.read": "Lecture",
        "column.tables": "Tableaux",
        "column.columns": "Colonnes de montants",
        "statement_pages_only": "Pages des états seulement",
        # Read by Docling
        "read_explained": (
            "Ce que Docling a extrait de chaque page, avant tout traitement : les tableaux "
            "cellule par cellule (une couleur de cadre par colonne sur la page) et le texte."
        ),
        "no_page": "Aucune page n'a été lue.",
        "page": "Page",
        "page_option": "Page {number} · {name} · {read} · {count} tableau(x)",
        "read.scanned": "scannée (OCR)",
        "read.digital": "numérique",
        "scanned_page": (
            "Page scannée : mise en page et tableaux trouvés par Docling, texte lu par RapidOCR."
        ),
        "digital_page": (
            "Page numérique : mise en page et tableaux trouvés par Docling, texte du PDF lui-même."
        ),
        "no_table_found": "Aucun tableau trouvé sur cette page.",
        "table_title": "**Tableau {index}** · {rows} lignes × {columns} colonnes",
        "page_text": "Texte lu sur la page",
        "no_text": "_Aucun texte._",
        "page_caption": "Page {number}",
        # After processing
        "no_statement": "Aucune page d'état financier n'a été trouvée dans ce document.",
        "statement_page": "Page d'état financier",
        "statement_option": "Page {number} · {name}",
        "legend": (
            "Rouge : à vérifier, signalé par un contrôle · Orange : montant non utilisé par le "
            "pipeline · Autres montants : lus, aucun problème trouvé"
        ),
        "no_table": "Aucun tableau n'a été trouvé sur cette page.",
        "click_amount": "Cliquez sur un montant du tableau : il est encadré en bleu sur la page.",
        "not_read_cell": (
            "**{text}** n'a pas été utilisé par le pipeline ({reason}). "
            "Si un champ obligatoire en a besoin, ajoutez-le ci-dessous avec la page {page}."
        ),
        "not_an_amount": "« {text} » n'est pas un montant lu par le pipeline.",
        "value_details": (
            "**{label}** · {period}{column} · lu comme **{raw}** · source : {source} · "
            "contrôles : {checks}"
        ),
        "other_column": ", colonne {type}",
        "compared": "({left} contre {right})",
        "correct_amount": "Montant correct, tel qu'imprimé",
        "reason": "Raison",
        "save_correction": "Enregistrer la correction",
        "give_amount_and_reason": "Indiquez le montant et la raison.",
        "unreadable_amount": "Ce montant ne peut pas être lu : {error}",
        # Missing values and validation
        "missing_explained": (
            "La validation attend ces champs. Trouvez chacun dans le PDF et ajoutez-le avec sa "
            "page."
        ),
        "no_period": (
            "La période du document n'a pas été trouvée : aucune valeur ne peut être ajoutée."
        ),
        "field": "Champ",
        "amount_as_printed": "Montant, tel qu'imprimé",
        "default_reason": "Non trouvé par le pipeline",
        "add_value": "Ajouter la valeur",
        "browse_pages": "Parcourir les pages",
        "page_to_show": "Page à afficher",
        "validation": "Validation",
        "validation_explained": (
            "Validez une fois les valeurs signalées vérifiées. Les valeurs validées servent aux "
            "ratios et au rapport, et ne peuvent plus changer."
        ),
        "validate": "Valider le document",
        "validated": "Validé : ces valeurs servent aux ratios et au rapport.",
    },
}

# Identifiers sent by the pipeline and the API, with their words in each language.
WORDS: dict[str, dict[str, str]] = {
    ENGLISH: {
        # Steps of the processing
        "step.check_file": "Checking the file",
        "step.detect_pages": "Finding the scanned pages",
        "step.read_digital_pages": "Reading the digital pages (Docling)",
        "step.read_scanned_pages": "Reading the scanned pages (Docling and OCR)",
        "step.detect_statements": "Finding the statements",
        "step.detect_metadata": "Reading the company, period and unit",
        "step.map_values": "Matching rows to fields (LLM for unknown labels)",
        "step.run_checks": "Running the checks",
        # What a page holds
        "kind.balance_sheet_assets": "Balance sheet - assets",
        "kind.balance_sheet_equity_liabilities": "Balance sheet - equity and liabilities",
        "kind.income_statement": "Income statement",
        "kind.cash_flow_statement": "Cash flow statement",
        "kind.notes": "Notes",
        "kind.other": "Other page",
        # Why a row gave no value
        "reason.unknown label": "unknown label",
        "reason.label in several sections": "label in several sections",
        "reason.no label": "no label",
        "reason.amount not readable": "amount not readable",
        "reason.field already found with another value": "field already found with another value",
        "reason.amount columns not found": "amount columns not found",
        # What the checks found about a value
        "check_status.failed": "to verify, flagged by a check",
        "check_status.passed": "no problem found by the checks",
        "check_status.unchecked": "no check could test it",
        "check_status.pending": "not checked yet",
        # Where a value comes from
        "source.rule": "dictionary",
        "source.llm": "LLM, confirmed by a check",
        "source.analyst": "analyst",
        # Document status
        "status.queued": "queued",
        "status.processing": "processing",
        "status.awaiting_review": "awaiting review",
        "status.validated": "validated",
        "status.failed": "failed",
        # Document kind
        "doc_kind.digital": "digital PDF",
        "doc_kind.scanned": "scanned",
        "doc_kind.mixed": "partly scanned",
        # Units
        "unit.dinar": "dinars",
        "unit.thousand_dinars": "thousands of dinars",
        "unit.million_dinars": "millions of dinars",
        # Columns of amounts
        "column_type.real": "real",
        "column_type.pro_forma": "pro forma",
        "column_type.adjustment": "adjustment",
        "column_type.variation": "variation",
        # Warnings on the document
        "warning.interim": "interim statements",
        "warning.consolidated": "consolidated statements",
        "warning.pro_forma": "pro forma statements",
        "warning.financial_sector": "company of the financial sector",
        "warning.draft": "draft",
        "warning.company_not_found": "company not found",
        "warning.period_not_found": "period not found",
        "warning.unit_not_found": "unit not found",
        "warning.unit_unclear": "pages disagree on the unit",
        "warning.columns_not_found": "columns of amounts not found",
        "warning.column_dates_repeated": "a column date is repeated",
        # Checks
        "check.number_in_source_text": "The amount is printed on its page",
        "check.unit_plausible": "Total assets are plausible in this unit",
        "check.balance_sheet_balances": "Total assets equal total equity and liabilities",
        "check.assets_add_up": "Total assets equal non-current plus current assets",
        "check.fixed_assets_add_up": (
            "Total fixed assets equal net intangible, tangible and financial assets"
        ),
        "check.current_assets_add_up": (
            "Total current assets equal the sum of the net current asset lines"
        ),
        "check.liabilities_add_up": (
            "Total liabilities equal non-current plus current liabilities"
        ),
        "check.equity_and_liabilities_add_up": (
            "Total equity and liabilities equal equity, minority interests and liabilities"
        ),
        "check.equity_includes_net_income": (
            "Equity equals equity before net income plus the net income of the year"
        ),
        "check.operating_profit_adds_up": (
            "Operating profit equals operating income minus operating expenses"
        ),
        "check.profit_after_tax_adds_up": (
            "Profit after tax equals profit before tax minus the tax and contributions"
        ),
        "check.net_income_adds_up": "Net income equals profit after tax plus extraordinary items",
        "check.net_income_matches_balance_sheet": (
            "Net income in the income statement equals the one in the balance sheet"
        ),
        "check.cash_change_adds_up": "Change in cash equals the sum of the three cash flows",
        "check.cash_change_matches_balances": (
            "Change in cash equals cash at the end minus cash at the beginning"
        ),
        # Required fields
        "field.total_assets": "Total assets",
        "field.total_equity_and_liabilities": "Total equity and liabilities",
        "field.total_equity": "Total equity",
        "field.current_assets_total": "Total current assets",
        "field.current_liabilities_total": "Total current liabilities",
        "field.revenue": "Revenue",
        "field.net_income": "Net income",
    },
    FRENCH: {
        "step.check_file": "Vérification du fichier",
        "step.detect_pages": "Recherche des pages scannées",
        "step.read_digital_pages": "Lecture des pages numériques (Docling)",
        "step.read_scanned_pages": "Lecture des pages scannées (Docling et OCR)",
        "step.detect_statements": "Recherche des états financiers",
        "step.detect_metadata": "Lecture de l'entreprise, de la période et de l'unité",
        "step.map_values": "Rattachement des lignes aux champs (LLM pour les libellés inconnus)",
        "step.run_checks": "Contrôles",
        "kind.balance_sheet_assets": "Bilan - actifs",
        "kind.balance_sheet_equity_liabilities": "Bilan - capitaux propres et passifs",
        "kind.income_statement": "État de résultat",
        "kind.cash_flow_statement": "État des flux de trésorerie",
        "kind.notes": "Notes",
        "kind.other": "Autre page",
        "reason.unknown label": "libellé inconnu",
        "reason.label in several sections": "libellé présent dans plusieurs sections",
        "reason.no label": "pas de libellé",
        "reason.amount not readable": "montant illisible",
        "reason.field already found with another value": (
            "champ déjà trouvé avec une autre valeur"
        ),
        "reason.amount columns not found": "colonnes de montants non trouvées",
        "check_status.failed": "à vérifier, signalé par un contrôle",
        "check_status.passed": "aucun problème trouvé par les contrôles",
        "check_status.unchecked": "aucun contrôle n'a pu le tester",
        "check_status.pending": "pas encore contrôlé",
        "source.rule": "dictionnaire",
        "source.llm": "LLM, confirmé par un contrôle",
        "source.analyst": "analyste",
        "status.queued": "en attente",
        "status.processing": "en cours de traitement",
        "status.awaiting_review": "à vérifier",
        "status.validated": "validé",
        "status.failed": "échec",
        "doc_kind.digital": "PDF numérique",
        "doc_kind.scanned": "scanné",
        "doc_kind.mixed": "en partie scanné",
        "unit.dinar": "dinars",
        "unit.thousand_dinars": "milliers de dinars",
        "unit.million_dinars": "millions de dinars",
        "column_type.real": "réel",
        "column_type.pro_forma": "pro forma",
        "column_type.adjustment": "ajustement",
        "column_type.variation": "variation",
        "warning.interim": "états intermédiaires",
        "warning.consolidated": "états consolidés",
        "warning.pro_forma": "états pro forma",
        "warning.financial_sector": "entreprise du secteur financier",
        "warning.draft": "projet (draft)",
        "warning.company_not_found": "entreprise non trouvée",
        "warning.period_not_found": "période non trouvée",
        "warning.unit_not_found": "unité non trouvée",
        "warning.unit_unclear": "les pages ne donnent pas la même unité",
        "warning.columns_not_found": "colonnes de montants non trouvées",
        "warning.column_dates_repeated": "une date de colonne est répétée",
        "check.number_in_source_text": "Le montant est imprimé sur sa page",
        "check.unit_plausible": "Le total des actifs est plausible dans cette unité",
        "check.balance_sheet_balances": (
            "Total des actifs = total des capitaux propres et passifs"
        ),
        "check.assets_add_up": "Total des actifs = actifs non courants + actifs courants",
        "check.fixed_assets_add_up": (
            "Total des immobilisations = incorporelles + corporelles + financières (nettes)"
        ),
        "check.current_assets_add_up": (
            "Total des actifs courants = somme des lignes nettes des actifs courants"
        ),
        "check.liabilities_add_up": "Total des passifs = passifs non courants + passifs courants",
        "check.equity_and_liabilities_add_up": (
            "Total capitaux propres et passifs = capitaux propres + minoritaires + passifs"
        ),
        "check.equity_includes_net_income": (
            "Capitaux propres = capitaux propres avant résultat + résultat net de l'exercice"
        ),
        "check.operating_profit_adds_up": (
            "Résultat d'exploitation = produits d'exploitation - charges d'exploitation"
        ),
        "check.profit_after_tax_adds_up": (
            "Résultat après impôt = résultat avant impôt - impôt et contributions"
        ),
        "check.net_income_adds_up": (
            "Résultat net = résultat après impôt + éléments extraordinaires"
        ),
        "check.net_income_matches_balance_sheet": (
            "Le résultat net de l'état de résultat = celui du bilan"
        ),
        "check.cash_change_adds_up": "Variation de trésorerie = somme des trois flux",
        "check.cash_change_matches_balances": (
            "Variation de trésorerie = trésorerie de fin - trésorerie de début"
        ),
        "field.total_assets": "Total des actifs",
        "field.total_equity_and_liabilities": "Total des capitaux propres et passifs",
        "field.total_equity": "Total des capitaux propres",
        "field.current_assets_total": "Total des actifs courants",
        "field.current_liabilities_total": "Total des passifs courants",
        "field.revenue": "Revenus (chiffre d'affaires)",
        "field.net_income": "Résultat net",
    },
}


def text(language: str, key: str, **values) -> str:
    """A text of the screen in the language, with its {placeholders} filled."""
    return TEXTS[language][key].format(**values)


def word(language: str, kind: str, identifier: str | None) -> str:
    """The words for an identifier sent by the pipeline ("status", "awaiting_review"); an
    identifier this module does not know is shown as it is, more readable."""
    if identifier is None:
        return ""
    found = WORDS[language].get(f"{kind}.{identifier}")
    return found if found is not None else identifier.replace("_", " ")
