"""Ask one question from the terminal and see every step.

Run it from the repository root:
  python scripts/try_question.py "What was revenue in FY2026?" --show-prompt   (no AI call)
  python scripts/try_question.py "What was revenue in FY2026?"                 (one or two AI calls)
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from engine.filing import load_filing
from engine.intent import read_intent
from engine.model_client import (
    GeminiClient,
    GroqClient,
    default_client,
    estimate_tokens,
)
from engine.planner import plan
from engine.prompt import SYSTEM, write_prompt
from engine.retrieve import retrieve


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("question")
    parser.add_argument("--doc", default="infy26c", help="the filing's id")
    parser.add_argument(
        "--service", choices=("auto", "gemini", "groq"), default="auto",
        help="auto: Gemma first, Groq if Gemma's service fails. The others use one service only",
    )  # fmt: skip
    parser.add_argument("--show-prompt", action="store_true", help="print the prompt, no AI call")
    args = parser.parse_args()
    if hasattr(sys.stdout, "reconfigure"):  # Windows terminals may not know the rupee sign
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    filing = load_filing(args.doc)

    if args.show_prompt:
        intent = read_intent(args.question, filing)
        if intent.refusal:
            print(f"{intent.status}: {intent.refusal.reason} {intent.refusal.suggestion}")
            return 0
        prompt, _ = write_prompt(intent, retrieve(intent, filing))
        print(f"{SYSTEM}\n{prompt}\n\nAbout {estimate_tokens(SYSTEM + prompt)} tokens (a guess).")
        return 0

    services = {"auto": default_client, "gemini": GeminiClient, "groq": GroqClient}
    client = services[args.service]()
    outcome = plan(args.question, filing, client)
    print(f"Status: {outcome.status}")
    for message in outcome.intent.messages:
        print(f"Note: {message}")
    for name in ("first", "retry"):
        if attempt := getattr(outcome, name):
            print(f"\n--- {name} attempt: {attempt.model}, {attempt.latency_ms} ms, "
                  f"{attempt.input_tokens} input tokens")  # fmt: skip
            if attempt.switched_because:
                print(f"Switched to the backup model. {attempt.switched_because}")
            print(attempt.program or "(no program)")
            if attempt.reason:
                print(f"Failed {attempt.failed_gate or 'service'}: {attempt.reason}")
    if outcome.calculation and outcome.calculation.ok:
        print("\nResults (not rounded)")
        for result in outcome.calculation.results:
            print(f"  {result.name} = {result.value} {result.unit}, {result.period}")
        print("Gates: " + ", ".join(f"{g.gate} {g.state}" for g in outcome.attempts[-1].gates))
        for warning in outcome.review.warnings:
            print(f"Warning: {warning}")
    if outcome.refusal:
        print(f"\n{outcome.refusal.reason} {outcome.refusal.suggestion}")
    for choice in outcome.intent.choices:
        print(f"  - {choice.question}")
    if outcome.error:
        print(f"\n{outcome.error}")
    return 1 if outcome.error else 0


if __name__ == "__main__":
    sys.exit(main())
