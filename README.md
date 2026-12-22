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
