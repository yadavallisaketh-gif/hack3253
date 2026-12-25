# CellProof

**No cell, no number.**

CellProof answers questions about the numbers in a company's financial filing, and every number it shows opens the exact cell it came from. If it cannot check the evidence, it shows no number and says why.

**Try it: <https://cellproof.onrender.com>** (the first visit can take about a minute, because the free server sleeps when nobody uses it)

Built for AICUXORA 2027, problem statement PS-05.

![An answer beside page 3 of the Infosys filing, with the cells it used highlighted](docs/images/infosys-answer.png)

*The main question, answered. Right: PDF page 3 of the Infosys consolidated financial statements FY2026, with the cited cells highlighted.*

## Try this first

1. **Open the [live link](https://cellproof.onrender.com)** and keep "Infosys" as the filing. Click **Profit growth without one-offs**. It asks:
   > By how much did Infosys's profit before tax grow in FY2026 excluding the non-recurring charge? What was the charge, why is it non-recurring, and how much of it was gratuity?
2. **Read the answer.** Profit before tax grew **9.77%** without the charge, and 6.35% as reported (Infosys, PDF page 3). The charge was ₹1,289 crore (Infosys, PDF page 3), and 93.8% of it was gratuity (Infosys, PDF pages 3 and 45). The reason is quoted word for word from the notes (Infosys, PDF page 41).
3. **Click 1,289 under "Built from".** The page of the filing opens beside the answer, with that cell outlined. Every number works this way.

If the AI services are busy, you see a stored answer to the same question. It is labelled "Saved answer" with its date.

Then click **A question it refuses**:

![CellProof refuses to give Infosys's standalone revenue and says why](docs/images/infosys-refusal.png)

*The filing has only consolidated figures, so a question about standalone revenue gets a reason and no number. Right: Infosys, PDF page 3.*

## How it works

The AI chooses **which cells** to use and **which sum** to do. It never sees the values and never does the sum.

```mermaid
flowchart TD
    subgraph laptop["Prepared once, on a laptop"]
        pdf["PDF filing"] --> docling["Docling finds the tables"]
        docling --> second["Every number is read<br/>a second time from the page"]
        second --> db[("cellproof.db<br/>and page images")]
    end

    q["Your question"] --> rules["Fixed rules read the question"]
    rules -- "cannot be answered" --> refuse["Refused, with the reason"]
    rules -- "more than one meaning" --> choice["You choose the meaning"]
    rules -- "clear" --> search["Search finds the rows and notes"]
    db --> search
    search -- "figure not found" --> refuse
    search -- "only asks why" --> quote["Sentences quoted from the notes"]
    search --> prompt["Prompt with the values hidden"]

    prompt --> gemma["1st AI model: gemma-4-31b-it"]
    gemma -- "service fails, or no reply<br/>in about 30 seconds" --> gpt["2nd AI model:<br/>openai/gpt-oss-120b"]
    gpt -- "service fails too" --> stored{"Is there a stored answer<br/>to this question?"}
    stored -- "yes" --> saved["Stored answer,<br/>labelled with its date"]
    stored -- "no" --> error["Error message, no number"]

    gemma --> program["A short program<br/>that names cells"]
    gpt --> program
    program --> calc["Our calculator runs it<br/>Checks G1 to G5"]
    db --> calc
    calc --> meaning["Checks G6 to G8"]
    meaning -- "pass" --> answer["Answer, with its cells"]
    calc -- "fail" --> retry{"Can a second try help?"}
    meaning -- "fail" --> retry
    retry -- "yes, once" --> prompt
    retry -- "no" --> refuse
```

- **Order of the models:** Gemma is asked first, then gpt-oss on Groq if its key is set. The setting `MODEL_ORDER` can swap them. Only a failed service causes a switch, never a wrong program.
- **Stored answers** exist for nine known questions. They come from real runs and are used only when no AI service answers. One is not used if a cell it cites has changed.
- **The code:** `ingest/` prepares a filing, `engine/` answers, `api/` is the web server and `web/` is the page you see.

These two lines of the stored program work out the profit growth above. They name cells and hold no numbers from the filing:

```text
adj_profit = add_back(base=cell("infy26c:p3:t1:r20:c3"), items=[cell("infy26c:p3:t1:r19:c3")])
answer = growth_pct(current=adj_profit, previous=cell("infy26c:p3:t1:r20:c4"))
```

### The eight checks

| Check | Name in the app | What it makes sure of |
| --- | --- | --- |
| G1 | No typed numbers | The AI wrote no number and no operator such as `+` or `/`. |
| G2 | Every cell exists | Each cell is real, holds a value and was found for this question. |
| G3 | Valid program | The program is small and uses only our nine functions, in the right way. |
| G4 | Units agree | Currency and scale are known and the same. |
| G5 | Years fit | The years are known and fit the sum, such as one year apart for growth. |
| G6 | Notes and one-off items | Footnotes, one-off items, restated years and figures that disagree lead to a warning, a choice or a refusal. |
| G7 | Second read of the page | The value, row label and column heading of each cell were confirmed by the second read. |
| G8 | Same meaning as the question | The program answers what was asked: the same measure, year and kind of sum. |

### What the AI sees

| It sees | It never sees |
| --- | --- |
| Your question, with digits hidden except years | Any value from the filing's tables |
| Row labels, headings, years, units and cell ids | The PDF or the page images |
| Whether a cell has a value: yes or no | The result of the sum |
| Sentences from linked notes, with every digit shown as `#` | The figures inside those sentences |

## Run it on Windows

You need Git, Python 3.11, and Node 22.12 or newer. In PowerShell, run these one at a time:

```powershell
git clone https://github.com/yadavallisaketh-gif/hack3253.git
```

```powershell
cd hack3253
```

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

Open <http://localhost:8000>. No key is needed: without one you get the stored answers, choices and refusals. To ask other questions, [set your own keys](docs/DEVELOPER_GUIDE.md#check-your-gemini-api-key).

**Run the tests.** Press Ctrl+C to stop the website, then:

```powershell
.venv\Scripts\python -m pip install pytest==9.2.0 httpx2==2.18.1 ruff==0.17.8
```

```powershell
.venv\Scripts\python -m pytest
```

Some tests are skipped here because they need the PDFs, which are not in this repository. The [developer guide](docs/DEVELOPER_GUIDE.md) explains how to get them, and how to add pages, change the interface and use Docker.

## Results

**On this test, the simple comparison system (Baseline A) got more questions right than CellProof: 12 of 14 against 9 of 14.** CellProof showed no wrong number. Baseline A showed two.

The final test was run once, on 24 December 2026, with `openai/gpt-oss-120b` on Groq. It paused when Groq's free limit ran out and continued from the saved file. No finished question was asked again.

- **Baseline A** searches the page text and lets the same model calculate. It cites no cells, so only its number and its decision to answer or not are checked. That is an easier test than CellProof's.
- **Baseline B** is CellProof's first program with checks G4 to G8 off and no second try.

| Measure (all 14 questions) | CellProof | Baseline A | Baseline B |
| --- | --- | --- | --- |
| Verified answer accuracy | 9 of 14 | **12 of 14** | 9 of 14 |
| Wrong answers shown (lower is better) | **0 of 14** | 2 of 14 | **0 of 14** |
| Numerical accuracy | 8 of 11 | **11 of 11** | 9 of 11 |
| Citation precision | 18 of 18 | not compared | 20 of 20 |
| Citation recall | 18 of 23 | not compared | 20 of 23 |
| Correct refusals (any reply without a number) | 3 of 3 | 1 of 3 | 3 of 3 |
| Wrong refusals (lower is better) | 3 of 11 | **0 of 11** | 2 of 11 |

| Verified answer accuracy by set | CellProof | Baseline A | Baseline B |
| --- | --- | --- | --- |
| Locked (Infosys) | 5 of 10 | **9 of 10** | 6 of 10 |
| TCS | **4 of 4** | 3 of 4 | 3 of 4 |
| Both, without T1 and T2, which were known in advance | 7 of 12 | **11 of 12** | 8 of 12 |

#### What CellProof got wrong

All five failures were on Infosys. In none of them did it show a number.

| Question | Should have | CellProof |
| --- | --- | --- |
| L1: communication expenses | answered 603 crore | refused: it did not recognise the measure, although it named the right row as the closest |
| L5: sub-contractor cost as a share of total expenses | answered 10.88% | refused, for the same reason |
| L7: operating cash flow as a share of revenue | answered 19.02% | refused: check G8 blocked a correct program |
| L9: employee attrition rate | refused | asked the user to choose a row |
| L10: "How much did costs go up?" | asked which cost | refused |

Baseline A's two wrong answers were L10 and T2. Both questions can be read in more than one way, and it gave one number without asking.

#### Did the checks help?

The same first programs, with checks switched off:

| | G4 to G8 off | G6 and G8 off | All on |
| --- | --- | --- | --- |
| Verified answer accuracy | 9 of 14 | 9 of 14 | 9 of 14 |
| Wrong answers shown | 0 of 14 | 0 of 14 | 0 of 14 |
| Wrong refusals | 2 of 11 | 2 of 11 | 3 of 11 |

**On these questions the checks did not stop any wrong number, because the model's programs contained none.** Turning them on lost L7 and gained T2.

This comparison is weaker than it looks. The model was asked on only 9 of the 14 questions. CellProof stopped before asking it on L1, L5, L9, L10 and T2. For the first four, it did not recognise the measure, and that test stayed on in every column and in Baseline B. For T2, a check that is off in those versions and in Baseline B stopped CellProof, so they had no program to run and were counted as refusing.

*The wording of the note in `final.json` was corrected after the test. It first said that CellProof stopped early on 1 question, counting only T2; the right number is 5. No count changed.*

In a separate test we planted 120 mistakes in 11 correct programs, and all 120 were caught. We chose those mistakes ourselves, so this shows that the checks work on mistakes we thought of, not how often a model makes them.

#### What this does not show

- It does not show that CellProof is more accurate than a simple system. Here it was less accurate.
- It does not show that the checks reduce wrong answers from this model.
- It does not show how CellProof does on other companies, other pages or other models. Fourteen questions and one run are too few for that.
- TCS was not unseen, and T1 and T2 were known in advance (see below).

Every reply and score is in [`eval/results`](eval/results).

#### After the test

**The score was not measured again. It stays 9 of 14.** After the test we fixed faults that it had shown us, so nothing below counts as a result.

- **More row names.** CellProof now knows the ordinary expense rows of both filings, such as communication expenses, travel expenses, sub-contractor cost and other expenses, and also trade payables and total tax expense.
- **More shares.** Each expense row can be a share of total expenses or of revenue, and operating cash flow can be a share of revenue.
- **"Costs" alone asks which cost.** It offers rows to choose from and shows no number.
- **No figure beside a guess.** When no row prints the measure asked for, such as cost of revenue, the rows it offers no longer show their figures.
- **Two checks are stricter.** "Profit before finance cost" used to be answered with the finance cost itself. It is now refused. A question about tax *paid* is not answered with the tax expense.
- **The stored cells.** Only the measure name of 26 cells changed. No value, label, unit, year or place did.

The model was not asked any question again. The employee attrition rate (L9) still leads to a choice of rows instead of the plain refusal the test wanted.

To rebuild the figures of the final test, use the code from before this fix, commit `b71a411`. No AI is called:

```powershell
git checkout b71a411
```

```powershell
.venv\Scripts\python -m eval.run_eval --rebuild final
```

Afterwards, `git switch -` brings you back. With newer code, some saved programs give another outcome. That is not a new result.

### How the test is made

| Set | Questions | Purpose |
| --- | --- | --- |
| Practice | 8 | Finding faults while building. Never reported as the result. |
| Locked | 10 | The final test, on Infosys |
| TCS | 4 | The final test, on a second company |

- The questions were drafted with AI help.
- Six answers (D1 to D4, T1 and T2) came from our project plan, which was prepared with AI help. Syed worked out the other 16. ChatGPT checked all 22, and Claude recalculated them from the stored PDF data. **No second person checked them by hand.**
- The practice questions D5 to D8 were first tried in the app, so they are practice only.
- Before the files were fixed by hash (a fingerprint of the file), six locked questions were replaced, because they had been tried in the app while the test was being written. The replacements were answered from the PDF.
- T1 and T2 were known in advance. TCS is a second company, not an unseen one: the code was changed after a first test on it. See [TCS: before and after](docs/TCS_CHANGES.md).
- The counts, 8 practice, 10 locked and 4 TCS, were chosen before any test, because time was short.
- The final test stops if the locked or TCS questions have changed since they were fixed.

### A second company: TCS

We froze the code before opening the TCS filing, then asked the two known questions.

| When | T1 and T2 | What happened |
| --- | --- | --- |
| Code frozen | **0 of 2 right** | No wrong number was shown. T1 was refused because the unit was not found. T2 asked for a choice, but gave a false reason. |
| After a general fix | **2 of 2 right** | The reader now handles units, headings and note numbers that a PDF prints in other ways. No company name was added to the code. |

**Only the first row counts as a test on an unseen company.** The fix was made after we had looked at the TCS filing, so the second row shows only that the fix worked. [TCS: before and after](docs/TCS_CHANGES.md) has every detail.

![The TCS answer, with three exceptional items highlighted on the page](docs/images/tcs-answer.png)

*T1 after the fix: 7.17% growth without exceptional items, 0.24% as reported. Right: TCS, PDF page 2.*

To see it yourself, choose TCS as the filing. Its three example buttons ask T1 ("Profit growth without one-offs"), T2 ("A question with two meanings") and a question it refuses.

## Honest limits

- **Two companies, one industry.** Infosys and TCS are both Indian IT services companies. We have not tried others.
- **Digital PDFs only.** Scanned pages cannot be read.
- **Chosen pages only.** Five pages of each filing: Infosys PDF pages 2, 3, 6, 41 and 45, and TCS PDF pages 1, 2, 6, 61 and 62.
- **A small test.** With 14 final questions, one different answer changes the result noticeably.
- **No upload.** A new filing has to be prepared on a laptop first.
- **A fixed vocabulary.** It knows the main rows and the ordinary expense rows, and refuses rows whose wording it does not know. For TCS, that includes operating cash flow (TCS, PDF page 6), so its share of revenue is refused too.
- **Financial filings only.** It does not read legal documents.
- **The checks can miss things.** They catch the mistakes we thought of. Open the cell before you rely on a number.

## Prior work

| Work | What it does |
| --- | --- |
| [FinQA](https://arxiv.org/abs/2109.00122) (2021) | A dataset of questions on financial reports, with the calculation for each answer written as a program |
| [PAL: Program-aided Language Models](https://arxiv.org/abs/2211.10435) (2022) | The model writes a program, and a Python interpreter does the calculation |
| [RSAT](https://arxiv.org/abs/2605.00199) (2026) | Trains small models to cite table cells for each step of their reasoning |
| [VeriFin](https://arxiv.org/abs/2608.10213) (2026), **the closest** | Checks numerical claims about filings against tagged data (XBRL) and formulas, using a logic solver |

Writing programs, citing cells and checking claims are not our inventions. **CellProof adds this combination:**

- It starts from the PDF page itself, and each number opens its cell on that page.
- The values are hidden from the AI, so it cannot copy or change one.
- Footnotes and one-off items are part of the checks.
- When a question has more than one meaning, it asks you instead of guessing.

## Team

- **Saketh, product lead:** directed, built and deployed the working prototype, using Claude Code.
- **Syed, testing lead:** worked out the answers for 16 of the 22 test questions, and supported Saketh during the build.
- **AI tools used:** Claude and Claude Code for planning, code and review; ChatGPT for checking the test answers.

## Licence and credits

The code is under the MIT licence, see [LICENSE](LICENSE). The filings belong to Infosys and TCS, and their pages are shown with credit. [ATTRIBUTION.md](ATTRIBUTION.md) lists every library, model, source and AI tool.
