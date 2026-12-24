import type { Answer, GateResult, GateState } from "./types";

export const STATUS_WORDS = {
  verified: "Verified",
  warning: "Verified with warning",
  needs_choice: "Needs your choice",
  refused: "Not answered",
} as const;

const GATE_NAMES: Record<string, string> = {
  G1: "No typed numbers",
  G2: "Every cell exists",
  G3: "Valid program",
  G4: "Units agree",
  G5: "Years fit",
  G6: "Notes and one-off items",
  G7: "Second read of the page",
  G8: "Same meaning as the question",
};

export const gateName = (gate: string) => GATE_NAMES[gate] ?? gate;

export const GATE_STATE_WORDS: Record<GateState, string> = {
  pass: "Passed",
  warn: "Warning",
  fail: "Failed",
  not_run: "Not run",
};

/** "8 of 8 checks passed", or for example "7 passed, 1 warning". */
export function countChecks(gates: GateResult[]): string {
  const count = (state: GateState) => gates.filter((gate) => gate.state === state).length;
  const [passed, warnings, failed, notRun] = [
    count("pass"),
    count("warn"),
    count("fail"),
    count("not_run"),
  ];
  if (passed === gates.length) return `${passed} of ${gates.length} checks passed`;
  const parts = [
    passed && `${passed} passed`,
    warnings && `${warnings} ${warnings === 1 ? "warning" : "warnings"}`,
    failed && `${failed} failed`,
    notRun && `${notRun} not run`,
  ];
  return parts.filter(Boolean).join(", ");
}

export function longDate(time: string | null | undefined): string {
  const date = new Date(time ?? "");
  if (Number.isNaN(date.getTime())) return "an unknown date";
  return date.toLocaleDateString("en-GB", { day: "numeric", month: "long", year: "numeric" });
}

/** Which model wrote the program and how long it took. */
export function madeBy(answer: Answer): string {
  const seconds = answer.latency_ms / 1000;
  const time = seconds < 1 ? "less than a second" : `${seconds.toFixed(1)} seconds`;
  const who = answer.model
    ? `Program written by ${answer.model}.`
    : "No AI model was needed.";
  return `${who} ${answer.saved_answer ? "This reply took" : "It took"} ${time}.`;
}
