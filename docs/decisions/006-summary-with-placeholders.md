# 006 – The summary is written with placeholders; the code writes the numbers

- **Status:** Accepted

## Context

The report for the credit committee ends with a short summary in plain words. A local LLM writes it well, but a summary that says "the return on equity is 15 %" when it is 1.5 % is worse than no summary: the committee reads it as a fact. Decision 003 already keeps the LLM away from every number used in a calculation. A summary is not a calculation, but its numbers must be just as exact, and it must never recommend a loan decision.

## Decision

The LLM writes the words; the code writes the numbers.

1. The LLM gets the facts of the report: key figures, ratios of verified figures, their change and the alerts. Each value is behind a placeholder, such as `{return_on_equity}` or `{return_on_equity.previous}`. It answers with placeholders only.
2. A draft is refused when it has:
   - a digit outside a placeholder;
   - a placeholder that does not exist;
   - words that recommend a loan decision (recommend, grant, refuse, approve, favourable opinion…);
   - a contradiction: a sentence about one ratio or figure that says "increase" when it went down, or the reverse. Only direction words are read, not judgements: a lower gearing is an improvement;
   - the periods in the wrong order: "from `{x}` to `{x.previous}`".
3. A refused draft is asked again once, with its problems. If it is refused again, there is no draft and the analyst writes the summary.
4. The code puts the accepted values in the placeholders. The analyst reads the summary and can edit it. The report says whether the summary was written by the LLM or by the analyst.
5. Reasoning that a model prints before its answer, ended by `</think>`, is left out.

These checks are regular expressions, not a second LLM: they give the same answer every time and are tested.

## Measures

`evaluation/evaluate_report_summary.py` writes the summary of each document in scope. The figures come from the pipeline and are all taken as accepted, so the script measures the summary, not the extraction. The runs are in the MLflow experiment `report-summary`, with the trace of every LLM call and a fingerprint of the prompt (`prompt_version`). Each run records:

- the drafts kept on the first try and after the retry;
- the first drafts that break each rule;
- the share of alerts and ratios the summary names;
- `values_named`: the share of values written just after their name ("la liquidité générale est de `{current_ratio}`", not "le ratio `{current_ratio}`");
- the time per summary.

The first prompt gave unreadable or wrong summaries. qwen2.5:7b put the periods in the wrong order in 8 first drafts out of 15, and qwen3:4b wrote values without their names. The prompt now asks for the name before each value and for the order "from `{x.previous}` to `{x}`". This was tuned on the development documents only.

| Model (development, 15 documents) | Kept first try | Kept | Alerts named | Values named | Seconds |
|---|---|---|---|---|---|
| **qwen3:4b** | **100 %** | **100 %** | **98 %** | 83 % | 78 |
| qwen2.5:7b | 7 % | 87 % | 85 % | 91 % | 22 |
| gemma3:4b | 27 % | 73 % | 62 % | 94 % | 11 |

**qwen3:4b** is the default (`CREDIT_RISK_SUMMARY_MODEL`):
- it breaks no rule on the first try;
- it names almost every alert;
- it is already the label model (decision 004), so one model serves the whole application on the 6 GB GPU.

Its cost is time: it reasons silently before answering, even when asked not to, so a summary takes more than a minute. A report is written once, so this is accepted.

## Results on the held-out test documents (measured once)

| Model (test, 13 documents) | Kept first try | Kept | Digits written by the LLM | Recommendations | Alerts named | Values named | Seconds |
|---|---|---|---|---|---|---|---|
| qwen3:4b | 85 % | 100 % | 0 | 0 | 94 % | 75 % | 86 |

Every summary was kept after at most one retry. No first draft wrote a number or a recommendation. One first draft had a contradiction and one had the periods in the wrong order; both were refused and rewritten. Readability is the weak point: a quarter of the values are written without their name ("une hausse de 1,31x"), which the analyst has to fix. Refusing such drafts is the next step, measured on the development documents first.

## Consequences

- No number in a report is written by the LLM.
- No report recommends a loan decision unnoticed: the words are refused before the analyst sees them.
- The checks verify the form, not the relevance of the explanation. The analyst reads and edits the summary before the PDF is made.
- The contradiction check reads sentences about one item only. A sentence that names two ratios is not checked, so a wrong direction there can pass.
