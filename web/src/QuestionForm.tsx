import { type FormEvent, type KeyboardEvent, useState } from "react";
import type { Example } from "./examples";

const LONGEST = 300;

interface Props {
  question: string;
  onChange: (question: string) => void;
  onSend: (question: string) => void;
  examples: Example[];
  busy: boolean;
}

export function QuestionForm({ question, onChange, onSend, examples, busy }: Props) {
  const [missing, setMissing] = useState(false);

  function send(event?: FormEvent) {
    event?.preventDefault();
    const text = question.trim();
    setMissing(!text);
    if (text && !busy) onSend(text);
  }

  function pressed(event: KeyboardEvent) {
    if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      send();
    }
  }

  return (
    <section aria-label="Ask a question">
      <form onSubmit={send}>
        <label className="question-label" htmlFor="question">
          Ask about a number in this filing
        </label>
        <textarea
          id="question"
          rows={4}
          maxLength={LONGEST}
          value={question}
          aria-describedby="question-help"
          aria-invalid={missing}
          onChange={(event) => {
            setMissing(false);
            onChange(event.target.value);
          }}
          onKeyDown={pressed}
        />
        <div className="under-question">
          <p id="question-help">
            {missing ? (
              <strong role="alert">Type a question first.</strong>
            ) : (
              "Every number opens its source"
            )}
            <span className="count">
              {question.length} of {LONGEST} characters
            </span>
          </p>
          {/* aria-disabled keeps the keyboard focus here while an answer is on its way. */}
          <button type="submit" className="button button-main" aria-disabled={busy}>
            Ask
          </button>
        </div>
      </form>
      <h2 className="small-heading">Try an example</h2>
      <div className="examples">
        {examples.map((example) => (
          <button
            key={example.label}
            type="button"
            className="button"
            aria-disabled={busy}
            onClick={() => {
              setMissing(false);
              if (!busy) onSend(example.question);
            }}
          >
            {example.label}
          </button>
        ))}
      </div>
    </section>
  );
}
