# Attribution

Everything CellProof uses that we did not make.

## Libraries

Licences are as each package states them on PyPI or npm, checked on 24 December 2026.

### The hosted app (`requirements.txt`)

| Library | Version | Licence | Used for |
| --- | --- | --- | --- |
| FastAPI | 0.168.4 | MIT | Web server |
| Pydantic | 2.14.4 | MIT | Data shapes |
| rank_bm25 | 0.2.2 | Apache-2.0 | Searches the rows of a filing |
| Uvicorn | 0.58.0 | BSD-3-Clause | Runs the web server |
| NumPy | 2.4.6 | BSD-3-Clause, with parts under 0BSD, MIT, Zlib and CC0-1.0 | Needed by rank_bm25 |

### Preparing a filing, on a laptop only (`requirements-ingest.txt`)

| Library | Version | Licence | Used for |
| --- | --- | --- | --- |
| Docling | 2.159.1 | MIT | Finds tables in the PDF |
| pdfplumber | 0.11.11 | MIT | Second read of every number |
| pypdfium2 | 5.16.0 | BSD-3-Clause, Apache-2.0 | Page images |
| Pydantic | 2.14.4 | MIT | Data shapes |
| pytest | 9.2.0 | MIT | Tests |
| Ruff | 0.17.8 | MIT | Code checks |
| ReportLab | 5.2.0 | BSD | Small made-up PDFs for tests |
| PyTorch, CPU build | 2.16.0 | BSD-3-Clause, with parts under other open licences | Runs Docling's models |
| torchvision, CPU build | 0.29.2 | BSD | Needed by Docling's models |
| Pillow | 13.0.0 | MIT-CMU | Debug images |
| psutil | 7.2.2 | BSD-3-Clause | Memory use on Windows |

The file does not fix a version for Pydantic, pytest, Ruff and ReportLab. The versions here are the ones we tested with. HTTPX2 2.18.1 (BSD-3-Clause) is installed separately, for tests only.

### The interface (`web/package.json`)

Versions are the ones fixed in `web/package-lock.json`.

| Library | Version | Licence | Used for |
| --- | --- | --- | --- |
| react | 19.3.1 | MIT | The interface |
| react-dom | 19.3.1 | MIT | The interface |
| @types/react | 19.3.4 | MIT | Type checks (building only) |
| @types/react-dom | 19.3.0 | MIT | Type checks (building only) |
| @vitejs/plugin-react | 6.4.0 | MIT | Building only |
| typescript | 7.1.2 | Apache-2.0 | Building only |
| vite | 8.4.6 | MIT | Building only |

## AI models

| Model | By | Licence | Used for |
| --- | --- | --- | --- |
| `gemma-4-31b-it`, through the Gemini API | Google | Apache-2.0, confirmed on [Google's model page](https://huggingface.co/google/gemma-4-31B-it) | Asked first. Writes programs. |
| `openai/gpt-oss-120b`, through Groq | OpenAI | Apache-2.0, confirmed on [OpenAI's model page](https://huggingface.co/openai/gpt-oss-120b) | The backup. Writes programs. It wrote the programs in the stored answers. |
| `docling-layout-heron` | Docling project | Apache-2.0, confirmed on [its model page](https://huggingface.co/docling-project/docling-layout-heron) | Finds tables on a page, on a laptop |
| `docling-models` (TableFormer) | Docling project | CDLA-Permissive-2.0 and Apache-2.0, confirmed on [its model page](https://huggingface.co/docling-project/docling-models) | Finds the rows and columns of a table, on a laptop |

The first two never see a value from a filing's tables. Docling's models never answer questions. No model is stored in this repository. The licences above are for the models; the Gemini API and Groq also have their own terms of service.

## Filings

| Company | Document | Source |
| --- | --- | --- |
| Infosys | Consolidated financial statements FY2026 | [PDF on the Infosys website](https://www.infosys.com/investors/reports-filings/quarterly-results/2025-2026/q4/documents/consolidated/consol-fy26-annual-finstatement.pdf) |
| TCS | Consolidated financial statements FY2026 | [PDF on the TCS website](https://www.tcs.com/content/dam/tcs/investor-relations/financial-statements/2025-26/q4/IND%20AS/Consolidated.pdf) |

The filings belong to the companies. The PDFs are not in this repository. Images of five pages of each filing are, together with the numbers and notes read from them. The app shows each page with credit: the company's name and a link to the original. The screenshots in `docs/images/` show parts of these pages too.

CellProof is not connected with or approved by Infosys or TCS.

## Prior work

- **FinQA:** Zhiyu Chen and others, "FinQA: A Dataset of Numerical Reasoning over Financial Data", 2021. [arXiv:2109.00122](https://arxiv.org/abs/2109.00122)
- **PAL:** Luyu Gao and others, "PAL: Program-aided Language Models", 2022. [arXiv:2211.10435](https://arxiv.org/abs/2211.10435)
- **RSAT:** Jugal Gajjar and Kamalasankari Subramaniakuppusamy, "RSAT: Structured Attribution Makes Small Language Models Faithful Table Reasoners", 2026. [arXiv:2605.00199](https://arxiv.org/abs/2605.00199)
- **VeriFin:** Bethel Hall, Sachi Shome and William Eiers, "VeriFin: A Neurosymbolic Framework for Verifying LLM-Generated Financial Claims", 2026. [arXiv:2608.10213](https://arxiv.org/abs/2608.10213)

We used their ideas as background. No code or data from these papers is in this repository.

## Team

- **Saketh, product lead:** directed, built and deployed the working prototype, using Claude Code.
- **Syed, testing lead:** worked out the answers for 16 of the 22 test questions, and supported Saketh during the build.
- **AI tools used:** Claude and Claude Code for planning, code and review; ChatGPT for checking the test answers.

## AI tools

- **Claude** by Anthropic helped with planning and review.
- **Claude Code** by Anthropic wrote most of the code, tests and documents from the team's instructions, and helped to review them.
- **ChatGPT** by OpenAI checked the answers to all 22 test questions.
- The test questions were drafted with AI help. Six answers (D1 to D4, T1 and T2) came from our project plan, which was prepared with AI help. Syed worked out the other 16. ChatGPT checked all 22, and Claude recalculated them from the stored PDF data. **No second person checked them by hand.**
