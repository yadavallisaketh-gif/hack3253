import { useCallback, useEffect, useState } from "react";
import { type ApiProblem, asProblem, getDocuments } from "./api";
import { AskPage } from "./AskPage";
import { ProblemCard } from "./ProblemCard";
import { ResultsPage } from "./ResultsPage";
import type { DocumentView } from "./types";

const RESULTS = "#results";

function useHash() {
  const [hash, setHash] = useState(window.location.hash);
  useEffect(() => {
    const changed = () => setHash(window.location.hash);
    window.addEventListener("hashchange", changed);
    return () => window.removeEventListener("hashchange", changed);
  }, []);
  return hash;
}

export function App() {
  const onResults = useHash() === RESULTS;
  const [filings, setFilings] = useState<DocumentView[]>([]);
  const [docId, setDocId] = useState("");
  const [problem, setProblem] = useState<ApiProblem | null>(null);

  const load = useCallback(() => {
    setProblem(null);
    getDocuments().then(
      (found) => {
        setFilings(found);
        setDocId((now) => now || (found[0]?.id ?? ""));
      },
      (error) => setProblem(asProblem(error)),
    );
  }, []);
  useEffect(load, [load]);

  const filing = filings.find((one) => one.id === docId) ?? null;

  return (
    <>
      <header className="header">
        <a className="brand" href="#">
          CellProof
        </a>
        <p className="tagline">No cell, no number.</p>
        {!onResults && (
          <label className="filing">
            <span>Filing</span>
            <select
              value={docId}
              disabled={!filing}
              onChange={(event) => setDocId(event.target.value)}
            >
              {!filing && <option value="">Loading</option>}
              {filings.map((one) => (
                <option key={one.id} value={one.id}>
                  {one.company}: {one.title}
                </option>
              ))}
            </select>
          </label>
        )}
        <a className="nav" href={onResults ? "#" : RESULTS}>
          {onResults ? "Ask a question" : "Results"}
        </a>
      </header>
      {onResults && <ResultsPage />}
      {/* The Ask page stays in place while Results is open, so an answer is not lost. */}
      <div hidden={onResults}>
        {problem ? (
          <main className="narrow">
            <ProblemCard problem={problem} onRetry={load} />
          </main>
        ) : (
          <AskPage key={docId} filing={filing} />
        )}
      </div>
    </>
  );
}
