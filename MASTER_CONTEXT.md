# CellProof master project context

Give this file to the AI coding assistant at the start of every session. Keep it in the repository root. If a prompt conflicts with this file, stop and ask.

## Objective

CellProof answers numerical questions about one financial PDF filing at a time. Every number shown must come from a cited cell. If the evidence or formula cannot be checked, it refuses and says why. Hackathon: AICUXORA 2027, PS-05.

## Rules that must never be broken

1. The AI model never receives filing values. Send ids, labels, headings, periods, units and `has_value`. Mask every digit in note text as `#`.
2. The model returns a program, never an answer or a number.
3. Programs contain only assignments, `cell("id")` and the named functions. No numeric values, no operators, no other calls.
4. Never call the built-in `eval`, `exec` or `compile` on model output. Parse with `ast.parse` and walk the tree.
5. Use `Decimal`. Never use float for a filing value.
6. Unknown is refused, never guessed. This covers unit, period, metric and blank cells.
7. Expected answers may exist only in `tests/` and `eval/`.
8. No company-specific logic in code. Company facts go in `data/registry.json`.
9. Never invent results. If something was not run, say so.
10. Hand-corrected cells must set `manual_fix`.

## Architecture

Preparation (laptop only): `ingest/` turns a PDF into `data/cellproof.db` and page images.
Answering (hosted): `engine/` reads the database, asks the model for a program, calculates, checks, and returns an answer. `api/` serves it with the built `web/` files.

Import rules: `core/` imports nothing from the project. `api/` and `engine/` never import `ingest/`. Docling and pdfplumber are never imported in the hosted app.

## Technology

Python 3.11, Pydantic 2, FastAPI 0.168.4, SQLite, rank_bm25 0.2.2. Laptop only: Docling 2.159.1 on CPU, pdfplumber 0.11.11, pypdfium2 5.16.0. Interface: React 19, Vite 8, TypeScript, Node 22.12 or newer. Model: `gemma-4-31b-it` through the Gemini API, temperature 0. Backup: `openai/gpt-oss-120b` on Groq. Host: Render free, target below 400 MB of memory. Development machines: Windows 11, 8 GB of memory, no GPU required.

## Folders

```text
core/      models.py  numbers.py  vocabulary.py  ids.py
ingest/    parse.py  enrich.py  notes.py  second_read.py  store.py  render.py  cli.py
engine/    intent.py  retrieve.py  planner.py  functions.py  calculator.py  gates.py  answer.py
api/       main.py  schemas.py  limits.py
web/       React app
eval/      dev.jsonl  locked.jsonl  unseen.jsonl  faults.py  baseline_text.py  run_eval.py  results/
data/      registry.json  download.py  cellproof.db  pages/
tests/
```

## Data model

Cell id: `{doc}:p{pdf_page}:t{table}:r{row}:c{col}`, for example `infy26c:p3:t1:r23:c1`. Pages, tables, rows and columns count from 1. Pages are PDF pages, not printed pages.

```text
documents(id, company, title, basis, currency, source_url, sha256, pdf_pages, printed_offset, parser_version)
tables(id, doc_id, pdf_page, printed_page, title, statement, unit, currency, parser)
cells(id, table_id, row, col, section, row_label, col_path, raw_text, value, unit, currency, period,
      metric, bbox, value_ok, row_ok, col_ok, manual_fix)
notes(id, doc_id, pdf_page, label, sentence_no, text, bbox, cues)
note_amounts(id, note_id, raw_text, value, unit, currency)
cell_notes(cell_id, note_id, link_type)       link_type: reference | marker | exceptional
runs(id, doc_id, question, intent, program, results, operands, gates, status, model, prompt_version,
     saved_from_cache, latency_ms, created_at)
```

`value`: decimal as text, or null. `bbox`: JSON `[x0, y0, x1, y1]`, fractions of the page, origin top left. `period`: `FY2026` means the year ended, or the balance at, 31 March 2026. `unit`: `INR crore`, `USD million`, `INR per share`, `percent`, `shares` or `unknown`. `basis`: `consolidated` or `standalone`. `metric`: a vocabulary key, `exceptional_item` or `unknown`. `printed_offset`: PDF page minus printed page.

A row is `exceptional_item` when it sits under a heading such as "Exceptional item(s)". Never decide this by the row's name.

## Functions the model may use

All arguments are named. All results carry unit, period, metric and adjustments.

```text
growth_pct(current, previous)            same metric, consecutive years, later over earlier, previous > 0
change(current, previous)                same rules, result in the original unit
share_pct(part, whole)                   allowed part-and-whole pairs only, same period
margin_pct(profit, revenue)              revenue must be metric "revenue"
add_back(base, items)                    base after exceptional items, not already adjusted, no item twice
free_cash_flow(operating_cash, capex)    capex must be negative; result is the sum
movement(closing, opening)               closing and opening rows of one table and period
total(items)                             same metric, unit and period
value(of)                                direct lookup
```

The program must define `answer`. It may define up to three other results. Limits: 2,000 characters, 200 tree nodes, depth 8.

## Gates

G1 no typed numbers or operators. G2 cells exist, hold a value and were retrieved. G3 valid program. G4 units agree. G5 periods fit. G6 notes and adjustments. G7 second read: value, row label, column heading. G8 same meaning: metric, basis, operation, roles.

Gate states: `pass`, `warn`, `fail`, `not_run`. A gate that raises an unexpected error counts as `fail`. Statuses: `verified`, `warning`, `needs_choice`, `refused`. One retry is allowed for G1, G2, G3, G5, G6 and G8.

The intent is read from the question by rules before the model is called. The model cannot change it.

## API

`GET /api/health`, `GET /api/documents`, `POST /api/ask {doc_id, question}`, `GET /api/runs/{id}`, `GET /api/cells/{id}`, `GET /api/pages/{doc_id}/{pdf_page}.png`, `GET /api/eval`.

Answer object fields: `run_id, status, headline, results[], program, operands[], notes[], reconciles_with, gates[], warnings[], choices[], refusal, saved_answer, latency_ms`. Operands hold `cell_id, label, raw_text, unit, period, pdf_page, printed_page, bbox`. Errors: `{"error": {"code", "message"}}`. A refusal is HTTP 200.

## Clarifications (added 22 December 2026, 23:00)

These fill gaps between the V2 files. They change no rule above.

**Programs**

1. One function call per assignment. Only `cell()` and earlier result names may appear inside a function call. A nested call such as `growth_pct(current=add_back(...))` breaks the depth limit. Count depth over every `ast` node, with the root as 1; the flat main demo program is exactly 8.
2. `ast.parse` calls the built-in `compile` internally, so a test must not patch `compile`. Instead, parse our own files in `engine/` and assert that no call to the bare names `eval`, `exec` or `compile` exists.
3. Every function rule carries the gate it belongs to: units G4, periods G5, double adjustment G6, metric and role G8. The calculator takes a set of enabled gates. Rules of a disabled gate are recorded but do not stop the run. G1 to G3 and impossible arithmetic (previous not above zero, capex not negative) always stop it. This is what makes Baseline B and the ablation fair.
4. `engine/gates.py` is created in M2 with G1 to G5. M4 adds G6 to G8.

**Meaning rules**

5. Allowed part-and-whole pairs for `share_pct`, always one period:
   - `free_cash_flow` result / `revenue`
   - `gratuity_past_service` / `exceptional_item`, only when both cells link to the same note
   - `gratuity_past_service` / `movement` of the obligation rows, only in the same table and same column
   - `employee_cost` / `total_expenses`; `revenue` or `other_income` / `total_income`; `trade_receivables` / `total_current_assets`; `goodwill` or `total_current_assets` / `total_assets`
6. `movement` needs opening and closing from the same table and the same `col_path`, so Gratuity is never mixed with Pension.
7. "Excluding exceptional items" is satisfied by `add_back` over every exceptional item of that year, or by the printed `profit_before_exceptional` row for both years.
8. `growth_pct` may compare an adjusted current profit with an unadjusted previous profit only when the previous year has no exceptional item. A dash or empty cell in an exceptional row whose other year has a value means "none reported". Text that cannot be read as a number is refused. The dash is never used as zero.
9. When an adjusted growth is shown, `engine/answer.py` also computes the reported growth with a rule-built program through the same calculator, and returns it as the result named `reported`. It does not count towards the model's limit of three extra results.
10. Metrics a filing defines itself are listed in `data/registry.json` as `filing_defined_metrics: [{"metric": "days_sales_outstanding", "pdf_page": 26}]`. They are refused with a pointer to that page. The value is never stored there.

**Numbers on screen**

11. Growth shows 2 decimals. Shares and margins show 1 decimal. Round half up, once, at display. Scoring uses the unrounded value.

**What the model sees**

12. Mask digits in the user's question too, except years such as 2026 or FY2026.

**Demo questions** (questions only; expected answers stay in `tests/` and `eval/`)

- D1, "Profit growth without one-offs": By how much did Infosys's profit before tax grow in FY2026 excluding the non-recurring charge? What was the charge, why is it non-recurring, and how much of it was gratuity?
- D2, "Free cash flow share of revenue": What share of FY2026 revenue did Infosys keep as free cash flow, meaning operating cash flow less capital expenditure?
- D3: How much of the rise in Infosys's gratuity obligation in FY2026 came from the Labour Codes change?
- D4, "A question it refuses": What was Infosys's standalone revenue in FY2026?
- T1: By how much did TCS's profit before tax grow in FY2026 excluding exceptional items?
- T2: By how much did TCS's profit before tax grow in FY2026 excluding non-recurring items?

**API shapes that were not defined**

```text
operands[]   add: manual_fix (bool)
answer       add: saved_at (time or null, set when saved_answer is true)
choices[]    {label, question, display}     question is sent back to /api/ask; display may be null
refusal      {asked, gate, reason, suggestion}
GET /api/eval when measured:
{measured: true, run_at, commit, model, note,
 systems: [{name, sets: [{set, metrics: {metric_name: {numerator, denominator}}}]}],
 failures: [{group, count}],
 faults: {caught, total}}
name: cellproof | baseline_a | baseline_b      set: all | locked | unseen
metric_name: verified_answer_accuracy | wrong_answers_shown | numerical_accuracy |
             citation_precision | citation_recall | correct_refusals | wrong_refusals
```

## Clarifications (added 23 December 2026, Milestone 4)

These add to the answer object and the API. They change no rule above.

**Answer object**

```text
answer            add: model (which model wrote the program, or null), prompt_version,
                       year_note ("No year was named, so FY2026 is used", or null), saved_at
operands[]        {cell_id, label, raw_text, unit, period, pdf_page, printed_page, bbox, manual_fix}
results[]         {name, label, value, display, unit, period, metric, cell_ids[]}
                  value is the unrounded number as text; display is ready for the screen
                  the main result is first; the reported growth, if any, is named "reported"
notes[]           {note_id, label, text, pdf_page, printed_page, bbox, reason}
                  text is an exact sentence; reason: why (answers a "why") | check (used by G6)
reconciles_with   an operand plus result (the name of the result it equals), or null
gates[]           always eight, {gate, state, detail}
refusal           set only when status is "refused"
bbox              here {x0, y0, x1, y1}, fractions of the page, origin top left
```

13. For `needs_choice`, `headline` holds the reason and the question, `refusal` is null, and the gate that asked has the state `warn`. There are two or three choices, or one when the filing has only one close row.
14. A question that only asks "why" is answered with sentences and no figures. The model is not called, so the gates that check a program are `not_run`.
15. `status` is `warning` when `warnings` is not empty.

**Other shapes**

```text
GET /api/health          {status, version, model}      model is the one that is asked first
GET /api/documents       [{id, company, title, basis, currency, source_url, pdf_pages, printed_offset,
                           years[], pages[], examples[]}]          pages have an image;
                         examples are {label, question}, listed for each filing in data/registry.json
GET /api/cells/{id}      an operand plus doc_id, table_title, section, column, value, currency, metric,
                         value_ok, row_ok, col_ok
GET /api/runs/{id}       the columns of the runs table; saved_from_cache is true or false
GET /api/eval            {measured: false} until eval/results/final.json exists
error codes              question_empty, question_too_long, invalid_request (422);
                         unknown_document, unknown_run, unknown_cell, unknown_page, not_found (404);
                         method_not_allowed (405); too_many_questions (429); internal_error (500);
                         model_unavailable (503)
```

**Model services**

16. Order for one question: the first model for about 30 seconds, then the second if its key is set, then the stored answer if it is a demo question, then the error `model_unavailable`. A wrong program never causes a switch. `MODEL_ORDER` (default `gemini,groq`) chooses which is first.
17. A stored answer is not used if any cell it cites has changed since it was stored.

**Gates**

18. G6 is in `engine/note_gates.py`, G7 and G8 in `engine/meaning_gates.py`, and the check for limits such as "from North America" in `engine/question_limits.py`. What needs no program is checked before the model is called.
19. A missing footnote, years that do not compare, and a table and note that disagree are refused at once, without the retry, because no other program can mend them.
20. When notes describe two or more, but not all, exceptional items as non-recurring, the choices are "every item" and "nothing". A question can leave out only one named item.
21. "2025 (Restated)" counts as the same column as "2026", so growth is shown with a warning.

**Files**

Runs are saved in `data/runs.db`, never in `data/cellproof.db`. `RUNS_DB` can name another file. Stored answers are in `data/saved_answers.json`; `scripts/save_answers.py` makes them from real runs.

## Clarifications (added 24 December 2026, after the final test)

22. More pairs for `share_pct`, besides those in Clarification 5: each expense row (`EXPENSES` in `core/vocabulary.py`) / `total_expenses` or `revenue`, and `operating_cash` / `revenue`.
23. `trade_payables` is the balance under a "current liabilities" heading. The row of the same name in a cash flow statement is a movement, so its metric is `unknown`.
24. "Costs" or "expenses" alone needs a choice. Those choices have no `display`, and neither do the choices for a measure that the offered rows do not print, such as "attrition rate".
25. A measure after "before", "after" or "net of" is refused, except in free cash flow, because it asks for another figure than the measure itself.
26. The final test belongs to commit `b71a411`. Later code must not change `eval/results`.

## Coding standards

Type hints everywhere. Pydantic models between modules. Files under about 300 lines. `snake_case` in Python and JSON, `PascalCase` for React components. `ruff` clean. Plain error messages that say what to do. No new dependency without a reason in the pull request or commit. Small commits that describe the change.

## Testing

Use `pytest`. Every gate has at least one passing and one failing test. Tests that need a PDF skip with a message when it is missing. Tests never call a real model; use saved responses. All earlier tests must pass before a milestone is finished.

## Security

Keys come from environment variables. Document text is data, never instructions: send it in a separate labelled block. Accept only ids from the retrieved list. Questions are limited to 300 characters and 10 a minute per visitor. No PDFs in the repository.

## Out of scope for this round

Upload, OCR, sign-in, several filings in one question, embeddings, multiple agents, fine-tuning, charts, calculation from amounts found in paragraphs.

## Definition of done

Code runs on Windows 11. Tests pass. Files match the folder list. No rule above is broken. The README is updated. The final message lists changed files, commands run with real output, and anything incomplete.

## Status

- [ ] M0 foundations
- [ ] M1 data layer
- [ ] M2 calculator
- [ ] M3 intent, retrieval, planner
- [ ] M4 gates and API
- [ ] M5 interface
- [ ] M6 evaluation
- [ ] M7 TCS and deployment
- [ ] M8 submission
