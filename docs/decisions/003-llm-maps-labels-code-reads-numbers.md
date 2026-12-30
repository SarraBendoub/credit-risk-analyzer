# 003 – The LLM maps labels; code reads numbers

- **Status:** Accepted

## Context

Extracting a financial statement means answering two questions for each table row:

1. **Which standard field is this line?** The same concept appears under many labels ("Total actifs courants", "Total actif circulant", "Sous-total actif court terme"). This is a language problem.
2. **What is the value?** Numbers are written in many formats: `1 234 567`, `5 577 515,245`, `90 176.200`, `(4 020 398)`, `- 937 119.928`, `-` for zero. This is a parsing problem.

The bank's main fear about AI is hallucination: a figure that looks right but is not in the document. A wrong figure changes the ratios silently.

## Decision

- **Labels:** matched to standard fields first with a synonym dictionary, then by the local LLM for labels the dictionary does not know. The LLM answers with a field name from a fixed list (structured output), never free text.
- **Numbers:** always read from the document by a deterministic French number parser, covered by unit tests. The LLM never outputs a number used in calculations.
- **Grounding check:** every stored number must match text present on its source page. The one exception is an amount the analyst corrected in the table: the analyst is then its source, the text read from the PDF is kept beside it, and the report marks it.

## Alternatives considered

| Option | Why not chosen |
|---|---|
| Ask the LLM to read the whole table and return fields with values | Simplest to build, but the LLM can invent, round or shift values (wrong column or wrong year), and a 7B local model makes these errors more often. |
| Rules only, no LLM | Fully predictable, but every new wording requires a new rule; this is the brittleness the project is meant to remove. |

## Consequences

- Hallucinated numbers are structurally impossible; the worst LLM error is a wrong field mapping, which the accounting checks usually catch (totals stop adding up).
- The number parser is critical and needs thorough tests.
- Each extracted value records whether its field came from the dictionary or the LLM, which lets evaluation measure each source separately.
- LLM corrections made by analysts can be added to the synonym dictionary, so the system improves with use.
