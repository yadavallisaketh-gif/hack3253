import type { ApiProblem } from "./api";

export function ProblemCard({ problem, onRetry }: { problem: ApiProblem; onRetry: () => void }) {
  return (
    <section className="card" role="alert">
      <span className="label label-plain">Error</span>
      <h2 className="statement">{problem.title}</h2>
      {problem.detail && <p>{problem.detail}</p>}
      {problem.canRetry && (
        <button type="button" className="button" onClick={onRetry}>
          Try again
        </button>
      )}
    </section>
  );
}
