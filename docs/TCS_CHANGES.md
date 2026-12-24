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

---

## After the change; TCS is no longer unseen

- Commit with the code change: `cdd443c`
- Date: 24 December 2026
- **Score on the same two questions: 2 of 2 right.** This is not a score on an unseen company, because the code was changed after looking at this filing. The score for an unseen company is the one above.

### What was changed

No company name and no row name was added to the code or the vocabulary.

| Change | Reason | Files |
| --- | --- | --- |
| "( crore)" without a currency sign takes the currency from the filing's registry entry. Without a currency there, the unit stays `unknown`. | Some PDFs draw the sign as a shape, so the text does not hold it. | `core/vocabulary.py`, `ingest/enrich.py`, `ingest/cli.py`, `ingest/store.py` |
| Text that states only a unit is never part of a column heading. | "( crore)" had made the two years look like different kinds of column. | `ingest/columns.py` |
| A note number may be written "26)", "26." or "26", and need not be bold. It must stand in the margin, left of the running text, after a blank space, and follow the note before it. Numbers of a list inside a note do not start a note. | Some PDFs do not name their bold fonts, and filings number notes in different ways. | `ingest/notes.py` |
| The list of filings names every page that has an image. | A page with notes but no table was left out. | `api/main.py` |

Not part of the reading: `scripts/save_answers.py` can now store T1 and T2. New tests are in `tests/test_drawn_signs.py`. In `tests/test_infosys.py`, one query counted the rows of every filing, so it failed once TCS was in the database. That had been hidden while the Infosys PDF was missing. It now counts Infosys rows only.

### The two live questions, asked once more

| Question | Result |
| --- | --- |
| T1 | `verified`, all eight gates pass: **7.17%**, reported 0.24%. All three items are added back, and the adjusted profit equals the printed line, 70,013. Written by `openai/gpt-oss-120b`, run `752f0d5c232b44139c6f7bbb08343542`. |
| T2 | `needs_choice`, for the true reason: "The notes describe only "Statutory impact of new Labour Codes" as non-recurring, not every exceptional item." Choices: only that item (3.50%), every exceptional item (7.17%), nothing (0.24%). No model is needed. Run `45afc2bedeb54b7fa118e4a2b06266f2`. |

Both are stored in `data/saved_answers.json`.

### What did not change

- **Infosys:** its five pages were read again with the new code into a throwaway copy. Every row and page image is identical.
- **TCS values:** the 252 numbers and their three checks are the same. Only units, headings, notes and links changed.

### Known limits, left as they are

- **Joined rows on TCS PDF page 1.** Total assets, total current assets and total current liabilities cannot be used.
- **Operating cash on TCS PDF page 6.** "Net cash flows generated from operating activities" is not recognised, so free cash flow cannot be worked out for TCS.

`tests/test_tcs.py` keeps both as expected failures.

Tests after the change: 722 passed, 4 expected failures, none skipped. `tests/test_answer.py` now expects six stored answers instead of four.
