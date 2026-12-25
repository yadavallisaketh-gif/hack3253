"""Ask the demo questions for real and store the answers for when both model services fail.

Run it from the repository root:  python scripts/save_answers.py
It needs GEMINI_API_KEY or GROQ_API_KEY. Set MODEL_ORDER to choose which model is asked first.

An answer is stored only if a model wrote its program just now and every gate passed. D4 is a
refusal and T2 is a choice. They need no model, so they are stored when the rules give that status.
T7 asks for the reported figure, so G6 always warns that it includes exceptional items. It is stored
with that warning, and only if every other gate passed.
"""

import argparse
import json
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine.answer import answer_question
from engine.answer_models import Answer
from engine.filing import load_filing
from engine.model_client import ModelServiceError, default_client
from engine.saved_answers import SAVED_ANSWERS, load_saved

NEEDS_NO_MODEL = {"D4": "refused", "T2": "needs_choice"}
G6_ALWAYS_WARNS = {"T7"}
QUESTIONS = {
    "D1": "By how much did Infosys's profit before tax grow in FY2026 excluding the non-recurring "
    "charge? What was the charge, why is it non-recurring, and how much of it was gratuity?",
    "D2": "What share of FY2026 revenue did Infosys keep as free cash flow, meaning operating cash "
    "flow less capital expenditure?",
    "D3": "How much of the rise in Infosys's gratuity obligation in FY2026 came from the Labour "
    "Codes change?",
    "D4": "What was Infosys's standalone revenue in FY2026?",
    "T1": "By how much did TCS's profit before tax grow in FY2026 excluding exceptional items?",
    "T2": "By how much did TCS's profit before tax grow in FY2026 excluding non-recurring items?",
    # The three choices that T2 offers, word for word.
    "T5": "By how much did profit before tax grow in FY2026 excluding Statutory impact of new "
    "Labour Codes?",
    "T6": "By how much did profit before tax grow in FY2026 excluding exceptional items?",
    "T7": "By how much did profit before tax grow in FY2026?",
}


def doc_of(name: str) -> str:
    return "tcs26c" if name.startswith("T") else "infy26c"


def may_be_stored(name: str, answer: Answer) -> bool:
    if name in NEEDS_NO_MODEL:
        return answer.status == NEEDS_NO_MODEL[name] and answer.model is None
    warns = name in G6_ALWAYS_WARNS
    passed = all(
        gate.state == ("warn" if warns and gate.gate == "G6" else "pass") for gate in answer.gates
    )
    right_status = answer.status == ("warning" if warns else "verified")
    return right_status and passed and bool(answer.model) and not answer.saved_answer


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("names", nargs="*", default=[*QUESTIONS], help="which ones, such as D1 D3")
    parser.add_argument("--wait", type=int, default=60, help="seconds between two AI questions")
    args = parser.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    client = default_client()
    kept = {entry.question: entry.model_dump(mode="json") for entry in load_saved()}
    missing, asked = [], False
    for name in args.names:
        question = QUESTIONS[name]
        if asked and name not in NEEDS_NO_MODEL:
            time.sleep(args.wait)
        asked = asked or name not in NEEDS_NO_MODEL
        try:
            answer = answer_question(question, load_filing(doc_of(name)), client)
        except ModelServiceError as error:
            print(f"{name}: not stored. {error}")
            missing.append(name)
            continue
        print(f"{name}: {answer.status}. {answer.headline} ({answer.model}, {answer.latency_ms} ms)")
        if not may_be_stored(name, answer):
            print(f"{name}: not stored, because not every check passed. {answer.refusal or answer.warnings}")
            missing.append(name)
            continue
        when = datetime.now(UTC).isoformat(timespec="seconds")
        kept[question] = {
            "doc_id": doc_of(name), "question": question, "saved_at": when,
            "answer": answer.model_dump(mode="json"),
        }  # fmt: skip
        ordered = [kept[q] for q in QUESTIONS.values() if q in kept]
        text = json.dumps(ordered, indent=1, ensure_ascii=False) + "\n"
        SAVED_ANSWERS.write_text(text, encoding="utf-8", newline="\n")
    print(f"Missing: {', '.join(missing) or 'none'}")
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main())
