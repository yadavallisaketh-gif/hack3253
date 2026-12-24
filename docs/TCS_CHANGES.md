# TCS: before and after

The plan's rule: if TCS needs a code change, make it, report the score from before the change, and say what changed.

## Before the change (the frozen state; do not edit this part)

- Commit: `74fd1e2d69ce2f769e35e968e1d2781fa2ecc6d2`
- Date: 24 December 2026
- The code in `core/`, `ingest/` and `engine/` was frozen before the TCS PDF was opened. See [PARSER_FREEZE.md](PARSER_FREEZE.md).
- **Score on the two known TCS questions: 0 of 2 right.** No wrong number was shown.

### The two live questions, asked once each

| Question | Expected | Result |
| --- | --- | --- |
| T1: By how much did TCS's profit before tax grow in FY2026 excluding exceptional items? | 7.17%, reported 0.24%, three items added back | `refused` at gate G4: "The unit of "PROFIT BEFORE TAX" (FY2026) is not known." |
| T2: By how much did TCS's profit before tax grow in FY2026 excluding non-recurring items? | A choice, for the true reason | `needs_choice`, but for a false reason: "The notes do not describe any exceptional item as non-recurring." Note 26 does. |

T1 was answered by `openai/gpt-oss-120b`, run `6076971a7f5043408695512ca3914896`, 10:06:07 UTC. Its program chose the right cells and all three items. T2 needed no model, run `ec97f816ef4640549c31dd8c1c753f8d`, 10:07:17 UTC. Neither answer was stored.

### What worked

- Profit before tax on PDF page 2: 65,487 (FY2026) and 65,331 (FY2025).
- All three exceptional items (1,388, 2,128 and 1,010) were found by their heading, not by name.
- 252 numbers were read from the five pages. 247 passed all three checks.

| PDF page | Cells | Numbers | `value_ok` | `row_ok` | `col_ok` |
| --- | --- | --- | --- | --- | --- |
| 1 | 94 | 90 | 90 | 86 | 90 |
| 2 | 76 | 70 | 70 | 69 | 70 |
| 6 | 100 | 86 | 86 | 86 | 86 |
| 61 | 8 | 6 | 6 | 6 | 6 |
| 62 | 0 | 0 | 0 | 0 | 0 |

### What failed

1. **Unit.** The PDF draws the rupee sign as a shape, not as a letter. The text says only "( crore)", so every unit was `unknown`.
2. **Column heading.** "( crore)" was taken as part of the FY2025 heading, so gate G8 would have refused T1 even with the unit known.
3. **Notes 25 and 26.** Their text was stored without its number, because the PDF writes "26)" and its font names do not say that the number is bold.
4. **Joined rows on PDF page 1.** Total assets, total current assets and total current liabilities could not be used.
5. **Operating cash.** The row's wording was not recognised.
6. **The list of filings** left out PDF page 62, which has an image but no table.

Tests: 635 passed, 24 skipped, 17 expected failures.
