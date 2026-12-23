# Attribution

This lists what the project uses now. Add to it when something new is used.

## Libraries

| Library | Version | Licence | Used for |
| --- | --- | --- | --- |
| FastAPI | 0.168.4 | MIT | Web server |
| Pydantic | 2.14.4 | MIT | Data shapes |
| Uvicorn | 0.58.0 | BSD-3-Clause | Runs the web server |
| rank_bm25 | 0.2.2 | Apache-2.0 | Searches the rows of a filing |
| NumPy | 2.4.6 | BSD-3-Clause | Needed by rank_bm25 |
| pytest | 9.2.0 | MIT | Tests (development only) |
| HTTPX2 | 2.18.1 | BSD-3-Clause | Tests (development only) |
| Ruff | 0.17.8 | MIT | Code checks (development only) |
| Docling | 2.159.1 | MIT | Finds tables in the PDF (laptop only) |
| PyTorch and torchvision, CPU build | 2.16.0 and 0.29.2 | BSD-3-Clause | Runs Docling's models (laptop only) |
| pdfplumber | 0.11.11 | MIT | Second read of every number (laptop only) |
| pypdfium2 | 5.16.0 | BSD-3-Clause, Apache-2.0 | Page images (laptop only) |
| Pillow | 13.0.0 | MIT-CMU | Debug images (laptop only) |
| psutil | 7.2.2 | BSD-3-Clause | Memory use on Windows (laptop only) |
| ReportLab | 5.2.0 | BSD | Small test PDFs (tests only) |

## Models

- `gemma-4-31b-it` by Google, through the Gemini API. It writes programs and never sees a filing value.
- `openai/gpt-oss-120b` by OpenAI (Apache-2.0), on Groq. The backup model. It was tested with three demo questions on 23 December 2026.
- `docling-layout-heron` (Apache-2.0) and `docling-models` (CDLA-Permissive-2.0) by the Docling project, from Hugging Face. They find tables on a laptop. They never answer questions and are not in this repository.

## Filings

- Infosys, "Consolidated financial statements FY2026", from the [Infosys investor website](https://www.infosys.com/investors/reports-filings/quarterly-results/2025-2026/q4/documents/consolidated/consol-fy26-annual-finstatement.pdf). The PDF is not in this repository. Five page images and the numbers read from those pages are.

## AI coding tools

- Claude Code by Anthropic wrote the Milestone 0 code, tests and documents from the team's instructions.
- Claude Code also wrote the Milestone 1 code and tests from the team's instructions.
- Claude Code also wrote the Milestone 3 code and tests from the team's instructions.
