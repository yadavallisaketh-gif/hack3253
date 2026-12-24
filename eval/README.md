# The evaluation

This folder measures CellProof against two simpler systems on 22 questions. **There is no final result until `eval/results/final.json` exists.**

## The questions

| Set | Questions | Used for |
| --- | --- | --- |
| `dev` (Practice) | 8 | Finding faults. It may be run as often as you like. Its result is never reported as the final result. |
| `locked` | 10 | The final test, on the Infosys filing |
| `unseen` (TCS) | 4 | The final test, on a second company. The files keep the name `unseen` from our first plan, but TCS is no longer unseen |

- The questions were drafted with AI help.
- Six answers (D1 to D4, T1 and T2) came from our project plan, which was prepared with AI help. Syed worked out the other 16. ChatGPT checked all 22, and Claude recalculated them from the stored PDF data. **No second person checked them by hand.**
- The practice questions D5 to D8 were first tried in the app, so they are practice only.
- Before the files were fixed by hash (a fingerprint of the file), six locked questions were replaced, because they had been tried in the app while the test was being written. The replacements were answered from the PDF.
- T1 and T2 were known in advance. TCS is a second company, not an unseen one: the code was changed after a first test on it. See [TCS: before and after](../docs/TCS_CHANGES.md).
- The counts, 8 practice, 10 locked and 4 TCS, were chosen before any test, because time was short.

With 14 final questions, one different answer changes a figure by about 7 points. So read the counts, such as "11 of 14", and not only the percentages.

T1 and T2 are marked `known_in_advance`, and the report also gives the figures without them.

The checker wants two different names under "Written by" and "Checked by". Here the second name is an AI, so passing that check does not mean that a second person looked.

## Commands

Run everything from the repository root. On Windows, write `.venv\Scripts\python` instead of `python`. Only the first command needs openpyxl (`python -m pip install openpyxl`).

| Command | What it does |
| --- | --- |
| `python -m eval.from_sheet questions.xlsx` | Turns the spreadsheet into the three question files |
| `python -m eval.validate` | Checks every question. The first time all is well, it writes `eval/hashes.json` |
| `python -m eval.run_eval --set dev` | Runs the practice questions |
| `python -m eval.run_eval --final` | Runs the locked and unseen questions, once |
| `python -m eval.run_eval --rebuild final` | Works out every figure again from the saved run. No AI calls, so anyone can check it. For `final`, use the code of commit `b71a411`: the engine was changed after the test. If only the wording of the note is different, it updates the note |
| `python -m eval.faults` | Breaks correct programs and counts how many the checks catch. No AI calls |

Add `--service gemini` to use Gemma instead of the default, `openai/gpt-oss-120b` on Groq. One run uses one model from start to end. There are about 70 seconds between two AI calls, so allow about 3 minutes for each question. If a run stops, run the same command again: finished questions are not asked again.

## Filling in the spreadsheet

- **Rows used** has one cell on each line: `page; row name; year`, for example `3; Some row; 2026`.
- A bracket after the row name gives its column group: `45; Some row (Gratuity); 2026`. If two rows of a page have the same name, put the heading above the row in the bracket.
- If another set of cells is just as good, write `OR` on its own line and then the whole other set.
- If a note must be cited too, add a line such as `41; note 2.20.1`.
- Write a fall with a minus sign. The sign must be right.
- **Correct answer** holds one number. If a question asks for several things, it is the first thing asked. The other figures are not scored.
- **Idea** is used only if it is one of these words: growth, change, share, margin, free cash flow, movement, total, lookup, explain. Otherwise "correct operation" is not logged for that question.

The tools never fill a gap or correct an answer. They say which row has a problem, and a person changes the spreadsheet.

After `eval/hashes.json` is written, the locked and unseen files may not change. The checker, the converter and the final test all stop if they do.

## The systems

All of them use the same model in one run.

- **CellProof**: all checks on, asked as the website does it, with its one retry. Stored answers are never used.
- **Baseline A, text search**: finds the best pieces of page text and lets the model read the numbers and calculate. Its limits:
  - It reads the text that our database already holds, not the PDF. That text is cleaner than most text search gets, which helps it.
  - It sees only the pieces that fit in the prompt, and it has one try.
  - It names a page but no cell. So it is compared on answers and refusals only, and its "verified answer accuracy" counts the status and the value without evidence. That is an easier test than CellProof's.
- **Baseline B**: CellProof's first program for each question, run again with checks G4 to G8 off and no retry. The fixed rules that read the question, and the search, are still there. If those rules stop a question, Baseline B gives the same reply as CellProof. If a check that is off in Baseline B stopped it before the model was asked, there is no program to run. That counts as a refusal, which can make Baseline B look better than it is.
- **Checks switched off (ablation)**: the same first programs with G4 to G8 off, with G6 and G8 off, and with all on. "All on" has no retry, so it can differ from CellProof.

## The measures

| Measure | Count |
| --- | --- |
| Verified answer accuracy | right status, value and required evidence / all questions |
| Wrong answers shown | wrong values shown as an answer / all questions |
| Numerical accuracy | right values / questions whose answer is a number. A refusal counts as wrong |
| Citation precision | accepted cells / all cells cited |
| Citation recall | required cells cited / required cells |
| Correct refusals | refused or asked to choose / questions that should not be answered |
| Wrong refusals | refused or asked to choose / questions that should be answered |

- Verified answer accuracy wants the exact status: asking to choose is not the same as refusing.
- If a question has several acceptable sets of cells, the best matching one is used.
- Citation counts are about cells. A required note counts in verified answer accuracy only.
- Lookups and calculated amounts must match exactly. Percentages must be within 0.05 points, on the unrounded value. If that fails and the written answer has fewer decimals, the value is rounded to those decimals and compared again. The report names every question where this happened.
- Logged only: citation F1, correct operation, multi-page accuracy and median time.

Each CellProof failure goes into one group by fixed rules (`failure_group` in `eval/metrics.py`): parsing, retrieval, wrong row, wrong operation, note missed, wrong refusal, model service. "Wrong refusal" also holds the opposite mistake: an answer where a refusal was right. The rules cannot see why a stored number is wrong, so read each failure yourself as well.

## Planted faults

`eval/faults.py` is **a test with faults we chose**, and it is reported apart from the main results. It breaks correct programs in six ways: wrong row, swapped ratio, wrong year, one-off ignored, item counted twice, shifted cell. A high count shows that the checks work on these faults. It does not show how often a model makes them.

For a shifted cell, a stored number slips by one row and the second read is done again. The PDF is not in the repository, so the text first stored for that box stands in for the printed page. This makes the fault easier to catch than a real misreading.

## Files

`results/final_saved.json` holds every reply of the model. `results/final.json` is what the website shows. `results/final_details.json` holds the scores of each question, the ablation and the logged measures. The practice run has the same three files with `dev` in the name. Commit all of them, and never edit them by hand.
