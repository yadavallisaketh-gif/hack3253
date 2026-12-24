import { countChecks, GATE_STATE_WORDS, gateName } from "./format";
import type { GateResult, GateState } from "./types";

const MARKS: Record<GateState, string> = { pass: "✓", warn: "!", fail: "✕", not_run: "–" };

export function Checks({ gates }: { gates: GateResult[] }) {
  return (
    <details>
      <summary>
        <span className="ticks" aria-hidden="true">
          {gates.map((gate) => (
            <span key={gate.gate} className={`tick tick-${gate.state}`}>
              {MARKS[gate.state]}
            </span>
          ))}
        </span>
        <span>{countChecks(gates)}</span>
      </summary>
      <ol className="checks">
        {gates.map((gate) => (
          <li key={gate.gate}>
            <strong>
              {gateName(gate.gate)}: {GATE_STATE_WORDS[gate.state].toLowerCase()}
            </strong>
            <span>{gate.detail}</span>
          </li>
        ))}
      </ol>
    </details>
  );
}
