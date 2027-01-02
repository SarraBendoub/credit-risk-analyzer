# Lessons learned

What went well, what did not, and what would be done differently. The figures come from the [evaluation](evaluation.md).

## What went well

**Code reads the numbers, not the LLM.** The [first design rule](decisions/003-llm-maps-labels-code-reads-numbers.md) was kept to the end: the LLM says which field a row is, and code reads the amount on the page. The wrong figures that remain are misread cells, which can be found and repaired. None is invented.

**The accounting is a free test.** A balance sheet balances, and a total is the sum of its lines. These checks confirm what the LLM proposes, repair misread amounts, and flagged the 8 wrong figures of the ten new documents.

**Choices made by measuring.** The OCR engine, the LLM that names the rows, the embedding model and the size of the passages were compared on the same pages. Some results were unexpected: a classic OCR engine read 72% of the amounts, the best vision model 41%, and two of the vision models under 35%.

**A small scope, finished.** Version 1 covers the annual statements of single non-financial companies. Statement types are configuration files, so banks and insurers can come later without changing the pipeline.

## What did not go well

**The held-out documents were used up.** Each time the test set showed a fault, the fault was repaired, and the set stopped being unseen. Scores near 100% on documents already looked at hid the real one: on ten new documents, 90% of the figures were right, under the target of 95%.

**The agent was corrected where the extraction was wrong.** Several wrong answers on the notes came from tables that had been read badly, and not from the LLM. Opening the page and the text given to the LLM, before changing the prompt, would have saved several attempts.

**Passing tests did not mean a working screen.** The charts of the company page passed their tests and were empty in the browser, because Streamlit removes that kind of drawing. The screen is now looked at in a real browser before a change is called finished.

**The demonstration found what the evaluation had missed.** While the video was being prepared, the agent answered that a company had given no guarantee, although the note listed mortgages of several hundred million dinars. An answer that denies something is as dangerous as a wrong number, and it is harder to see: the checks had been written for numbers only.

## What would be done differently

1. **Keep several sets of unseen documents from the start,** and open one only for a release.
2. **Show a full path early,** from the upload to the report on one document, before improving any step.
3. **Write the questions of the agent with a credit analyst.** They were written by reading the statements; a practitioner would ask others.
4. **Look at the data before the model** each time an answer is wrong: the page, then the table, then the passage, then the prompt.

## What comes next

- Ten new documents for the next measure, before any other change to the extraction.
- A larger model for the notes, which are the weak point of a 4B model on a 6 GB GPU.
- Banks, insurers and funds, then consolidated statements.
