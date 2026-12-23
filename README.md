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
