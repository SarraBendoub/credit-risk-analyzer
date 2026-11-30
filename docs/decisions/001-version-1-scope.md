# 001 – Which financial statements version 1 accepts

- **Status:** Accepted

## Context

The tool reads financial statements published on the CMF website or received with credit applications. The [data audit](../data-audit.md) shows they vary a lot:

- **Period:** annual (audited, 12 months) or interim (6 months, limited review).
- **Scope:** individual (one legal company) or consolidated (a whole group).
- **Nature:** real figures, or pro forma ("as if" figures that include simulated adjustments).
- **Sector format:** non-financial companies, banks, insurers and investment funds each follow a different accounting format, with different lines and different ratios.

Supporting every combination in version 1 would multiply the work (extraction fields, ratios, test sets) and put delivery at risk.

## Decision

| Question | Version 1 | Reason |
|---|---|---|
| Annual or interim | **Annual only** | Audited, 12-month figures are the basis of a credit decision. Interim figures can be seasonal and are only lightly reviewed. |
| Individual or consolidated | **Individual** | The bank lends to one legal company, so it analyzes that company's own statements. |
| Pro forma | **Accepted, clearly labeled** | Every column is extracted and tagged (real / adjustment / pro forma). **Ratios use real figures by default.** Pro forma figures are shown as extra information only. |
| Banks, insurers, funds | **Designed for, not implemented** | Each statement type is defined in a configuration (fields + ratios). Version 1 implements the "non-financial company" type only. |

## Alternatives considered

- **Accept everything in version 1:** more complete, but roughly three times the work for extraction, ratios and testing, with a high risk of delivering nothing reliable.
- **Reject pro forma documents entirely:** simpler, but they are published on the CMF website and analysts may receive them, so the tool would fail on real inputs.
- **Hard-code the company format:** fastest, but adding banks later would require a rewrite.

## Consequences

- Each extracted value carries its **period end date** and **column type** (real / adjustment / pro forma).
- The tool must **detect and warn** when a document is interim, consolidated, or from a bank, insurer or fund, instead of producing wrong ratios silently.
- Statement types live in configuration files, which keeps the door open for banks and insurers in version 2.
- Consolidated statements (group view) are a planned improvement.
