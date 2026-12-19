# 004 – The LLM proposes a field; the accounting checks confirm it

- **Status:** Accepted

## Context

Decision 003 sends the row labels the synonym dictionary does not know to the local LLM, which answers with a field name, never a number. Measured on the 668 unknown rows of the development documents, labelled by hand, the LLM alone was not safe: it found almost every row that has a field, but it also gave a field to many detail rows, for example "Remboursement d'emprunts" as the total of financing cash flows. Each of those would have stored a wrong amount under a real field.

| Version (qwen2.5:7b, development) | Right fields found | Wrong fields given |
|---|---|---|
| LLM alone, one label at a time | 84 of 89 | 236 |
| Only the fields the dictionary has not found are offered | 58 of 59 | 105 |

Most rows have no field at all: they are details, parts of a line, rows merged by the table reader, or lines of another statement. A model that is right most of the time is still wrong too often for a credit file.

## Decision

The LLM proposes; the arithmetic decides.

1. The LLM gets the unknown rows of one statement in one question, with the fields of that statement still to find. Its answer is constrained by a JSON schema to those fields or "none", and checked again in code.
2. A proposal is **confirmed** when a check of the statement type that uses the field (for example, assets equal equity and liabilities, or the three cash flows add up to the change in cash) passes with the proposed amount, and **rejected** when a check fails. When two rows are proposed for one field, the one that makes the checks pass is kept; when no check separates them, neither is.
3. Only confirmed proposals become values (`source = llm`). A proposal that no check can test is kept on its unmatched row as a suggestion (`suggested_field`) for the analyst, never as a value.
4. A zero on an optional line is never confirmed: a missing optional line already counts as zero, so the check would pass without it.
5. When Ollama cannot be reached after a retry, the rows stay unmatched and the document gets the `llm_unavailable` warning.

## Model choice

Four local models were measured on the development rows (`evaluation/evaluate_llm_labels.py`, `evaluation/compare_label_models.py`; runs in the MLflow experiment `label-mapping`):

| Model | Precision [95 % interval] | Recall | Wrong fields | Seconds per statement | Size |
|---|---|---|---|---|---|
| qwen3:4b | 43 % [35–52 %] | 95 % | 73 | 1.6 | 2.5 GB |
| qwen2.5:7b | 37 % [29–44 %] | 97 % | 99 | 2.6 | 4.7 GB |
| qwen3:8b | 30 % [24–37 %] | 98 % | 133 | 4.2 | 5.2 GB |
| gemma3:4b | 14 % [11–18 %] | 97 % | 339 | 2.1 | 3.4 GB |

Once the checks are applied, the four models give the same result on the key amounts (no wrong value), so the choice rests on precision and cost. On the same rows, qwen3:4b is right more often than qwen2.5:7b (exact McNemar test, p = 0.0016), and it is faster and half the size, which leaves room on the 6 GB GPU. **qwen3:4b** is the default (`CREDIT_RISK_LABEL_MODEL`). A larger model was not better: qwen3:8b gave a field to more detail rows.

## Results on the held-out test documents (measured once)

| | Dictionary only | Dictionary + confirmed LLM proposals |
|---|---|---|
| Key amounts right | 53 of 73 | 57 of 73 |
| Key amounts wrong | 0 | 0 |
| Fields used by ratios found | 132 of 180 | 142 of 180 |

Of the LLM proposals, 16 were confirmed by a check: 15 match the hand labels, and the other is a row merged by the table reader whose amount the check proves right. Of the 48 suggestions no check could test, 42 were right.

## Alternatives considered

| Option | Why not chosen |
|---|---|
| Trust the LLM answer | Too many wrong fields (above); a wrong field is a wrong amount that looks valid. |
| One LLM question per label | No context: the model cannot see that the real total is a few rows below the detail it is mapping. |
| Reject every field proposed for two rows | Safe, but loses real totals each time a detail competes for the same field. |
| A larger model | Measured: not more precise, slower, and it fills the GPU. |

## Consequences

- The LLM can only add values that agree with the rest of the statement; its other answers help the analyst without entering the figures.
- The checks now protect extraction, not only validation, so adding checks to a statement type also makes LLM mapping safer.
- Fields that no check covers (staff costs, inventories...) are only ever suggested by the LLM; the analyst confirms them.
- The comparison can be run again when a new local model appears: the label sets, the scripts and MLflow make it one command.
