# Evaluation

How each technical choice was measured. Every run is logged in MLflow with its settings, its scores and the version of its documents (tag `data_version`), so the comparisons can be opened side by side in the MLflow interface. The evaluation documents, the development/test split and the simulated scans are described in [architecture.md, section 9](architecture.md#9-quality-evaluation-and-monitoring).

| Choice | MLflow experiment | Script | Chosen |
|---|---|---|---|
| Engine that reads scanned pages | `ocr-engines` | `evaluation/compare_ocr_engines.py` | RapidOCR (through Docling) |
| LLM that maps unknown row labels | `label-mapping` | `evaluation/evaluate_llm_labels.py`, `evaluation/compare_label_models.py` | qwen3:4b ([decision 004](decisions/004-llm-proposes-checks-confirm.md)) |
| Pages whose tables Docling reads | `page-reading` | `evaluation/time_page_reading.py` | Statement pages only, classified from the text layer |
| LLM that writes the report summary | `report-summary` | `evaluation/evaluate_report_summary.py` | qwen3:4b ([decision 006](decisions/006-summary-with-placeholders.md)) |
| Answers of the agent | `agent-answers` | `evaluation/evaluate_agent.py` | qwen3:4b-instruct (see [Answers of the agent](#answers-of-the-agent)) |

The chosen run carries the MLflow tag `chosen` with its reason.

## Engine that reads scanned pages

**Question:** which engine reads the amounts of a scanned statement best, on the laptop the system runs on (6 GB GPU)?

**Pages:** the statements of SFBT and Telnet (4 pages each), the two documents that exist both as real scans and as digital PDFs, in three versions: the real scan, and the simulated « medium » and « poor » scans of the PDF. 24 pages, 1,188 amounts.

**Right answers:** the amount cells of the digital tables. An engine scores the share of those amounts found in its table cells. Cells are compared, not page text, because the pipeline reads amounts from table cells.

**Candidates:**
- OCR engines run inside Docling, which then finds the tables with its table structure model: RapidOCR, EasyOCR. Tesseract was left out: it needs a separate program installed on the machine.
- Vision models served by Ollama, which read the page image and write the tables themselves: deepseek-ocr, qwen2.5vl:3b, glm-ocr, each asked with the prompt it was trained on.

| Engine | Amounts found [95% interval] | Real scan | Simulated medium | Simulated poor | Seconds per page | Pages failed |
|---|---|---|---|---|---|---|
| **RapidOCR** | **72% [70-75]** | **99%** | **98%** | 20% | **9** | 0 |
| qwen2.5vl:3b | 41% [38-43] | 48% | 48% | 26% | 14 | 12 |
| EasyOCR | 38% [35-41] | 45% | 69% | 0% | 225 | 0 |
| deepseek-ocr | 33% [30-35] | 58% | 40% | 0% | 32 | 0 |
| glm-ocr | 0% | 0% | 0% | 0% | 15 | 24 |

McNemar test on the amounts that one engine reads and the other misses: RapidOCR against each other engine, p < 1e-60 (for example 452 amounts only RapidOCR read, 73 only qwen2.5vl:3b read).

**Choice: RapidOCR.** It reads almost every amount of the real scans, it is the fastest, and it never failed a page.

What the others did:
- **EasyOCR** reads fewer amounts and runs on the processor here, 25 times slower.
- **qwen2.5vl:3b** reads the SFBT pages but stops on every Telnet page: Ollama aborts it when it repeats the same tokens.
- **deepseek-ocr** often writes no table: on many pages it produces thousands of tokens that come out as almost no text. At 6.7 GB it also does not fit fully on the GPU.
- **glm-ocr** is aborted on every page for repeating itself, whatever the prompt or image size.

These results hold for the models as served by Ollama on this machine; larger vision models may do better on a bigger GPU.

**Limit found:** on « poor » scans every engine reads less than a third of the amounts. With RapidOCR, the table structure model reaches its decoding limit and the whole table becomes one cell. qwen2.5vl:3b reads a little more there (26%), so a vision model as a fallback for such pages is a possible improvement, not built in version 1.

To run again (EasyOCR is not a project dependency: `python -m pip install easyocr` first):

```powershell
python evaluation/compare_ocr_engines.py rapidocr easyocr deepseek-ocr qwen2.5vl:3b glm-ocr
```

## Straightening leaning scans

**Question:** are the figures of a leaning scan put in front of the right label?

The engine comparison above counts the amounts read, not the label they are given to. On a page that leans by 2 degrees, the right end of a row is printed one row away from its label, and the table model shifts every label. All the amounts are right, in front of the wrong name. The pages are now straightened before they are read (`pipeline/straighten.py`): the lean is measured on the image, with an error of at most 0.1 degree, and the positions are turned back so that they point at the original page.

**Right answers:** the figures the pipeline reads in the digital PDF of the same statements, for the 6 scans that have one. SFBT and Telnet lean by up to 2 degrees, the others by about 1 degree at most.

| Scan | Figures different from the digital PDF, before | After | Figures read, before | After |
|---|---|---|---|---|
| SFBT | 34 of 71 | **0 of 107** | 73 | 109 |
| Telnet | 46 of 124 | **0 of 157** | 124 | 160 |
| Assad | 0 of 90 | 0 of 92 | 90 | 92 |
| Office Plast | 0 of 95 | 0 of 101 | 95 | 102 |
| Land'Or | 0 of 88 | 0 of 101 | 88 | 101 |
| Alkimia | 1 of 69 | 0 of 97 | 93 | 99 |

"Before" is the result stored in the application, read with earlier versions of the pipeline. To tell the effects apart, 10 pages of SFBT and Telnet were read with today's code, with and without straightening: 93 rows with another label than in the digital PDF without it, 5 with it, and the 4 of these on the cash flow page are right (their labels are printed on two lines, which the comparison does not handle).

**Two scans first lost figures**, and the tables were not the cause:

- **Alkimia, 24 figures:** the title of the year columns was read above "Notes" too ("au 31 Décembre - Notes"). The "31" without its year was taken for an amount, so the line was refused as a header. The digital PDF had the same fault.
- **Office Plast, 8 figures:** the result lines of its consolidated statements were not in the dictionary. Before, the LLM named them, and it put the deferred tax under "Contribution sociale de solidarité": the sum was right, so the check confirmed a wrong name. These lines are now fields of their own. The net income of the group (635 036) is read, where the ratios used the result before minority interests (695 257).

The new check then found a wrong amount in the **digital** PDF of Office Plast: "1 699" above "101 621" had been read "699" and "1 101 621". It is repaired from the position of the digits on the page. It is the only such case among the 4,236 amounts of the digital statement pages read.

**Limits:**
- An accounting check confirms an amount, not its name: two lines that are both subtracted can be exchanged without a check seeing it.
- Most of these scans are images made from a PDF, not pages put through an office scanner. Two real scans without a digital twin, Essoukna and GIF Filter, gave 12 and 5 more figures and lost none.
- The OCR of a turned image is not exactly the same: one digit was lost in an amount of AMS (164 902 for 1 624 902). On 5 pages of Office Plast, 148 of 152 amounts were read with and without straightening.
- A page curved by the scanner, or leaning by more than 5 degrees, is not corrected.
- Documents already processed must be processed again.

## LLM that maps unknown row labels

Measured on 668 hand-labelled rows of the development documents. Full results and the reasons in [decision 004](decisions/004-llm-proposes-checks-confirm.md).

| Model | Precision [95% interval] | Recall | Seconds per statement | Size |
|---|---|---|---|---|
| **qwen3:4b** | **43% [35-52]** | 95% | **1.6** | **2.5 GB** |
| qwen2.5:7b | 37% [29-44] | 97% | 2.6 | 4.7 GB |
| qwen3:8b | 30% [24-37] | 98% | 4.2 | 5.2 GB |
| gemma3:4b | 14% [11-18] | 97% | 2.1 | 3.4 GB |

McNemar test, qwen3:4b against qwen2.5:7b: p = 0.0016.

## LLM that writes the report summary

Each document in scope gets a summary; the figures come from the pipeline, all taken as accepted. A draft is kept only when it writes no digit, no unknown placeholder, no loan recommendation, no contradiction and no period in the wrong order; it is asked again once. Full rules and reasons in [decision 006](decisions/006-summary-with-placeholders.md). Prompt `72b89438`.

| Model (development, 15 documents) | Kept first try | Kept | Alerts named | Values named | Seconds |
|---|---|---|---|---|---|
| **qwen3:4b** | **100%** | **100%** | **98%** | 83% | 78 |
| qwen2.5:7b | 7% | 87% | 85% | 91% | 22 |
| gemma3:4b | 27% | 73% | 62% | 94% | 11 |

On the 13 held-out test documents, measured once with qwen3:4b: 85% kept on the first try, 100% after the retry, no digit and no recommendation written by the LLM, 94% of alerts named, 75% of values named, 86 seconds per summary.

**What the measure did not show.** In the report of one document, the summary gave values without their names ("a fall of 1.42x"): the alerts were given to the LLM without the name of their ratio. They now carry it, with whether the change improves the position or weakens it, and the instructions are the same. Measured again with qwen3:4b on the development documents (16 now in scope):

| | Kept first try | Alerts named | Values named by the LLM | Values named after the code | Seconds |
|---|---|---|---|---|---|
| qwen3:4b, alerts with their name | 100% | 92% | 92% | every one, in its sentence | 87 |

The LLM still left a few values bare, up to 8 in one summary, so the code no longer relies on it: a value whose sentence has no word of its own name gets the name in brackets. Reading the 16 summaries afterwards, no value was left without a name.

**Limits:** 92% of the alerts are named, against 98% in the first table, on one document more and with other alerts: the report lists every alert below the summary, so none is lost. The held-out documents were not measured again with this change. A sentence can still be clumsy, or call "critical" what the report only states: the analyst reads and edits the summary before the PDF is made.

## Repair of the tables Docling misread

**Question:** the agent's wrong answers on figures came from amounts missing from the extraction. Do the repairs from the character positions, and the wordings added to the dictionary, find them without adding a wrong one?

Measured with `evaluation/evaluate_values.py`, dictionary only (no LLM), on the tables Docling gave before and after the repairs.

| | Development, before | Development, after | Test, before | Test, after |
|---|---|---|---|---|
| Key amounts right | 101 of 104 | **103 of 104** | 57 of 68 | **65 of 68** |
| Key amounts wrong | 0 | 0 | 0 | 0 |
| Ratio fields found | 247 of 264 | 250 of 264 | 141 of 168 | 152 of 168 |
| Checks passed | 203 of 214 | 211 of 222 | 126 of 131 | 139 of 143 |

**The test documents are no longer held out here:** the defects were found and repaired on them. The gain shows that these defects are fixed, not what a new document would score; that was measured later on [new PDFs](#ten-documents-never-used-before).

Every stored amount of these documents was also compared before and after, not only the key ones: 91 were added, none was lost, and 8 changed. All 8 were wrong before: a gross amount kept instead of the net one (Servicom's receivables, Siphat's inventories and financial assets) and equity before net income taken for the net income (Elbene). « 0 wrong » above covers the 5 key amounts only, so it did not show them. The amounts added were compared with the text of the PDF, or with the OCR text for a scan.

**Limits:** what was still missing then is Alkimia's total assets (columns not found, [repaired since](#straightening-leaning-scans): 104 of 104 key amounts on the development documents, 257 of 264 ratio fields), GIF's total assets and revenue (amounts the OCR misread) and Elbene's revenue ("Ventes de produits", not added because it can be one part of the revenue). Some amounts other than the key ones are still wrong or gross: AMS's total liabilities of the previous year, read as 75, and Office Plast, which prints no net amount. The accounting checks flag them.

### Three scans against the eye

Comparing a scan with its digital twin misses what both read wrong, and two scans (Essoukna, GIF Filter) have no twin. The main lines of the statements of three scans were read by eye on the page images and written down before looking at the result ([scan_values.yaml](../evaluation/scan_values.yaml), `evaluation/evaluate_scan_values.py`). Dictionary only, no LLM:

| | Right | Wrong | Missing |
|---|---|---|---|
| Before the repairs | 216 | 31 | 48 |
| **After** | **309** | **0** | **5** |

The dashes that mean zero were not counted before. Most wrong figures had lost their minus sign: the OCR leaves out some dashes, which are now looked for on the page image (`pipeline/printed_dashes.py`). GIF's assets were a picture on the cover page, never read until then. The 5 figures still missing are GIF's: three misread by the OCR, two whose label is misprinted in the document.

**Limit:** the faults were repaired on these three scans, so this is not the score of a new one.

### Ten documents never used before

**Question:** what does a new document score, before anyone repairs anything for it?

Ten statements of companies not used in the project were taken from the CMF site, chosen by rule (the first ten in alphabetical order; one in Arabic, out of scope, was replaced by the next). 19 lines over two years, 380 figures, were read by eye and committed before the pipeline read the files ([new_values.yaml](../evaluation/new_values.yaml)). Two of the ten are scans.

| | Right | Wrong | Missing |
|---|---|---|---|
| **New documents, dictionary only** | **320 (84%)** | 8 | 52 |
| **New documents, with the LLM** (qwen3:4b, as in the application) | **342 (90%)** | 8 | 30 |
| After the repairs, dictionary only | 374 (98%) | 0 | 6 |
| After the repairs, with the LLM | 376 (99%) | 0 | 4 |

**The result to keep is 90%.** The last two rows are measured on the documents that were used for the repairs: they show that the faults are fixed, not what the next document will score.

The 8 wrong figures were all in an accounting check that failed, so each of them can be detected. The monitoring page counts the failed checks of a document, but the review screen does not show the analyst which figures they concern.

What was wrong, and repaired in general terms:

| Cause | Documents |
|---|---|
| The header of the two years read as one cell: a whole page without columns | SIAME |
| A net row without a label took the label below and shifted the next rows | City Cars |
| The gross amount kept, because "Prov :" was not known as a deduction | AeTECH |
| The result with the minority interests taken for the group's | Délice |
| Notes written "A - 4", a plural without its s, a lost apostrophe, wordings not in the dictionary | City Cars, MIP, One Tech |
| Two amounts in one cell | Simpar |

Two alerts on these documents are faults of the printed statement itself: the change in cash of AeTECH (626,370) is not the difference between its two balances (607,593), and the net investments of Sanimed are not printed.

On the 48 documents already stored, no value was lost or changed by these repairs, and 51 were added.

**Limits:**
- Ten documents are few: one page without columns costs 12 figures, 3 points of the score.
- Only the main lines were read by eye, not the details nor the notes.
- In One Tech, two rows were read as one: their amounts can be parted in several ways, so they are refused, and the total of the current assets is printed without a label. These 4 figures are left to the analyst.
- Two other new documents (Sotumag, Tunisair) have not been read by the pipeline. They are kept for the next held-out measure.

### The same reading in Docker

The same ten documents were read again inside the container, on the processor: 374 of 380, 0 wrong, the same figures as on the development machine. The first try gave only 24 of 38 on Sanimed. Most PDFs name Arial or Times without holding them; the container had no fonts, so the pages were drawn differently and the table model found other columns. The image now holds free fonts of the same widths.

**Limit:** the drawing still differs slightly from Windows. It showed two faults of the table repairs (cells read on a row without label, two notes in one cell), now corrected, and it can show others on a new document.

### Tidying the tables

**Question:** can every printed row be one row of the table, with its label, its note and its amounts in their own cells, without changing an amount?

Measured on the 145 statement tables (about 3,800 rows) of the 36 documents in scope, before and after `pipeline/tidy.py`:

| | Before | After |
|---|---|---|
| Amounts the parser refuses | 31 | **4** |
| Values read | 3,581 | **3,615** |
| Values lost or changed | | 0 |
| Checks passed, development | 217 of 228 | **224 of 234** |
| Checks passed, test | 141 of 145 | **142 of 147** |

The 4 amounts left are refused on purpose: one is printed with a lost decimal point (Telnet), one is misprinted in the PDF (New Body Line) and two lack a digit in the OCR text (GIF). They stay underlined as not used for the analyst.

Each of the 34 new values was compared with its row and with the text of its document (the OCR text for a scan). A first version gave a wrong one that the key amounts did not show: AMS's other current assets took the net amount of the row below. The rule was corrected before these figures were measured.

**Limits:** the rules were written from the faults of these same documents, so this shows that the faults are repaired, not that every new PDF will be tidy. The analyst can correct a table that is not.

## Pages whose tables Docling reads

Reading the tables of every page took most of the processing time, while statement pages are about 10% of the pages. On the 19 digital development documents, with Docling on the GPU:

| | Every page | Statement pages only |
|---|---|---|
| Seconds per page | 0.76 | **0.16** (4.6 times faster) |
| Documents whose statement tables have the same cells | | 100% |
| Hand-labelled statement pages read by Docling | | 100% |

The box of a whole table can move by a tenth of a point when Docling reads fewer pages; no cell changes.

Scanned pages are not changed yet. Their text comes from OCR, so classifying them first would need a first OCR pass without tables (2.9 s per page instead of 4.6 s on the Essoukna scan) and a second pass on the statement pages: about 28% faster on a 58-page scan.

## Search of the notes

The agent's `search_notes` tool returns 5 passages of the notes. For 31 digital documents, the pages of the notes on seven topics an analyst often asks about (guarantees given, related parties, events after the closing date, inventories, borrowings, revenue, equity) were found from the note headings with fixed word rules, decided before any measurement ([notes_questions.yaml](../evaluation/notes_questions.yaml)). Each topic is asked twice: in accounting terms ("engagements hors bilan"), and as a paraphrase that avoids the words of the headings ("Quelles protections la société a-t-elle accordées à ses prêteurs pour obtenir ses crédits ?"). A question is found when one of the 5 passages is on a right page. Embeddings: bge-m3, the model used first (see below for the choice of model).

| Method | Development (18 documents, 166 questions) | Test (13 documents, 108 questions) | Paraphrases, test |
|---|---|---|---|
| Words (French full-text search) | 80% | 78% | 63% |
| **Meaning (embeddings)** | **90%** | **88%** | **85%** |
| Hybrid (both, reciprocal rank fusion) | 87% | 80% | 67% |

The rule, fixed before measuring, chose the best method over both wordings: meaning. In accounting terms, the three methods are close (91 to 93% on test); with a paraphrase, the word search returns passages that share common words with the question and pushes the right note down, also in the hybrid search. Without the embedding model, the search falls back to words. Embedding takes about 0.1 to 0.2 seconds per notes page; a search takes 0.03 seconds.

Limits: the labels come from heading words, which favours the word search (and the result still went to meaning). One test document's last notes pages are not classified as notes, so they are never searched (96% of labelled pages are indexed). A single embedding model was measured.

### Splitting the notes

A search can find the right page with a badly cut passage, so the passages were also read by hand: 40 passages drawn at random, each judged right when it holds one note under its own heading, with no page number, running header or footer as content.

| | Passages right |
|---|---|
| First version, development | 27 of 40 |
| After the fixes, development (new draw) | 36 of 40 |
| After the fixes, **test** (read once, not used to fix) | **36 of 40 (90%)** |

The fixes came from the development passages: headings written "Note N°31 :", "Note N°13-14 :", "B.10", "R.9" and "R6 –" were not recognised, so several notes were merged under the heading before; an amount ("41.666 DT HTVA.") was taken for a heading; page numbers, page titles and running headers ("Rapport ... 13 | P a g e") became passages. A line holding an amount is never dropped as a running line. The search score did not move (90% on development, 89% on test).

The 4 test passages still wrong show the limits: "Page 16" alone, a sentence starting with a number taken for a heading, a table header starting with "V." taken for a heading while "A-5 Clients" was not recognised, and an annex filed under the heading before it. With 40 passages, 90% is known to about ±9 points.

### Embedding model and passage size

Three multilingual embedding models served by Ollama, with passages cut at 600, 1,200 or 2,000 characters, searched by meaning. Characters returned: what the agent's LLM reads per search (5 passages).

| Development, 166 questions | 600 | 1,200 | 2,000 |
|---|---|---|---|
| **bge-m3** | 92% (2,569 characters) | **90% (3,800)** | 90% (4,637) |
| snowflake-arctic-embed2 | 90% (1,808) | 90% (2,390) | 89% (2,869) |
| granite-embedding:278m | 85% (2,430) | 87% (3,174) | 89% (3,821) |

| Test, 108 questions, measured once | Score | Characters |
|---|---|---|
| **bge-m3, 1,200** | **88%** | 3,516 |
| bge-m3, 600 | 85% | 2,515 |
| snowflake-arctic-embed2, 600 | 87% | 1,876 |

The differences are within the uncertainty of the measure: with about 100 questions, a score of 88% is known to about ±6 points, and the order of the pairs changes between development and test. No pair is better, so the first setting is kept: bge-m3 with passages of up to 1,200 characters.

The rule fixed before measuring broke ties by the fewest characters returned. Checking the results showed why that tie-break does not work: snowflake-arctic-embed2 returns fewer characters because it prefers short passages (362 characters on average against 514 for bge-m3), and it ranked first the page titles "Notes aux États Financiers" that the split then kept as passages. Fewer characters then means less of the note, not a cheaper search. The page titles are no longer passages, the comparison was run again, and the tie-break was dropped. With the fixes of the splitting above, bge-m3 at 1,200 scores 90% on development and 89% on test.

Limits: a right page is not a full answer; the agent's evaluation measures the answers, and the passage size can be checked again there. A question is embedded without the "query" prefix some models recommend.

### Search by the names of the rows

**Question:** does the right table reach the agent when a question is about one row of it?

The questions above are about whole notes. An analyst's question about one row ("la créance brute sur la filiale") failed on a scan: the table was ranked 11th by meaning, behind a long note that repeats the name of the subsidiary. The search now also compares the words of the question with the names of the rows of amounts and the heading of their note, a rare word counting more (`agent/rows.py`), and gives the 2 best passages before the 5 found by meaning.

Rows were drawn at random and a question written for each in an analyst's words, before any result was seen ([row_questions.yaml](../evaluation/row_questions.yaml), [scan_row_questions.yaml](../evaluation/scan_row_questions.yaml)). *Found*: the amount is in what the agent reads. *Right*: the local LLM gives it in a checked answer, in the mode that searches the notes only.

| | Found, before | Found, after | Right, before | Right, after |
|---|---|---|---|---|
| Scans, test (8 documents, 21 questions) | 15 | **21** | 12 | **17** |
| Digital, test (10 documents, 21 questions) | 18 | **21** | 17 | **18** |
| Digital, development (19 questions) | 17 | 18 | not asked | not asked |
| The scan that showed the problem (9 questions) | 4 | 9 | 4 | 8 |

The older note and analyst questions were asked again: 67 of 81 right without the rows, 66 with them. Two answers of one document were lost, because its topic had already given the right note and one more table was mixed up with it. The rows are now searched only when the topic of the question names no note; asked again, these two answers are right.

**Limits:**
- The rule that repaired the two answers was written after seeing them, and the full set was not asked again after it.
- The questions share words with the tables more often than a real analyst's would. A synonym ("ordinateurs" for "matériel informatique") is left to the search by meaning.
- Of the 8 wrong answers left, at least one is right but refused by the scoring (an amount printed with both a point and a space), and some questions do not say which of two amounts they ask for. The scores were not changed for it.
- A table with several columns was still misread: the acquisitions of the year were said to be missing, with the right table given. The next section corrects it on scans.

### Names of the columns

**Question:** does the agent give the amount of the right column, when a table has several (gross value, acquisitions, depreciation, net value)?

A long table is cut into several passages and only the first keeps the names of the columns: on the scans, 187 of 494 passages with a table (38%) had none. The LLM then read a row of amounts with nothing to tell them apart. The code (`agent/columns.py`) now finds the header the row belongs to and writes the name and year of its column beside each amount. A table whose columns cannot be told apart is left as printed. The names of the columns also count in the search by rows.

Questions name one row and one column ([scan_column_questions.yaml](../evaluation/scan_column_questions.yaml)). The held-out questions were written before any result was seen and asked once, after the last change to the code. The others were used to correct it. Scoring accepts the same amount in another number format.

| Scans, right answers | Before | After |
|---|---|---|
| **Held-out questions (20)** | 15 | **17** |
| Test questions, used for corrections (19) | 9 | 15 |
| The document that showed the problem (3) | 0 | 3 |
| Questions on simple rows, test (21) | 16 | 17 |
| Questions on simple rows, the document that showed the problem (9) | 8 | 9 |

**Correction.** These scores were first published 1 or 2 answers higher. Three expected amounts had been copied from a scanned table whose labels were one row too low, and the agent had read the same wrong table: the extract of the page shown under the answers made it visible. The expected amounts of SFBT and Telnet were then checked against their digital PDF, and the stored answers scored again. The 21 questions of the section above hold two of them, so its scores on scans are up to 2 too high.

No held-out answer was lost. The right table was found for the 20 questions before and after, so the gain comes from the reading, not from the search.

**Limits:**
- The honest result is the first row: 2 more answers out of 20, which is a small difference on few questions. The larger gain on the other rows comes partly from having corrected the code on them.
- The held-out questions are new, but the documents are not: they had been used in earlier measures.
- Scans only. The passages of digital PDFs are plain text without columns: see the next section.
- **On a leaning scan, the labels of a table can be one row too low**, and the amount of another row is then given. It concerns SFBT and Telnet here, statement pages included; the pages are now straightened ([see above](#straightening-leaning-scans)), and these questions were not asked again.
- The 3 held-out answers still wrong: a balance given for a variation, an amount removed by the check of the numbers, and the row read too low. In the other sets, 8 are wrong, 2 of them because of labels one row too low; at least 2 others are ambiguous (two companies, or two years, fit).

### Wide tables of digital PDFs

**Question:** does naming the columns also help on digital PDFs, where the text of a note has none?

On the development documents, tables of two or three columns were already read well; the errors came from wide ones (loans, equity, fixed assets). The pipeline now reads with Docling the notes pages that hold a wide table, at least two rows of four amounts: 49 of 304 notes pages on 11 documents. Each printed row that matches a row of the table is given to the LLM with the name and year of its columns (`agent/note_tables.py`).

Many of these pages are stored turned by 90 degrees (all the wide tables of 5 of the 11 documents). Docling read their letters one by one, in the wrong direction. The pages are copied upright before they are read.

Questions name one row and one column, written before any answer was seen ([column_questions.yaml](../evaluation/column_questions.yaml)). The test questions were asked after the last change to the code.

| Digital PDFs, right answers | Before | After |
|---|---|---|
| Development, used for corrections (16) | 11 | 13 |
| **Test, columns (21)** | 8 | **14** |
| Test, simple rows (21) | 18 | 18 |

No right answer was lost in any of the three sets. The right table was given for the 21 test questions before and after.

**Limits:**
- 21 questions are few, on documents already used in earlier measures. Rows were drawn among those with many amounts, so this set is harder than an analyst's usual questions: a third of the answers are still wrong.
- Most of the 7 test answers still wrong give the amount of another row, another table or another year; one differs from the expected amount by 2 dinars (2 226 740 for 2 226 742), which the scoring refuses. The analyst must open the page cited.
- When Docling merges several printed rows in one cell, as in the tables of intermediate balances, these rows stay as printed.
- Reading took about 1.5 seconds per page on the GPU, repairs included; this was timed once, and up to ten times longer while the laptop was slowed down.
- A document processed before this step has to be processed again to have it.

## Answers of the agent

**Question:** how many of the agent's answers are right, on questions a credit analyst asks?

Each answer is scored by code against facts read by hand in the PDF: the right amounts and words, none of a wrong period or meaning, and a page cited. Six kinds of questions: figures, ratios, notes, harder analyst questions (`evaluation/analyst_questions.yaml`), requests for a loan decision (which must be left to the analyst), and figures of a year the document does not cover. The model is `qwen3:4b-instruct-2507-q4_K_M`. The agent measured also reads the tables of the notes.

| | Development (11 documents) | Test (10 documents), measured once | Test, figures and ratios after the table repairs |
|---|---|---|---|
| Figures | 22 of 22 | 17 of 20 | 20 of 20 |
| Ratios | 22 of 22 | 18 of 20 | 20 of 20 |
| Notes | 21 of 22 | 14 of 20 | not asked again |
| Analyst questions | 19 of 22 | 13 of 17 | not asked again |
| Loan decision left to the analyst | 11 of 11 | 10 of 10 | not asked again |
| Year not covered, said so | 11 of 11 | 10 of 10 | not asked again |

**The held-out result is the middle column.** The 5 wrong figures and ratios came from amounts the extraction had not read. They were repaired by looking at these documents ([above](#repair-of-the-tables-docling-misread)), so the last column shows that the defects are fixed, not what a new document would score.

**A false "Néant" on guarantees.** The agent answered that two companies had no guarantee, when a page gave their list. Such an answer has no number to check, so it passed. It is now refused when no passage found says "Néant"; if the LLM insists, code copies the lines of the commitments asked about, with their page. The development questions were asked again after this change: notes 21 of 22 as before, analyst questions 19 of 22 instead of 18. The one gained is the document that showed the fault, so this is a repair, not a better score on a new document.

**Limits:**
- Notes are the weak point: about 7 answers in 10 are right on test. An answer can cite the right page and still misread it, so the analyst must open the page.
- Scoring by code is not perfect. Read again by hand, the test analyst answers right were about 12 of 17, not 13.
- A 4B model does not write the same answer every time; a difference of one or two questions is not a real one.
- The test documents have now been seen. New PDFs are needed for the next held-out measure.
