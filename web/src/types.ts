// The shapes the API sends. They match engine/answer_models.py and api/schemas.py;
// tests/test_web.py compares the field names.

export type AnswerStatus = "verified" | "warning" | "needs_choice" | "refused";
export type GateState = "pass" | "warn" | "fail" | "not_run";

/** Fractions of the page, from the top left corner. */
export interface BBox {
  x0: number;
  y0: number;
  x1: number;
  y1: number;
}

export interface CellView {
  cell_id: string;
  label: string;
  raw_text: string;
  unit: string;
  period: string;
  pdf_page: number;
  printed_page: number;
  bbox: BBox | null;
  manual_fix: boolean;
}

export interface Reconciles extends CellView {
  result: string;
}

export interface ResultView {
  name: string;
  label: string;
  value: string;
  display: string;
  unit: string;
  period: string;
  metric: string;
  cell_ids: string[];
}

export interface NoteView {
  note_id: string;
  label: string;
  text: string;
  pdf_page: number;
  printed_page: number;
  bbox: BBox;
  reason: "why" | "check";
}

export interface GateResult {
  gate: string;
  state: GateState;
  detail: string;
}

export interface Choice {
  label: string;
  question: string;
  display: string | null;
}

export interface Refusal {
  asked: string;
  gate: string | null;
  reason: string;
  suggestion: string;
}

export interface Answer {
  run_id: string;
  status: AnswerStatus;
  headline: string;
  results: ResultView[];
  program: string | null;
  operands: CellView[];
  notes: NoteView[];
  reconciles_with: Reconciles | null;
  gates: GateResult[];
  warnings: string[];
  choices: Choice[];
  refusal: Refusal | null;
  model: string | null;
  prompt_version: string;
  year_note: string | null;
  saved_answer: boolean;
  saved_at: string | null;
  latency_ms: number;
}

export interface Example {
  label: string;
  question: string;
}

export interface DocumentView {
  id: string;
  company: string;
  title: string;
  basis: string;
  currency: string;
  source_url: string;
  pdf_pages: number;
  printed_offset: number;
  years: string[];
  pages: number[];
  examples: Example[];
}

export interface ErrorDetail {
  code: string;
  message: string;
}

// GET /api/eval ---------------------------------------------------------------------------

export interface Count {
  numerator: number;
  denominator: number;
}

export interface EvalSet {
  set: string;
  metrics: Partial<Record<string, Count>>;
}

export interface EvalSystem {
  name: string;
  sets: EvalSet[];
}

export interface Evaluation {
  measured: boolean;
  run_at?: string;
  commit?: string;
  model?: string;
  note?: string;
  systems?: EvalSystem[];
  failures?: { group: string; count: number }[];
  faults?: { caught: number; total: number };
}

// Example data for the ?state= views -------------------------------------------------------

export const VIEW_STATES = [
  "empty",
  "loading",
  "verified",
  "warning",
  "needs_choice",
  "refused",
  "error",
  "saved",
] as const;
export type ViewState = (typeof VIEW_STATES)[number];

export interface MockFile {
  mock: true;
  state: ViewState;
  question: string;
  answer: Answer | null;
  error: ErrorDetail | null;
}
