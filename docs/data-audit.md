# Data audit

Sample: 7 digital PDFs published on the CMF website. All have a text layer, so no OCR is needed for them.
Scanned documents (`data/scanned/`) are audited separately.

| File | Company type | Annual or interim | Individual or consolidated | Balance sheet page | Unit | Anything strange |
|---|---|---|---|---|---|---|
| landor_efc311224.pdf | Industrial (food) | Annual 31/12/2024 | Consolidated | 2 | TND, no decimals | Negatives in parentheses `(4 020 398)`; notes numbered `3.1`, `3.2` |
| office_plast_efc311224.pdf | Industrial (plastics) | Annual 31/12/2024 | Consolidated | 2 | TND, no decimals | Line codes `AC01`… in the notes column; negatives with `-` |
| poulina (1).pdf | Holding (group) | **Interim** 30/06/2025 | Individual (file name says nothing) | 2 | TND | **3 columns**: 30/06/2025, 30/06/2024, 31/12/2024; notes `1`, `2`, `3`… |
| sah_efd311224.pdf | Industrial (hygiene products) | Annual 31/12/2024 | Individual | 2 | TND | Dates written `31.12.2024`; **net subtotal lines have no label**, only a note `II.1`; `-` means zero; 65 pages |
| sfbt_efd311225.pdf | Industrial (beverages) | Annual 31/12/2025 | Individual | 2 | TND **with 3 decimals** (millimes) | Decimal comma `5 577 515,245`; also exists as a scan |
| telnet_holding_efi300625 (1).pdf | Holding (technology) | **Interim** 30/06/2025 | Individual | 2 | TND with 3 decimals | Decimal **point** `90 176.200` but a **comma** in the same table (`14 680 107,717`); `- 937 119.928` (space after minus); subtotals `S/Total B1`; 3 columns; also exists as a scan |
| tgh_rcac_efc_pro_forma_efc311224.pdf | Holding (telecom) | Annual 31/12/2024, **pro forma** | Consolidated | **4** (auditor's report first) | TND | **4 columns**: 2024, adjustment, 2024 pro forma, 2023; notes `II-1`, `II-1-2` |

## Biggest differences

1. **Number formats are not consistent, even inside one table.** Thousands separated by spaces; decimals with a comma *or* a point; negatives as `-x`, `- x` or `(x)`; `-` alone meaning zero. One badly parsed number changes a ratio, so the number parser needs its own tests.
   - A few statements print the minus sign in a column of its own, away from the amount (Servicom: `-   3 063 371`). On a digital page, a column holding only dashes, next to an amount column, is read as the signs of that column; a lone dash among the amounts of its column is still zero, as in most statements (`Emprunts | - | 9 274 059`). A dash stuck after an amount (`3 063 371 -`) belongs to the next column, as its sign or its zero, so the next amount is not guessed. On a scan, the OCR does not detect such a lone dash, so the amount loses its sign. The income statement checks (profit before tax, tax and contributions, profit after tax, net income) fail when that happens, so the analyst sees it.
   - Charges are printed positive or negative, and the convention can change from one section to the next in the same statement (AMS: operating charges positive, tax and other losses negative). It is read section by section.
   - Some years' finance laws add contributions on profits next to the income tax (`Contribution sociale de solidarité`, `Contribution au profit de l'Etat`).
2. **The number and meaning of columns change.** Annual: 2 columns (N, N-1). Interim: 3 columns (June N, June N-1, December N-1). Pro forma: 4 columns, including an adjustment. The extractor must read the column headers and attach a date to every value, never assume "first column = current year".
   - On scans, Docling can put the page title above the columns, so every header cell repeats its date (`Bilan arrêté au 31 Décembre 2020 - 31 décembre 2019`, GIF Filter); the title shared by all the cells is left out. The variation column can be headed `Var.` as well as `Variation`.
3. **Each company references its notes differently** (`AC01`, `3.1`, `II.1`, `II-1-2`, `B1`, `1`). Note references sit in the same area as the numbers and can be mistaken for values.
4. **Labels change and are sometimes missing.** Some net totals have no label at all, so their meaning comes only from their position in the table.
   - Most income statements list the charges by nature (purchases, staff, depreciation). Three companies list them by function (Air Liquide, Sitex, Artes: cost of sales, gross margin, distribution, administration). Both are read; by function, depreciation is not printed on the statement, so the ratios that use EBITDA are not calculable.
   - The table reader can also lose labels or a whole table. Docling can merge the labels of two printed rows into one cell (Carthage: "Total des actifs courants TOTAL DES ACTIFS", the total assets then without a label), and its table structure model can loop on a table and keep it as a single cell (Servicom's income statement). It can also merge two rows with their amounts (Adwya: `81 194 997 126 860 050`; Servicom and Siphat: a deduction and the net amount below it), skip the rows whose label is printed on two lines (Sotipapier), and put minus signs at the end of the column before (SAH, Servicom). On digital pages, all are repaired from the positions of the characters in the PDF.
   - On scans, the table reader can put the amounts of two columns in one cell. When every group has 3 digits (`149 458 965 138 358 240`, Air Liquide), the cell looks like one huge number; no company figure reaches 10^15 dinars, so such a cell is not read as an amount.
   - Assets are printed **gross, then deductions, then net**: "Immobilisations corporelles", "Moins : Amortissements", "Moins : Provisions", then the net amount, often on a row without a label (SFBT, Poulina), sometimes labelled "... nettes" (Alkimia, TGH) or "Total immobilisations ..." (Land'Or). Deductions start with "Moins", "Amortissement", "Provisions", "Dépréciations" or abbreviations ("Amt/dép.", "Dép."). Extra gross rows can sit in the group ("Titres mis en équivalence" in TGH). Some documents print no net row (Office Plast consolidated): the net amount is then not on the page.
5. **The balance sheet is not always on page 2.** When the auditor's report comes first, it's on page 4. Page detection must search, not assume.

## Scope questions this raises

- Accept **interim** statements, or annual only?
- Accept **pro forma** statements?
- **Consolidated or individual**, when both exist for a group?
- Banks, insurers and funds (BIAT, COMAR, Tunisie SICAV in the scans) use different statement formats. Out of scope for version 1?
