import { useCallback, useEffect, useRef, useState } from "react";
import { AnswerCard } from "./AnswerCard";
import { type ApiProblem, asProblem, askQuestion, getMock, problemFrom } from "./api";
import { examplesFor } from "./examples";
import { STATUS_WORDS } from "./format";
import { PageSheet } from "./PageSheet";
import { PageViewer } from "./PageViewer";
import { type Target, placesOf, targetFor } from "./places";
import { ProblemCard } from "./ProblemCard";
import { QuestionForm } from "./QuestionForm";
import { type Answer, type DocumentView, VIEW_STATES, type ViewState } from "./types";
import { useWide } from "./useWide";

type Phase =
  | { kind: "empty" }
  | { kind: "loading" }
  | { kind: "answer"; answer: Answer }
  | { kind: "problem"; problem: ApiProblem };

const LOADING = "Finding the cells and checking them. The first answer can take a minute.";
const FIRST_PAGE = 3; // the profit and loss statement in most annual filings
const PHONE_ZOOM = 2.5; // a whole page is too small to read on a phone

/** The state named in the address, as in ?state=refused, or null for the normal app. */
function stateInAddress(): ViewState | null {
  const name = new URLSearchParams(window.location.search).get("state");
  return VIEW_STATES.find((state) => state === name) ?? null;
}

function spoken(phase: Phase): string {
  if (phase.kind === "loading") return LOADING;
  if (phase.kind !== "answer") return "";
  const { status, headline, warnings, refusal } = phase.answer;
  return [STATUS_WORDS[status], ...warnings, headline, refusal?.reason].filter(Boolean).join(". ");
}

export function AskPage({ filing }: { filing: DocumentView | null }) {
  const wide = useWide();
  const [question, setQuestion] = useState("");
  const [phase, setPhase] = useState<Phase>({ kind: "empty" });
  const [target, setTarget] = useState<Target | null>(null);
  const [sheetOpen, setSheetOpen] = useState(false);
  const [mock, setMock] = useState(stateInAddress);
  const latest = useRef(0); // only the newest request may change the page

  const show = useCallback((answer: Answer) => {
    const places = placesOf(answer);
    setPhase({ kind: "answer", answer });
    setTarget(places[0] ? targetFor(places, [places[0].id]) : null);
  }, []);

  useEffect(() => {
    if (!mock) return;
    const mine = ++latest.current;
    getMock(mock).then(
      (file) => {
        if (mine !== latest.current) return;
        setQuestion(file.question);
        if (file.answer) show(file.answer);
        else if (file.error) setPhase({ kind: "problem", problem: problemFrom(503, file.error) });
        else setPhase({ kind: file.state === "loading" ? "loading" : "empty" });
      },
      (error) => {
        if (mine === latest.current) setPhase({ kind: "problem", problem: asProblem(error) });
      },
    );
  }, [mock, show]);

  const busy = phase.kind === "loading" && !mock;

  async function ask(text: string) {
    if (!filing || busy) return;
    if (mock) {
      // A real question leaves the example data behind, also in the address.
      window.history.replaceState(null, "", window.location.pathname);
      setMock(null);
    }
    const mine = ++latest.current;
    setQuestion(text);
    setTarget(null);
    setPhase({ kind: "loading" });
    try {
      const answer = await askQuestion(filing.id, text);
      if (mine === latest.current) show(answer);
    } catch (error) {
      if (mine === latest.current) setPhase({ kind: "problem", problem: asProblem(error) });
    }
  }

  const places = phase.kind === "answer" ? placesOf(phase.answer) : [];
  const firstPage = filing?.pages.includes(FIRST_PAGE) ? FIRST_PAGE : filing?.pages[0];
  const page = target?.page ?? firstPage;

  function open(ids: string[]) {
    const next = targetFor(places, ids);
    if (!next) return;
    setTarget(next);
    if (!wide) setSheetOpen(true);
  }

  return (
    <>
      {mock && (
        <p className="example-data">
          <strong>Example data.</strong> This view shows a stored example, not a live answer.
        </p>
      )}
      <main className="columns">
        <div className="left">
          <QuestionForm
            question={question}
            onChange={setQuestion}
            onSend={ask}
            examples={filing ? examplesFor(filing) : []}
            busy={busy || !filing}
          />
          <p className="spoken" aria-live="polite">
            {spoken(phase)}
          </p>
          {phase.kind === "loading" && <p className="card">{LOADING}</p>}
          {phase.kind === "problem" && (
            <ProblemCard problem={phase.problem} onRetry={() => ask(question)} />
          )}
          {phase.kind === "answer" && (
            <AnswerCard answer={phase.answer} onOpen={open} onAsk={ask} />
          )}
        </div>
        {(wide || phase.kind === "empty") && (
          <div className="right">
            {filing && page ? (
              <PageViewer filing={filing} page={page} places={places} target={target} />
            ) : (
              <p className="card">Opening the filing. A sleeping server can take a minute.</p>
            )}
          </div>
        )}
      </main>
      {!wide && sheetOpen && filing && target && (
        <PageSheet onClose={() => setSheetOpen(false)}>
          <PageViewer
            filing={filing}
            page={target.page}
            places={places}
            target={target}
            firstZoom={window.innerWidth < 600 ? PHONE_ZOOM : 1}
          />
        </PageSheet>
      )}
    </>
  );
}
