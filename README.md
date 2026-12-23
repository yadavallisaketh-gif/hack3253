# CellProof

**No cell, no number.**

CellProof will answer questions about the numbers in one financial PDF filing at a time. Every number it shows must come from a cited cell in the filing. If the evidence cannot be checked, it refuses and says why.

Built for AICUXORA 2027, problem statement PS-05.

## What works today

Milestone 0 only: a home page and a health check. It cannot answer questions yet.

| Address | What it shows |
| --- | --- |
| `/` | The home page |
| `/api/health` | The status, version and model name. It does not contact the model. |

Milestone 1 adds the data behind it: 377 checked numbers from five pages of one filing. The website does not use them yet. See [Prepare a filing](#prepare-a-filing-milestone-1).

Milestone 2 adds the calculator that works with those numbers. The website does not use it yet. See [How a calculation is checked](#how-a-calculation-is-checked-milestone-2).

Milestone 3 adds the step from a question to a program. The website does not use it yet. See [From a question to a program](#from-a-question-to-a-program-milestone-3).

## Run it on Windows

You need Python 3.11. Open PowerShell in this folder and run these one at a time:

```powershell
py -3.11 -m venv .venv
```

```powershell
.venv\Scripts\python -m pip install -r requirements.txt
```

```powershell
.venv\Scripts\python -m uvicorn api.main:app --port 8000
```

Open <http://localhost:8000>. Press Ctrl+C in PowerShell to stop the website.

## Run the tests

Install the test tools once. They are not in `requirements.txt` because the hosted website does not need them.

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

This part runs on a laptop only. It reads chosen pages of a PDF and fills `data/cellproof.db` and `data/pages/`. Both are already in the repository, so you need this only to rebuild them or to add pages. Questions still cannot be answered; that comes later.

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

Checks G6 to G8 come in Milestone 4. Until then a program can pass even if it forgets to leave out an exceptional item.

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

## Licence

MIT, see [LICENSE](LICENSE). Tools and sources are listed in [ATTRIBUTION.md](ATTRIBUTION.md).
