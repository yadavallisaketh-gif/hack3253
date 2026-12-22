# Attribution

This lists what the project uses now. Add to it when something new is used.

## Libraries

| Library | Version | Licence | Used for |
| --- | --- | --- | --- |
| FastAPI | 0.168.4 | MIT | Web server |
| Pydantic | 2.14.4 | MIT | Data shapes |
| Uvicorn | 0.58.0 | BSD-3-Clause | Runs the web server |
| pytest | 9.2.0 | MIT | Tests (development only) |
| HTTPX2 | 2.18.1 | BSD-3-Clause | Tests (development only) |
| Ruff | 0.17.8 | MIT | Code checks (development only) |

## Models

- `gemma-4-31b-it` by Google, through the Gemini API. So far it is used only by `scripts/check_model.py`.

## Filings

None used yet.

## AI coding tools

- Claude Code by Anthropic wrote the Milestone 0 code, tests and documents from the team's instructions.
