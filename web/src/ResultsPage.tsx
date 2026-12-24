import { useCallback, useEffect, useState } from "react";
import { type ApiProblem, asProblem, getEvaluation } from "./api";
import { longDate } from "./format";
import { ProblemCard } from "./ProblemCard";
import type { Count, Evaluation } from "./types";

const ACCURACY = "verified_answer_accuracy";
const METRICS: [string, string][] = [
  [ACCURACY, "Verified answer accuracy"],
  ["wrong_answers_shown", "Wrong answers shown (lower is better)"],
  ["numerical_accuracy", "Numerical accuracy"],
  ["citation_precision", "Cited cells that were right"],
  ["citation_recall", "Needed cells that were cited"],
  ["correct_refusals", "Correct refusals"],
  ["wrong_refusals", "Wrong refusals (lower is better)"],
];
const SYSTEMS: [string, string][] = [
  ["cellproof", "CellProof"],
  ["baseline_a", "Baseline A"],
  ["baseline_b", "Baseline B"],
];

const percent = ({ numerator, denominator }: Count) =>
  `${((100 * numerator) / denominator).toFixed(1)}%`;

function Score({ count }: { count: Count | undefined }) {
  if (!count || count.denominator === 0) return <>Not measured</>;
  return (
    <>
      <strong>{percent(count)}</strong>
      <span className="of">
        {count.numerator} of {count.denominator}
      </span>
    </>
  );
}

function Measured({ result }: { result: Evaluation }) {
  const find = (system: string, set: string, metric: string) =>
    result.systems
      ?.find((one) => one.name === system)
      ?.sets.find((one) => one.set === set)?.metrics[metric];
  const set = find("cellproof", "all", ACCURACY) ? "all" : "locked";
  const main = find("cellproof", set, ACCURACY);
  const rows = METRICS.map(([metric, label]) => ({ key: metric, label, set, metric }));
  rows.push({
    key: "unseen",
    label: "Second company (TCS): verified answer accuracy",
    set: "unseen",
    metric: ACCURACY,
  });

  return (
    <>
      <section className="card">
        <h2 className="small-heading">Verified answer accuracy</h2>
        {main && main.denominator > 0 ? (
          <>
            <p className="main-figure">{percent(main)}</p>
            <p>
              {main.numerator} of {main.denominator} questions
            </p>
            <p>
              This is a small test of {main.denominator} questions, so a few different answers would
              change these figures.
            </p>
          </>
        ) : (
          <p>Not measured yet</p>
        )}
      </section>

      <h2>The three systems</h2>
      {result.note && <p>{result.note}</p>}
      <table>
        <thead>
          <tr>
            <th scope="col">Measure</th>
            {SYSTEMS.map(([name, label]) => (
              <th key={name} scope="col">
                {label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.key}>
              <th scope="row">{row.label}</th>
              {SYSTEMS.map(([name]) => (
                <td key={name}>
                  <Score count={find(name, row.set, row.metric)} />
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
      <p>
        The code was changed after a first test on TCS, so this is not a score on an unseen company.
        See docs/TCS_CHANGES.md.
      </p>

      {result.failures && (
        <>
          <h2>Failures by reason</h2>
          {result.failures.length === 0 ? (
            <p>No failures were recorded.</p>
          ) : (
            <table>
              <thead>
                <tr>
                  <th scope="col">Reason</th>
                  <th scope="col">Questions</th>
                </tr>
              </thead>
              <tbody>
                {result.failures.map((failure) => (
                  <tr key={failure.group}>
                    <th scope="row">{failure.group}</th>
                    <td>{failure.count}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </>
      )}
      {result.faults && (
        <p>
          Planted mistakes caught by the checks: {result.faults.caught} of {result.faults.total}.
        </p>
      )}
      {result.run_at && (
        <p className="made-by">
          Measured on {longDate(result.run_at)}
          {result.model && ` with ${result.model}`}
          {result.commit && `, code version ${result.commit}`}.
        </p>
      )}
    </>
  );
}

export function ResultsPage() {
  const [result, setResult] = useState<Evaluation | null>(null);
  const [problem, setProblem] = useState<ApiProblem | null>(null);
  const load = useCallback(() => {
    setProblem(null);
    getEvaluation().then(setResult, (error) => setProblem(asProblem(error)));
  }, []);
  useEffect(load, [load]);

  return (
    <main className="narrow">
      <h1>Results</h1>
      <div aria-live="polite">
        {problem && <ProblemCard problem={problem} onRetry={load} />}
        {!problem && !result && <p>Loading the results.</p>}
        {result && !result.measured && (
          <section className="card">
            <h2 className="statement">Not measured yet</h2>
            <p>The figures appear here once the test has been run.</p>
          </section>
        )}
      </div>
      {result?.measured && <Measured result={result} />}
    </main>
  );
}
