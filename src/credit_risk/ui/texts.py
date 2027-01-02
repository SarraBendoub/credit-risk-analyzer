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
            "Removes the document and everything read from it: pages, values and "
            "corrections. The PDF on your computer is not touched."
        ),
        "delete": "Delete it",
        # The screen
        "choose_document": "Change document",
        "subtitle": "{period} · {accepted} of {total} figures accepted",
        "working": "{doing}… {seconds} s",
        "working_on_both": (
            "The LLM is also working on something else for this document: one waits for the other."
        ),
        "api_unreachable": (
            "The API does not answer: it is starting, or it is not started. This page opens by "
            "itself when it is ready."
        ),
        "to_look_at": "To look at",
        "improving": "Improving",
        "read_toggle": "Show the raw reading of each page (advanced)",
        "point_at_a_row": "Point at a row: its amounts are highlighted on the PDF page.",
        "corrected_from": "Read from the PDF: {printed}",
        "cut_from_the_pdf": (
            "These lines are cut out of the PDF. Those above the bar are divided by those below."
        ),
        "accept_figures": "Accept these figures ({count})",
        "ratio_accepted": "The figures of this ratio are accepted.",
        "terms_explained": "What each term means",
        "change_figure": "Check or change a figure of this ratio",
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
        "missing": "Required fields missing",
        "missing_required": (
            "Not found automatically: {fields}. Look for them in the PDF: the ratios that use "
            "them are not calculated."
        ),
        # Tabs
        "tab.document": "Document",
        "tab.read": "1 · Read by Docling",
        "tab.verify": "Verify",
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
            "Dotted underline: amount read, but no ratio or check needs it · Green underline: "
            "corrected by you · Italic: name added to a row printed without one."
        ),
        "edit.toggle": "Correct the table",
        "edit.explained": (
            "Double-click a cell to correct its text, as printed in the PDF. The text read "
            "from the PDF is kept, and the corrected figures wait to be accepted."
        ),
        "edit.count": "{count} cell(s) changed, not saved yet.",
        "edit.save": "Save the corrections",
        "accept_page": "Accept the {count} figure(s) of this page",
        "page_accepted": "The {count} figures of this page are accepted.",
        "report.corrected": "* Corrected by the analyst: the automatic reading was different.",
        "no_table": "No table was found on this page.",
        # Ratios tab
        "tab.ratios": "Ratios",
        "not_calculable": "not calculable",
        "formula": "Formula",
        "calculation": "Calculation",
        "closest_line": "closest line: {line}",
        "already_in": "no separate line: normally included in « {line} »",
        "counted_as_zero": "no line found: counted as 0",
        "column.term": "Term of the formula",
        "column.table_line": "Line in the tables",
        "column.statement": "Statement",
        "column.used_amount": "Amount used (TND)",
        "missing_figures": "not found in the statement tables: {fields}",
        "division_by_zero": "its divisor is zero",
        "no_financial_expenses": "no net financial expenses in the income statement",
        "ratios_show_others": "A figure is in a table but was missed: show the other ratios too",
        "ratios_left_out": "Not calculable from the statement tables ({count})",
        "ratios_left_out_explained": (
            "Ratios use the figures of the statement tables only, not those of the notes."
        ),
        "negative_divisor": (
            "Its divisor is negative: the sign of this ratio says the opposite of what it seems "
            "(a loss over negative equity gives a positive return)."
        ),
        "column.figure": "Figure",
        "column.amount": "Amount as printed",
        "column.on_page": "Page",
        "no_ratio": "No real figure was found in this document: no ratio can be calculated.",
        "figure": "Figure",
        "cell_clicked": "Cell selected: {text}",
        "use_cell": "Take this cell as {label}",
        "accept_line": "Accept this line",
        "line_accepted": "Line accepted.",
        "refuse_line": "Refuse and choose another line",
        "choose_other_line": "Click the right cell in the table to take it as {label}.",
        "figure_not_found": "Not found by the pipeline: click its cell in the table.",
        "column.accepted": "Accepted",
        "ratios_accepted": "{accepted} of {total} calculable ratios fully accepted",
        "ratio": "Ratio",
        "figures_accepted": "{accepted} of {total} figures accepted",
        "figure_explained": (
            "Highlighted, the line proposed for this figure. If it is wrong, click the right cell."
        ),
        # Report
        "tab.questions": "Questions",
        "questions.explained": (
            "Ask about this document: the local LLM answers from its figures, ratios and notes, "
            "and cites the page. Write a full question each time: it does not remember the "
            "ones before. It can be wrong: check the page. It never decides on a loan."
        ),
        "questions.where": "Search in",
        "questions.where.all": "Whole document",
        "questions.where.notes": "Notes only",
        "questions.ask": "Your question on this document",
        "questions.step.None": "The local LLM is starting",
        "questions.step.choosing": "The local LLM is choosing where to look",
        "questions.step.get_values": "Looking for the figures",
        "questions.step.get_ratios": "Looking for the ratios",
        "questions.step.search_notes": "Searching the notes",
        "questions.step.writing": "The local LLM is writing the answer",
        "questions.step.again": "The answer was refused by the checks: writing another one",
        "questions.one_at_a_time": "Wait for the answer to the question before.",
        "questions.not_verified": "⚠ Uses figures you have not accepted yet.",
        "questions.no_notes": (
            "The notes of this document are not indexed: the agent cannot search them. Delete the "
            "document and upload it again to index them (accepted figures are lost)."
        ),
        "questions.page": "See page {number}",
        "questions.extract": (
            "From page {number} of the PDF. Check the row and the column of the amount."
        ),
        "questions.example.revenue": "What is the revenue for {year}?",
        "questions.example.equity": "What is the return on equity in {year}?",
        "questions.example.guarantees": "What guarantees did the company give to its lenders?",
        "questions.example.related_parties": "What are the transactions with related parties?",
        "monitoring.open": "Monitoring",
        "monitoring.back": "Back to the documents",
        "monitoring.title": "Monitoring",
        "monitoring.explained": (
            "Is the system still working well? Measured on every document processed."
        ),
        "monitoring.failures": "Failed documents",
        "monitoring.failures.detail": "{part} of {whole} documents",
        "monitoring.per_page": "Time per page",
        "monitoring.per_page.detail": "median of {whole} documents",
        "rules.title": "Calculations of this page to compare with the PDF: {count}",
        "rules.explained": "A figure may be misread or on the wrong line, or the PDF itself may "
        "hold the difference. If the figures are those of the PDF, you can accept them.",
        "rules.amounts": "{left} ≠ {right} (difference: {gap})",
        "rules.figures": "Figures used",
        "rules.page": "p. {number}",
        "monitoring.checks": "Failed checks",
        "monitoring.checks.detail": "{part} of {whole} accounting checks",
        "monitoring.corrections": "Corrected figures",
        "monitoring.corrections.detail": "{part} of {whole} figures the analyst accepted",
        "monitoring.without_llm": "Read without the LLM",
        "monitoring.without_llm.detail": "of {whole} documents: it did not answer",
        "monitoring.steps": "Steps of the processing",
        "monitoring.llm": "Calls of the local LLM",
        "monitoring.step": "Step",
        "monitoring.call": "Call",
        "monitoring.median": "Median",
        "monitoring.longest": "Longest",
        "monitoring.runs": "Count",
        "monitoring.failed": "Failed",
        "monitoring.no_mlflow": (
            "MLflow does not answer: the times of the LLM calls are kept there."
        ),
        "monitoring.no_call": "No call yet.",
        "monitoring.documents": "Documents",
        "monitoring.documents_explained": (
            "The latest processed first. A document whose checks fail or whose figures are "
            "corrected is a good one to add to the evaluation."
        ),
        "monitoring.processed": "Processed",
        "monitoring.pages": "Pages",
        "monitoring.scanned": "Scanned",
        "monitoring.time": "Time",
        "monitoring.time_per_page": "Per page",
        "monitoring.checks_failed": "Failed checks",
        "monitoring.corrected": "Corrected / accepted",
        "monitoring.problem": "Problem",
        "tab.company": "Company",
        "company.unknown": "The name of the company was not found in this document.",
        "company.no_trend": (
            "No trend yet: it takes the annual statements of this company, not consolidated, "
            "over at least two years."
        ),
        "company.explained": (
            "Ratios from {first} to {last}, from every annual statement of this company. Dark: "
            "figures accepted. Light and dashed: figures read, not accepted yet."
        ),
        "company.documents": "Documents of this company ({count})",
        "company.left_out": "not in the charts ({reasons})",
        "company.open": "Open",
        "tab.report": "Report",
        "report.title": "Financial analysis report",
        "report.company": "Company: {value}",
        "report.period": "Period end: {value} · previous period: {previous}",
        "report.unit": "Unit of the statements: {value}",
        "report.purpose": (
            "This report describes the company's figures and explains them. It does not "
            "recommend approving or rejecting a loan: the credit committee decides."
        ),
        "report.summary": "Summary",
        "report.summary_by.llm": "Written by the local LLM from the accepted figures.",
        "report.summary_by.analyst": "Written or edited by the analyst.",
        "report.no_summary": "No summary.",
        "report.alerts": "Alerts",
        "report.no_alert": "No alert.",
        "report.not_compared": (
            "Comparison not possible: the {year} figures are not accepted. Ratios concerned: "
            "{names}."
        ),
        "report.accept_before": (
            "The report cannot compare with {year}: figures of {count} ratios are not accepted "
            "for that year. Accept them in the Ratios tab: {names}."
        ),
        "report.alert.negative_equity": "{subject} is negative.",
        "report.alert.net_loss": "{subject} is a loss.",
        "report.alert.negative_divisor": (
            "{subject}: its divisor is negative, so its sign says the opposite of what it seems."
        ),
        "report.alert.strong_rise": (
            "{subject}: strong rise, from {previous} ({before}) to {value} ({year})."
        ),
        "report.alert.strong_fall": (
            "{subject}: strong fall, from {previous} ({before}) to {value} ({year})."
        ),
        "report.better": "{said} The position improves.",
        "report.worse": "{said} The position weakens.",
        "report.amount_in": "{amount} in {year}",
        "report.strong_change": (
            "A change is called strong when a ratio moves by more than {share} % of its previous "
            "value."
        ),
        "report.figures": "Key figures",
        "report.figure": "Figure",
        "report.in_dinars": "Amounts in dinars, as accepted by the analyst.",
        "report.ratios": "Ratios",
        "report.change": "Change",
        "report.not_verified": "Not verified by the analyst (figures not accepted): {names}",
        "report.not_calculable": "Not calculable (figure not in the statement tables): {names}",
        "report.accepted_only": (
            "Only the figures the analyst accepted are used. Ratios are calculated by code; "
            "the summary's numbers are put in by code, never written by the LLM."
        ),
        "report.explained": (
            "The report uses the accepted figures only. Write the summary with the local LLM, "
            "edit it if needed, then create the PDF."
        ),
        "report.out_of_scope": (
            "No report for this document: {warnings}. Version 1 analyses the annual statements "
            "of one company outside the financial sector."
        ),
        "report.no_figure": "No accepted figure yet: accept figures in the Ratios tab first.",
        "report.verified": "{verified} of {total} ratios with all their figures accepted.",
        "report.write_summary": "Write the summary with the LLM",
        "report.writing": (
            "The local LLM is writing the summary, usually 1 to 3 minutes: you can keep working"
        ),
        "report.summary_ready": "The summary is ready.",
        "report.other_draft": (
            "The LLM's summary is ready. You wrote your own meanwhile, so it was not replaced:\n\n"
            "{draft}"
        ),
        "report.use_draft": "Use this text",
        "report.keep_mine": "Keep mine",
        "report.figures_changed": (
            "The accepted figures changed since this summary was asked for: write it again."
        ),
        "report.summary_refused": (
            "The LLM's drafts were refused ({problems}): write the summary yourself."
        ),
        "report.summary_text": "Summary (you can edit it)",
        "report.create": "Create the PDF report",
        "report.created": "Report {id} created.",
        "report.download": "Download the report",
        "report.previous_reports": "Reports already created",
        "report.option": "Report {id} · {created}",
    },
    FRENCH: {
        # Sidebar
        "language": "Langue",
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
        # L'écran
        "choose_document": "Changer de document",
        "subtitle": "{period} · {accepted} chiffres acceptés sur {total}",
        "working": "{doing}… {seconds} s",
        "working_on_both": (
            "Le LLM travaille aussi sur autre chose pour ce document : l'un attend l'autre."
        ),
        "api_unreachable": (
            "L'API ne répond pas : elle démarre, ou elle n'est pas lancée. Cette page s'ouvre "
            "toute seule quand elle est prête."
        ),
        "to_look_at": "À regarder",
        "improving": "En amélioration",
        "read_toggle": "Montrer la lecture brute de chaque page (avancé)",
        "point_at_a_row": (
            "Passez la souris sur une ligne : ses montants sont surlignés dans la page du PDF."
        ),
        "corrected_from": "Lu dans le PDF : {printed}",
        "cut_from_the_pdf": (
            "Ces lignes sont découpées dans le PDF. Celles du haut sont divisées par celles du bas."
        ),
        "accept_figures": "Accepter ces chiffres ({count})",
        "ratio_accepted": "Les chiffres de ce ratio sont acceptés.",
        "terms_explained": "Que veut dire chaque terme ?",
        "change_figure": "Vérifier ou changer un chiffre de ce ratio",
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
        "missing": "Champs obligatoires manquants",
        "missing_required": (
            "Non trouvés automatiquement : {fields}. Cherchez-les dans le PDF : les ratios qui "
            "les utilisent ne sont pas calculés."
        ),
        # Tabs
        "tab.document": "Document",
        "tab.read": "1 · Lu par Docling",
        "tab.verify": "Vérifier",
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
            "Souligné en pointillés : montant lu, mais aucun ratio ou contrôle n'en a besoin · "
            "Souligné en vert : corrigé par vous · Italique : nom ajouté à une ligne imprimée "
            "sans libellé."
        ),
        "edit.toggle": "Corriger le tableau",
        "edit.explained": (
            "Double-cliquez sur une cellule pour corriger son texte, comme imprimé dans le PDF. "
            "Le texte lu dans le PDF est gardé, et les chiffres corrigés restent à accepter."
        ),
        "edit.count": "{count} cellule(s) modifiée(s), pas encore enregistrée(s).",
        "edit.save": "Enregistrer les corrections",
        "accept_page": "Valider les {count} chiffre(s) de cette page",
        "page_accepted": "Les {count} chiffres de cette page sont validés.",
        "report.corrected": "* Corrigé par l'analyste : la lecture automatique était différente.",
        "no_table": "Aucun tableau n'a été trouvé sur cette page.",
        # Ratios tab
        "tab.ratios": "Ratios",
        "not_calculable": "non calculable",
        "formula": "Formule",
        "calculation": "Calcul",
        "closest_line": "ligne la plus proche : {line}",
        "already_in": "pas de ligne séparée : normalement compris dans « {line} »",
        "counted_as_zero": "aucune ligne trouvée : compté 0",
        "column.term": "Terme de la formule",
        "column.table_line": "Ligne dans les tableaux",
        "column.statement": "État financier",
        "column.used_amount": "Montant utilisé (TND)",
        "missing_figures": "non trouvé dans les tableaux des états financiers : {fields}",
        "division_by_zero": "son diviseur est nul",
        "no_financial_expenses": "pas de charges financières nettes dans l'état de résultat",
        "ratios_show_others": (
            "Un chiffre est dans un tableau mais n'a pas été lu : montrer aussi les autres ratios"
        ),
        "ratios_left_out": "Non calculables à partir des tableaux ({count})",
        "ratios_left_out_explained": (
            "Les ratios utilisent seulement les chiffres des tableaux des états financiers, pas "
            "ceux des notes."
        ),
        "negative_divisor": (
            "Son diviseur est négatif : le signe de ce ratio dit l'inverse de ce qu'il semble "
            "(une perte sur des capitaux propres négatifs donne une rentabilité positive)."
        ),
        "column.figure": "Chiffre",
        "column.amount": "Montant tel qu'imprimé",
        "column.on_page": "Page",
        "no_ratio": (
            "Aucun chiffre réel n'a été trouvé dans ce document : aucun ratio ne peut être calculé."
        ),
        "figure": "Chiffre",
        "cell_clicked": "Cellule sélectionnée : {text}",
        "use_cell": "Prendre cette cellule comme {label}",
        "accept_line": "Accepter cette ligne",
        "line_accepted": "Ligne acceptée.",
        "refuse_line": "Refuser et choisir une autre ligne",
        "choose_other_line": (
            "Cliquez sur la bonne cellule du tableau pour la prendre comme {label}."
        ),
        "figure_not_found": "Non trouvé par le pipeline : cliquez sur sa cellule dans le tableau.",
        "column.accepted": "Accepté",
        "ratios_accepted": "{accepted} ratios calculables acceptés sur {total}",
        "ratio": "Ratio",
        "figures_accepted": "{accepted} chiffres acceptés sur {total}",
        "figure_explained": (
            "Surlignée, la ligne proposée pour ce chiffre. Si elle est fausse, cliquez sur la bonne"
            " cellule."
        ),
        # Rapport
        "tab.questions": "Questions",
        "questions.explained": (
            "Posez une question sur ce document : le LLM local répond à partir des chiffres, des "
            "ratios et des notes, et cite la page. Écrivez une question complète à chaque fois : "
            "il ne se souvient pas des précédentes. Il peut se tromper : vérifiez la page. Il ne "
            "décide jamais d'un crédit."
        ),
        "questions.where": "Chercher dans",
        "questions.where.all": "Tout le document",
        "questions.where.notes": "Notes seulement",
        "questions.ask": "Votre question sur ce document",
        "questions.step.None": "Le LLM local démarre",
        "questions.step.choosing": "Le LLM local choisit où chercher",
        "questions.step.get_values": "Recherche des chiffres",
        "questions.step.get_ratios": "Recherche des ratios",
        "questions.step.search_notes": "Recherche dans les notes",
        "questions.step.writing": "Le LLM local écrit la réponse",
        "questions.step.again": "Réponse refusée par les contrôles : il en écrit une autre",
        "questions.one_at_a_time": "Attendez la réponse à la question précédente.",
        "questions.not_verified": "⚠ Utilise des chiffres que vous n'avez pas encore acceptés.",
        "questions.no_notes": (
            "Les notes de ce document ne sont pas indexées : l'agent ne peut pas y chercher. "
            "Supprimez le document et déposez-le à nouveau pour les indexer (les chiffres "
            "acceptés sont perdus)."
        ),
        "questions.page": "Voir la page {number}",
        "questions.extract": (
            "Extrait de la page {number} du PDF. Vérifiez la ligne et la colonne du montant."
        ),
        "questions.example.revenue": "Quel est le chiffre d'affaires de {year} ?",
        "questions.example.equity": "Quelle est la rentabilité des capitaux propres en {year} ?",
        "questions.example.guarantees": (
            "Quelles garanties la société a-t-elle données à ses prêteurs ?"
        ),
        "questions.example.related_parties": "Quelles sont les opérations avec les parties liées ?",
        "monitoring.open": "Suivi du système",
        "monitoring.back": "Retour aux documents",
        "monitoring.title": "Suivi du système",
        "monitoring.explained": (
            "Le système fonctionne-t-il toujours bien ? Mesuré sur tous les documents traités."
        ),
        "monitoring.failures": "Documents en échec",
        "monitoring.failures.detail": "{part} documents sur {whole}",
        "monitoring.per_page": "Temps par page",
        "monitoring.per_page.detail": "médiane de {whole} documents",
        "rules.title": "Calculs de cette page à comparer avec le PDF : {count}",
        "rules.explained": "Un chiffre peut être mal lu ou sur la mauvaise ligne, ou l'écart peut "
        "venir du PDF lui-même. Si les chiffres sont ceux du PDF, vous pouvez les accepter.",
        "rules.amounts": "{left} ≠ {right} (écart : {gap})",
        "rules.figures": "Chiffres utilisés",
        "rules.page": "p. {number}",
        "monitoring.checks": "Contrôles en échec",
        "monitoring.checks.detail": "{part} contrôles comptables sur {whole}",
        "monitoring.corrections": "Chiffres corrigés",
        "monitoring.corrections.detail": "{part} sur {whole} chiffres acceptés par l'analyste",
        "monitoring.without_llm": "Lus sans le LLM",
        "monitoring.without_llm.detail": "sur {whole} documents : il ne répondait pas",
        "monitoring.steps": "Étapes du traitement",
        "monitoring.llm": "Appels du LLM local",
        "monitoring.step": "Étape",
        "monitoring.call": "Appel",
        "monitoring.median": "Médiane",
        "monitoring.longest": "Le plus long",
        "monitoring.runs": "Nombre",
        "monitoring.failed": "Échecs",
        "monitoring.no_mlflow": (
            "MLflow ne répond pas : c'est lui qui garde les temps des appels du LLM."
        ),
        "monitoring.no_call": "Aucun appel pour l'instant.",
        "monitoring.documents": "Documents",
        "monitoring.documents_explained": (
            "Le dernier traité en premier. Un document dont des contrôles échouent ou dont des "
            "chiffres sont corrigés est un bon candidat pour l'évaluation."
        ),
        "monitoring.processed": "Traité le",
        "monitoring.pages": "Pages",
        "monitoring.scanned": "Scannées",
        "monitoring.time": "Temps",
        "monitoring.time_per_page": "Par page",
        "monitoring.checks_failed": "Contrôles en échec",
        "monitoring.corrected": "Corrigés / acceptés",
        "monitoring.problem": "Problème",
        "tab.company": "Société",
        "company.unknown": "Le nom de la société n'a pas été trouvé dans ce document.",
        "company.no_trend": (
            "Pas encore d'évolution : il faut les états annuels individuels de cette société, "
            "sur au moins deux ans."
        ),
        "company.explained": (
            "Ratios de {first} à {last}, d'après tous les états annuels de cette société. Foncé : "
            "chiffres acceptés. Clair en pointillés : chiffres lus, pas encore acceptés."
        ),
        "company.documents": "Documents de cette société ({count})",
        "company.left_out": "pas dans les graphiques ({reasons})",
        "company.open": "Ouvrir",
        "tab.report": "Rapport",
        "report.title": "Rapport d'analyse financière",
        "report.company": "Société : {value}",
        "report.period": "Date d'arrêté : {value} · période précédente : {previous}",
        "report.unit": "Unité des états : {value}",
        "report.purpose": (
            "Ce rapport décrit les chiffres de la société et les explique. Il ne recommande pas "
            "d'accorder ou de refuser un crédit : le comité de crédit décide."
        ),
        "report.summary": "Résumé",
        "report.summary_by.llm": "Écrit par le LLM local à partir des chiffres acceptés.",
        "report.summary_by.analyst": "Écrit ou modifié par l'analyste.",
        "report.no_summary": "Pas de résumé.",
        "report.alerts": "Alertes",
        "report.no_alert": "Aucune alerte.",
        "report.not_compared": (
            "Comparaison impossible : chiffres de {year} non acceptés. Ratios concernés : {names}."
        ),
        "report.accept_before": (
            "Le rapport ne peut pas comparer avec {year} : les chiffres de {count} ratio(s) ne "
            "sont pas acceptés pour cette année. Acceptez-les dans l'onglet Ratios : {names}."
        ),
        "report.alert.negative_equity": "{subject} : négatif.",
        "report.alert.net_loss": "{subject} : perte.",
        "report.alert.negative_divisor": (
            "{subject} : son diviseur est négatif, son signe dit donc le contraire de ce qu'il "
            "semble."
        ),
        "report.alert.strong_rise": (
            "{subject} : forte hausse, de {previous} ({before}) à {value} ({year})."
        ),
        "report.alert.strong_fall": (
            "{subject} : forte baisse, de {previous} ({before}) à {value} ({year})."
        ),
        "report.better": "{said} La situation s'améliore.",
        "report.worse": "{said} La situation se dégrade.",
        "report.amount_in": "{amount} en {year}",
        "report.strong_change": (
            "Un changement est dit fort quand un ratio varie de plus de {share} % de sa valeur "
            "précédente."
        ),
        "report.figures": "Chiffres clés",
        "report.figure": "Chiffre",
        "report.in_dinars": "Montants en dinars, tels qu'acceptés par l'analyste.",
        "report.ratios": "Ratios",
        "report.change": "Évolution",
        "report.not_verified": "Non vérifiés par l'analyste (chiffres non acceptés) : {names}",
        "report.not_calculable": "Non calculables (chiffre absent des états financiers) : {names}",
        "report.accepted_only": (
            "Seuls les chiffres acceptés par l'analyste sont utilisés. Les ratios sont calculés "
            "par le code ; les nombres du résumé sont placés par le code, jamais écrits par le "
            "LLM."
        ),
        "report.explained": (
            "Le rapport utilise uniquement les chiffres acceptés. Faites écrire le résumé par le "
            "LLM local, modifiez-le si besoin, puis créez le PDF."
        ),
        "report.out_of_scope": (
            "Pas de rapport pour ce document : {warnings}. La version 1 analyse les états "
            "annuels d'une seule société hors secteur financier."
        ),
        "report.no_figure": (
            "Aucun chiffre accepté : acceptez d'abord des chiffres dans l'onglet Ratios."
        ),
        "report.verified": "{verified} ratios sur {total} avec tous leurs chiffres acceptés.",
        "report.write_summary": "Écrire le résumé avec le LLM",
        "report.writing": (
            "Le LLM local écrit le résumé, en général 1 à 3 minutes : vous pouvez continuer à "
            "travailler"
        ),
        "report.summary_ready": "Le résumé est prêt.",
        "report.other_draft": (
            "Le résumé du LLM est prêt. Vous avez écrit le vôtre entre-temps, il n'a donc pas été "
            "remplacé :\n\n{draft}"
        ),
        "report.use_draft": "Prendre ce texte",
        "report.keep_mine": "Garder le mien",
        "report.figures_changed": (
            "Les chiffres acceptés ont changé depuis la demande de ce résumé : faites-le réécrire."
        ),
        "report.summary_refused": (
            "Les propositions du LLM ont été refusées ({problems}) : écrivez le résumé vous-même."
        ),
        "report.summary_text": "Résumé (modifiable)",
        "report.create": "Créer le rapport PDF",
        "report.created": "Rapport {id} créé.",
        "report.download": "Télécharger le rapport",
        "report.previous_reports": "Rapports déjà créés",
        "report.option": "Rapport {id} · {created}",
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
        "step.index_notes": "Indexing the notes for the agent",
        "step.detect_statements": "Finding the statements",
        "step.read_note_tables": "Reading the wide tables of the notes (Docling)",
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
        # Where a value comes from
        "source.rule": "dictionary",
        "source.llm": "LLM",
        "source.analyst": "analyst",
        # Document status
        "status.queued": "queued",
        "status.processing": "processing",
        "status.awaiting_review": "awaiting review",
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
        "warning.notes_not_embedded": (
            "notes searched by their words only (embedding model unavailable)"
        ),
        # Required fields
        "rule.balance_sheet_balances": "Total assets = total equity and liabilities",
        "rule.assets_add_up": "Total assets = non-current assets + current assets",
        "rule.fixed_assets_add_up": (
            "Total fixed assets = intangible + tangible + financial assets (net)"
        ),
        "rule.current_assets_add_up": "Total current assets = the sum of its lines (net)",
        "rule.liabilities_add_up": "Total liabilities = non-current + current liabilities",
        "rule.equity_and_liabilities_add_up": (
            "Total equity and liabilities = equity + minority interests + liabilities"
        ),
        "rule.equity_includes_net_income": (
            "Total equity = equity before net income + net income of the year"
        ),
        "rule.operating_profit_adds_up": "Operating profit = operating income - operating expenses",
        "rule.gross_margin_adds_up": "Gross margin = revenue - cost of sales",
        "rule.operating_profit_by_function_adds_up": (
            "Operating profit = gross margin + other income - other operating costs"
        ),
        "rule.profit_after_tax_adds_up": (
            "Profit after tax = profit before tax - taxes and contributions"
        ),
        "rule.net_income_adds_up": (
            "Net income = profit after tax + extraordinary items - share of the minority interests"
        ),
        "rule.integrated_result_adds_up": (
            "Result of the integrated companies = profit before tax - taxes and contributions"
        ),
        "rule.group_net_income_adds_up": (
            "Net income of the group = integrated result + share of the associates - "
            "minority interests"
        ),
        "rule.net_income_matches_balance_sheet": (
            "Net income is the same in the income statement and in the balance sheet"
        ),
        "rule.cash_change_adds_up": "Change in cash = the sum of the cash flows",
        "rule.cash_change_matches_balances": (
            "Change in cash = cash at the end - cash at the beginning"
        ),
        "rule.number_in_source_text": "The amount is printed in the text of its page",
        "rule.unit_plausible": "Total assets have a plausible size in the unit of the document",
        "field.total_assets": "Total assets",
        "field.total_equity_and_liabilities": "Total equity and liabilities",
        "field.total_equity": "Total equity",
        "field.current_assets_total": "Total current assets",
        "field.current_liabilities_total": "Total current liabilities",
        "field.revenue": "Revenue",
        "field.net_income": "Net income",
        "field.operating_profit": "Operating profit",
        "field.cash": "Cash",
        "field.inventories": "Inventories",
        "field.non_current_assets_total": "Total non-current assets",
        "field.non_current_liabilities_total": "Total non-current liabilities",
        "field.long_term_borrowings": "Long-term borrowings",
        "field.other_non_current_financial_liabilities": "Other long-term financial debt",
        "field.bank_overdrafts_and_other_financial_liabilities": "Bank overdrafts",
        "field.other_current_financial_liabilities": "Other short-term financial debt",
        "field.depreciation_and_provisions": "Depreciation and provisions of the year",
        "field.net_financial_expenses": "Net financial expenses",
        "closest.long_term_borrowings": (
            "« Emprunts » or « Crédits », in the non-current liabilities"
        ),
        "closest.other_non_current_financial_liabilities": (
            "« Emprunts », in the non-current liabilities"
        ),
        "closest.bank_overdrafts_and_other_financial_liabilities": (
            "« Concours bancaires », in the current liabilities"
        ),
        "closest.other_current_financial_liabilities": (
            "« Concours bancaires et autres passifs financiers », in the current liabilities"
        ),
        "closest.depreciation_and_provisions": (
            "« Moins : amortissements », in the assets (the "
            "total of all years, not the charge of the year)"
        ),
        "closest.net_financial_expenses": (
            "« Intérêts payés » (cash flows) or « Produits financiers nets » (income statement)"
        ),
        # Ratios
        "derived.ebitda": "EBITDA",
        "derived.financial_debt": "Financial debt",
        "derived.net_debt": "Net financial debt",
        "derived.simplified_cash_earnings": "Simplified cash earnings",
        "llm_call.map_labels": "Name a row of a table",
        "llm_call.agent_answer": "Answer a question",
        "llm_call.write_summary": "Write a summary",
        "left_out.interim": "interim",
        "left_out.consolidated": "consolidated",
        "left_out.financial_sector": "financial sector",
        "family.liquidity": "Liquidity",
        "family.solvency": "Solvency and debt",
        "family.profitability": "Profitability",
        "ratio.current_ratio": "Current ratio",
        "meaning.current_ratio": "Can short-term assets cover the debts due within a year?",
        "ratio.quick_ratio": "Quick ratio",
        "meaning.quick_ratio": "Same question without counting stock, which may be slow to sell.",
        "ratio.cash_ratio": "Cash ratio",
        "meaning.cash_ratio": "Share of short-term debts that available cash could pay today.",
        "ratio.working_capital": "Working capital",
        "meaning.working_capital": (
            "Long-term money left after financing fixed assets, available for daily operations."
        ),
        "ratio.equity_ratio": "Equity ratio",
        "meaning.equity_ratio": (
            "Share of the company financed by its owners rather than by creditors."
        ),
        "ratio.gearing": "Gearing",
        "meaning.gearing": "Financial debt for each dinar of equity.",
        "ratio.net_debt_to_ebitda": "Net debt / EBITDA",
        "meaning.net_debt_to_ebitda": (
            "Years of operating cash earnings needed to repay net financial debt."
        ),
        "ratio.interest_coverage": "Interest coverage",
        "meaning.interest_coverage": "How many times operating profit covers the cost of debt.",
        "ratio.repayment_capacity": "Repayment capacity",
        "meaning.repayment_capacity": "Years of cash earnings needed to repay financial debt.",
        "ratio.ebitda_margin": "EBITDA margin",
        "meaning.ebitda_margin": "Cash earned by operations for each dinar of revenue.",
        "ratio.operating_margin": "Operating margin",
        "meaning.operating_margin": (
            "Operating profit for each dinar of revenue, after depreciation."
        ),
        "ratio.return_on_equity": "Return on equity (ROE)",
        "meaning.return_on_equity": "Profit earned for the owners on the money they invested.",
        "ratio.return_on_assets": "Return on assets (ROA)",
        "meaning.return_on_assets": "Profit earned on everything the company uses.",
    },
    FRENCH: {
        "step.check_file": "Vérification du fichier",
        "step.detect_pages": "Recherche des pages scannées",
        "step.read_digital_pages": "Lecture des pages numériques (Docling)",
        "step.read_scanned_pages": "Lecture des pages scannées (Docling et OCR)",
        "step.index_notes": "Indexation des notes pour l'agent",
        "step.detect_statements": "Recherche des états financiers",
        "step.read_note_tables": "Lecture des grands tableaux des notes (Docling)",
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
        "source.rule": "dictionnaire",
        "source.llm": "LLM",
        "source.analyst": "analyste",
        "status.queued": "en attente",
        "status.processing": "en cours de traitement",
        "status.awaiting_review": "à vérifier",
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
        "warning.notes_not_embedded": (
            "notes cherchées par leurs mots seulement (modèle d'embeddings indisponible)"
        ),
        "rule.balance_sheet_balances": "Total des actifs = total des capitaux propres et passifs",
        "rule.assets_add_up": "Total des actifs = actifs non courants + actifs courants",
        "rule.fixed_assets_add_up": (
            "Total des actifs immobilisés = incorporels + corporels + financiers (nets)"
        ),
        "rule.current_assets_add_up": "Total des actifs courants = somme de ses lignes (nettes)",
        "rule.liabilities_add_up": "Total des passifs = passifs non courants + passifs courants",
        "rule.equity_and_liabilities_add_up": (
            "Total des capitaux propres et passifs = capitaux propres + intérêts "
            "minoritaires + passifs"
        ),
        "rule.equity_includes_net_income": (
            "Total des capitaux propres = capitaux propres avant résultat + résultat de l'exercice"
        ),
        "rule.operating_profit_adds_up": (
            "Résultat d'exploitation = produits - charges d'exploitation"
        ),
        "rule.gross_margin_adds_up": "Marge brute = revenus - coût des ventes",
        "rule.operating_profit_by_function_adds_up": (
            "Résultat d'exploitation = marge brute + autres produits - autres charges "
            "d'exploitation"
        ),
        "rule.profit_after_tax_adds_up": (
            "Résultat après impôt = résultat avant impôt - impôts et contributions"
        ),
        "rule.net_income_adds_up": (
            "Résultat net = résultat après impôt + éléments extraordinaires - part des minoritaires"
        ),
        "rule.integrated_result_adds_up": (
            "Résultat des sociétés intégrées = résultat avant impôt - impôts et contributions"
        ),
        "rule.group_net_income_adds_up": (
            "Résultat net du groupe = résultat des sociétés intégrées + part des sociétés "
            "associées - part des minoritaires"
        ),
        "rule.net_income_matches_balance_sheet": (
            "Le résultat net est le même dans l'état de résultat et dans le bilan"
        ),
        "rule.cash_change_adds_up": "Variation de trésorerie = somme des flux de trésorerie",
        "rule.cash_change_matches_balances": (
            "Variation de trésorerie = trésorerie de fin - trésorerie de début"
        ),
        "rule.number_in_source_text": "Le montant est imprimé dans le texte de sa page",
        "rule.unit_plausible": (
            "Le total des actifs a une taille plausible dans l'unité du document"
        ),
        "field.total_assets": "Total des actifs",
        "field.total_equity_and_liabilities": "Total des capitaux propres et passifs",
        "field.total_equity": "Total des capitaux propres",
        "field.current_assets_total": "Total des actifs courants",
        "field.current_liabilities_total": "Total des passifs courants",
        "field.revenue": "Revenus (chiffre d'affaires)",
        "field.net_income": "Résultat net",
        "field.operating_profit": "Résultat d'exploitation",
        "field.cash": "Liquidités et équivalents",
        "field.inventories": "Stocks",
        "field.non_current_assets_total": "Total des actifs non courants",
        "field.non_current_liabilities_total": "Total des passifs non courants",
        "field.long_term_borrowings": "Emprunts à long terme",
        "field.other_non_current_financial_liabilities": "Autres dettes financières à long terme",
        "field.bank_overdrafts_and_other_financial_liabilities": "Concours bancaires (découverts)",
        "field.other_current_financial_liabilities": "Autres dettes financières à court terme",
        "field.depreciation_and_provisions": (
            "Dotations aux amortissements et provisions de l'année"
        ),
        "field.net_financial_expenses": "Charges financières nettes",
        "closest.long_term_borrowings": (
            "« Emprunts » ou « Crédits », dans les passifs non courants"
        ),
        "closest.other_non_current_financial_liabilities": (
            "« Emprunts », dans les passifs non courants"
        ),
        "closest.bank_overdrafts_and_other_financial_liabilities": (
            "« Concours bancaires », dans les passifs courants"
        ),
        "closest.other_current_financial_liabilities": (
            "« Concours bancaires et autres passifs financiers », dans les passifs courants"
        ),
        "closest.depreciation_and_provisions": (
            "« Moins : amortissements », à l'actif (le cumul "
            "de toutes les années, pas la charge de l'année)"
        ),
        "closest.net_financial_expenses": (
            "« Intérêts payés » (flux de trésorerie) ou "
            "« Produits financiers nets » (état de résultat)"
        ),
        # Ratios
        "derived.ebitda": "EBITDA (excédent brut d'exploitation)",
        "derived.financial_debt": "Dettes financières",
        "derived.net_debt": "Dette financière nette",
        "derived.simplified_cash_earnings": "Capacité d'autofinancement simplifiée",
        "llm_call.map_labels": "Nommer une ligne de tableau",
        "llm_call.agent_answer": "Répondre à une question",
        "llm_call.write_summary": "Écrire un résumé",
        "left_out.interim": "intermédiaire",
        "left_out.consolidated": "consolidé",
        "left_out.financial_sector": "secteur financier",
        "family.liquidity": "Liquidité",
        "family.solvency": "Solvabilité et endettement",
        "family.profitability": "Rentabilité",
        "ratio.current_ratio": "Liquidité générale",
        "meaning.current_ratio": (
            "Les actifs à court terme couvrent-ils les dettes à payer dans l'année ?"
        ),
        "ratio.quick_ratio": "Liquidité réduite",
        "meaning.quick_ratio": "Même question sans compter les stocks, parfois lents à vendre.",
        "ratio.cash_ratio": "Liquidité immédiate",
        "meaning.cash_ratio": (
            "Part des dettes à court terme que la trésorerie disponible pourrait payer aujourd'hui."
        ),
        "ratio.working_capital": "Fonds de roulement",
        "meaning.working_capital": (
            "Ressources à long terme restantes après le financement des immobilisations, "
            "disponibles pour l'activité courante."
        ),
        "ratio.equity_ratio": "Autonomie financière",
        "meaning.equity_ratio": (
            "Part de l'entreprise financée par ses propriétaires plutôt que par ses créanciers."
        ),
        "ratio.gearing": "Endettement (gearing)",
        "meaning.gearing": "Dettes financières pour chaque dinar de capitaux propres.",
        "ratio.net_debt_to_ebitda": "Dette nette / EBE",
        "meaning.net_debt_to_ebitda": (
            "Années d'excédent brut d'exploitation nécessaires pour rembourser la dette "
            "financière nette."
        ),
        "ratio.interest_coverage": "Couverture des frais financiers",
        "meaning.interest_coverage": (
            "Combien de fois le résultat d'exploitation couvre le coût de la dette."
        ),
        "ratio.repayment_capacity": "Capacité de remboursement",
        "meaning.repayment_capacity": (
            "Années de capacité d'autofinancement nécessaires pour rembourser les dettes "
            "financières."
        ),
        "ratio.ebitda_margin": "Marge d'EBE",
        "meaning.ebitda_margin": (
            "Excédent dégagé par l'exploitation pour chaque dinar de chiffre d'affaires."
        ),
        "ratio.operating_margin": "Marge opérationnelle",
        "meaning.operating_margin": (
            "Résultat d'exploitation pour chaque dinar de chiffre d'affaires, après amortissements."
        ),
        "ratio.return_on_equity": "Rentabilité des capitaux propres (ROE)",
        "meaning.return_on_equity": (
            "Bénéfice gagné pour les propriétaires sur l'argent qu'ils ont investi."
        ),
        "ratio.return_on_assets": "Rentabilité des actifs (ROA)",
        "meaning.return_on_assets": "Bénéfice gagné sur l'ensemble de ce que l'entreprise utilise.",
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
