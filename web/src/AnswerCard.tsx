import { Checks } from "./Checks";
import { gateName, longDate, madeBy, STATUS_WORDS } from "./format";
import { matchId } from "./places";
import type { Answer, ResultView } from "./types";

interface Props {
  answer: Answer;
  onOpen: (ids: string[]) => void;
  onAsk: (question: string) => void;
}

const REPORTED = "reported";

export function AnswerCard({ answer, onOpen, onAsk }: Props) {
  const { status, operands, notes, refusal, reconciles_with: match } = answer;
  const main = answer.results.find((result) => result.name !== REPORTED);
  const reported = answer.results.find((result) => result.name === REPORTED);
  const others = answer.results.filter((result) => result !== main && result !== reported);

  /** A figure is a button that opens the cells it was worked out from. */
  function figure(result: ResultView, className: string) {
    const known = result.cell_ids.some((id) => operands.some((cell) => cell.cell_id === id));
    if (!known) return <span className={className}>{result.display}</span>;
    return (
      <button
        type="button"
        className={`${className} figure`}
        aria-label={`${result.display}. Show the source on the page`}
        onClick={() => onOpen(result.cell_ids)}
      >
        {result.display}
      </button>
    );
  }

  return (
    <>
      <section className="card" aria-label="Answer">
        <p className="labels">
          <span className={`label label-${status}`}>{STATUS_WORDS[status]}</span>
          {answer.saved_answer && <span>Saved answer from {longDate(answer.saved_at)}</span>}
        </p>

        {answer.warnings.length > 0 && (
          <ul className="warnings">
            {answer.warnings.map((warning) => (
              <li key={warning}>{warning}</li>
            ))}
          </ul>
        )}

        {main && <p className="main-result">{figure(main, "main-figure")}</p>}
        {!refusal && <h2 className={main ? "headline" : "statement"}>{answer.headline}</h2>}
        {reported && (
          <p>
            Reported {reported.unit === "percent" ? "growth" : "change"}:{" "}
            {figure(reported, "inline-figure")}
          </p>
        )}
        {others.length > 0 && (
          <dl className="others">
            {others.map((result) => (
              <div key={result.name}>
                <dt>{result.label}</dt>
                <dd>{figure(result, "small-figure")}</dd>
              </div>
            ))}
          </dl>
        )}

        {refusal && (
          <>
            <h2 className="statement">{answer.headline}</h2>
            <dl className="refusal">
              <dt>You asked</dt>
              <dd>{refusal.asked}</dd>
              <dt>{refusal.gate ? `Stopped by the check “${gateName(refusal.gate)}”` : "Reason"}</dt>
              <dd>{refusal.reason}</dd>
              {refusal.suggestion && (
                <>
                  <dt>What would help</dt>
                  <dd>{refusal.suggestion}</dd>
                </>
              )}
            </dl>
          </>
        )}

        {answer.choices.length > 0 && (
          <div className="choices">
            {answer.choices.map((choice) => (
              <button
                key={choice.question}
                type="button"
                className="button choice"
                onClick={() => onAsk(choice.question)}
              >
                <span>{choice.label}</span>
                {choice.display && <strong>{choice.display}</strong>}
              </button>
            ))}
          </div>
        )}

        {operands.length > 0 && (
          <>
            <h3 className="small-heading">Built from</h3>
            <ul className="sources">
              {operands.map((cell) => (
                <li key={cell.cell_id}>
                  <button type="button" className="source" onClick={() => onOpen([cell.cell_id])}>
                    <strong className="raw">{cell.raw_text}</strong>
                    <span>
                      <span className="source-name">{cell.label}</span>
                      <span className="source-place">
                        {cell.period}, page {cell.pdf_page}
                        {cell.manual_fix && ". Corrected by hand"}
                      </span>
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          </>
        )}

        {match && (
          <button type="button" className="source match" onClick={() => onOpen([matchId(match)])}>
            <span>
              Matches the printed line: {match.label}, <strong>{match.raw_text}</strong>, page{" "}
              {match.pdf_page}
            </span>
          </button>
        )}

        {notes.length > 0 && (
          <>
            <h3 className="small-heading">From the filing</h3>
            <ul className="sources">
              {notes.map((note) => (
                <li key={note.note_id}>
                  <button type="button" className="source" onClick={() => onOpen([note.note_id])}>
                    <span>
                      <q>{note.text}</q>
                      <span className="source-place">
                        Note {note.label}, page {note.pdf_page}
                      </span>
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          </>
        )}

        {answer.gates.length > 0 && <Checks gates={answer.gates} />}
        {answer.program && (
          <details>
            <summary>Python program</summary>
            <pre>{answer.program}</pre>
          </details>
        )}
      </section>
      <p className="made-by">
        {madeBy(answer)} {answer.year_note && `${answer.year_note}.`}
      </p>
    </>
  );
}
