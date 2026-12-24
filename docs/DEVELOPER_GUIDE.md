# Developer guide

How to run, change and test each part of CellProof. For a short introduction, read the [README](../README.md) first.

## What works today

Type a question on the home page, read the answer, and click any number to see its exact cell on the page of the filing. The Results page shows the test results once they are measured.

| Address | What it does |
| --- | --- |
| `/` | The interface: Ask and Results |
| `GET /api/health` | The status, version and first model. It does not contact the model. |
| `GET /api/documents` | The filings you can ask about |
| `POST /api/ask` | Answers a question |
| `GET /api/runs/{id}` | A saved run |
| `GET /api/cells/{id}` | One number from the filing, with its place on the page |
| `GET /api/pages/{doc_id}/{pdf_page}.png` | The image of a page |
| `GET /api/eval` | The final test results, from `eval/results/final.json`: the counts for CellProof and both baselines, the failure groups, the planted mistakes and a note. Without that file it says `{"measured": false}`. |

The Infosys data is 377 checked numbers from five pages. See [Ask a question](#ask-a-question-milestone-4).

### The second company: TCS

TCS tested CellProof on a filing that the code had never seen. It was added through `data/registry.json` only, with the code frozen ([docs/PARSER_FREEZE.md](PARSER_FREEZE.md)).

- **First result, code frozen:** 0 of 2 known questions right. The numbers were read correctly, but one question was refused because the unit was not found, and one asked for a choice with a false reason. No wrong number was shown.
- **After general fixes to the reader:** 2 of 2 right. TCS is no longer unseen, so this does not count as a test on a new company.
- **Known limits:** some balance sheet totals and the operating cash row of TCS cannot be used.

[TCS_CHANGES.md](TCS_CHANGES.md) has both results and every change. To get the PDF, run `python data/download.py tcs26c`.

## Run it on Windows

You need Python 3.11, and Node 22.12 or newer to build the interface. Open PowerShell in the main folder of the repository and run these one at a time:

```powershell
py -3.11 -m venv .venv
```

```powershell
.venv\Scripts\python -m pip install -r requirements.txt
```

```powershell
npm --prefix web ci
```

```powershell
npm --prefix web run build
```

```powershell
.venv\Scripts\python -m uvicorn api.main:app --port 8000
```

Without the two `npm` commands the website still starts, but the home page shows only the name. Restart it after the first build.

Open <http://localhost:8000>. Press Ctrl+C in PowerShell to stop the website.

## Change the interface (Milestone 5)

The interface is in `web/`: React, TypeScript and plain CSS. Keep the website running in one PowerShell window. In a second one, start the version that updates while you type, then open the address it prints:

```powershell
npm --prefix web run dev
```

Add `?state=` to the address to see each state without asking a question: `empty`, `loading`, `verified`, `warning`, `needs_choice`, `refused`, `error` or `saved`, for example <http://localhost:8000/?state=refused>. These views read `web/public/mock/` and always say "Example data". They are copies of real answers.

## Run the tests

Install the test tools once. They are not in `requirements.txt` because the hosted website does not need them. Tests of the PDF reader are left out until you also install [the laptop tools](#prepare-a-filing-milestone-1), and tests of the filings themselves are skipped until you download the PDFs.

```powershell
.venv\Scripts\python -m pip install pytest==9.2.0 httpx2==2.18.1 ruff==0.17.8
```

```powershell
.venv\Scripts\python -m pytest
```

```powershell
.venv\Scripts\python -m ruff check .
```

## Prepare a filing (Milestone 1)

This part runs on a laptop only. It reads chosen pages of a PDF and fills `data/cellproof.db` and `data/pages/`. Both are already in the repository, so you need this only to rebuild them or to add pages.

Install the tools once. This downloads about 1 GB:

```powershell
py -3.11 -m venv .venv
```

```powershell
.venv\Scripts\activate
```

```powershell
pip install torch torchvision --index-url https://download.pytorch.org/whl/cpu
```

```powershell
pip install -r requirements.txt -r requirements-ingest.txt httpx2==2.18.1
```

Get the PDF. If the website blocks the download, the command prints a link and the exact place to save the file:

```powershell
python data/download.py infy26c
```

Read the pages. The first run also downloads Docling's models. Each page then takes about 20 seconds and up to 1.5 GB of memory:

```powershell
python -m ingest.cli --doc infy26c --pages demo
```

Use `--pages 2,3` for chosen PDF pages or `--pages all` for the whole filing. Running it again replaces a page and never doubles it.

Check the result:

```powershell
pytest -q
```

```powershell
ruff check .
```

### After a change to the vocabulary

The name of each cell's measure is stored in the database. After a change to `core/vocabulary.py`, name the stored cells again. No PDF is needed. The first command only shows what would change:

```powershell
python -m scripts.update_metrics
```

```powershell
python -m scripts.update_metrics --write
```

It writes only the column `metric`, compares every column before and after, and undoes everything if another column would change.

### How each number is checked

Docling reads the tables. Then every number is read a second time from the printed page:

| Check | Question |
| --- | --- |
| `value_ok` | Does the text inside the cell's box give the same number? |
| `row_ok` | Do the words to the left match the row's label? |
| `col_ok` | Does the heading above show the year the cell claims? |

`debug/infy26c/3.png` shows PDF page 3 with a box around each number: green when all three pass, red otherwise. Debug images stay on your computer.

A dash is stored as a dash with no value, never as 0. If a year or unit is not clear, it is stored as `unknown`.

## How a calculation is checked (Milestone 2)

The AI model will write a short program that names cells but never contains a number:

```text
adjusted = add_back(base=cell("infy26c:p3:t1:r20:c3"), items=[cell("infy26c:p3:t1:r19:c3")])
answer = growth_pct(current=adjusted, previous=cell("infy26c:p3:t1:r20:c4"))
```

`engine/calculator.py` reads the program piece by piece and does the sums itself. It never runs the text as code. The program is refused, with a reason, if any check fails:

| Gate | What it checks |
| --- | --- |
| G1 | No typed numbers and no operators such as `+` or `/` |
| G2 | Every cell exists, holds a value and was found for this question |
| G3 | Only the nine allowed functions, used correctly, in a small program |
| G4 | Currency and scale are known and the same |
| G5 | Years are known and fit: one year apart for growth, the same year for shares |

The functions in `engine/functions.py` also refuse sums that mix different measures or add back the same item twice.

## From a question to a program (Milestone 3)

1. **Rules read the question** (`engine/intent.py`). They find the year, the measure and what to leave out. They refuse at once, with no AI call, if the filing cannot answer.
2. **Search finds the rows** (`engine/retrieve.py`): about 25 rows and the notes linked to them.
3. **The AI model writes a program** (`engine/planner.py`). It sees ids, labels, years and whether a cell has a value. It never sees a value, and every digit in a note is replaced by `#`.
4. **The calculator checks and runs it.** If a check fails, the model gets one more try. Then the question is refused.

See the prompt for a question. This does not call the AI model:

```powershell
.venv\Scripts\python scripts\try_question.py "What was revenue in FY2026?" --show-prompt
```

Ask for real. This needs your Gemini API key, see [below](#check-your-gemini-api-key):

```powershell
.venv\Scripts\python scripts\try_question.py "What was revenue in FY2026?"
```

Gemma is asked first. If its service fails, for example because it is overloaded or takes more than 30 seconds, the backup model on Groq answers instead, and the output says so. The backup needs `GROQ_API_KEY`. A wrong program never causes a switch. To use one service only, add `--service gemini` (which waits up to 90 seconds) or `--service groq`. Every AI attempt is also saved in the folder `runs/`, which stays on your computer.

## Ask a question (Milestone 4)

Set your key ([see below](#check-your-gemini-api-key)) and start the website in one PowerShell window. Then open a second window in this folder:

```powershell
$body = @{ doc_id = "infy26c"; question = "By how much did profit before tax grow in FY2026 excluding exceptional items?" } | ConvertTo-Json
```

```powershell
Invoke-RestMethod http://localhost:8000/api/ask -Method Post -ContentType "application/json" -Body $body | ConvertTo-Json -Depth 8
```

The `status` is one of these:

| Status | Meaning |
| --- | --- |
| `verified` | Every check passed |
| `warning` | The figure is right as printed, but read the warning beside it |
| `needs_choice` | The question has more than one meaning. Send one of the `choices` back. |
| `refused` | CellProof will not show a number, and says why |

Three more checks run after the sums:

| Gate | What it checks |
| --- | --- |
| G6 | Footnotes, exceptional items, restated years, and figures that disagree |
| G7 | Every number, row label and column heading was confirmed when the page was read twice |
| G8 | The program answers what was asked: the same measure, year and kind of sum |

**Which model answers.** Gemma is asked first and gets about 30 seconds. If its service fails, the model on Groq is asked, but only when `GROQ_API_KEY` is set. If both fail, a demo question gets its stored answer, marked `saved_answer: true` with its date. Any other question gets an error, never an invented answer. To ask the faster Groq model first:

```powershell
$env:MODEL_ORDER = "groq,gemini"
```

**Stored answers.** They are in `data/saved_answers.json`. Make them again from real runs after any change to the data, the checks or the prompt. This takes about five minutes:

```powershell
.venv\Scripts\python scripts\save_answers.py
```

**Saved runs.** Each question is saved in `data/runs.db`, which stays on your computer. Set `RUNS_DB` to use another file.

## Check your Gemini API key

Set the key for this PowerShell window only. Paste your own key between the quotes:

```powershell
$env:GEMINI_API_KEY = "your-key-here"
```

```powershell
.venv\Scripts\python scripts\check_model.py
```

A line starting with `OK` means the key and model work. A line starting with `FAILED` says what went wrong. The script never prints your key.

Never put your key in a file that goes to GitHub, or in a chat.

## Run it with Docker (optional)

```powershell
docker build -t cellproof .
```

```powershell
docker run --rm -p 8000:8000 cellproof
```

The app starts without any key, but then it can only refuse, ask, or give stored answers. To pass on the keys set in this PowerShell window, add `-e GEMINI_API_KEY -e GROQ_API_KEY` before `cellproof`.

## Licence

MIT, see [LICENSE](../LICENSE). Tools and sources are listed in [ATTRIBUTION.md](../ATTRIBUTION.md).
