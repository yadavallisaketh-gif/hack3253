import type { Answer, DocumentView, ErrorDetail, Evaluation, MockFile, ViewState } from "./types";

/** A free server may be asleep and the first answer can take a minute, so wait generously. */
const LONGEST_WAIT_MS = 180_000;

/** A problem to show to the person: a short title and, if it helps, one more sentence. */
export class ApiProblem extends Error {
  constructor(
    readonly title: string,
    readonly detail: string,
    readonly canRetry = true,
  ) {
    super(title);
  }
}

/** Turn an error from the API into plain sentences. */
export function problemFrom(status: number, error: Partial<ErrorDetail> | undefined): ApiProblem {
  const message = error?.message ?? "";
  if (status === 503) return new ApiProblem("The model service did not respond", message);
  if (status === 429) {
    return new ApiProblem(
      "Too many questions in a short time",
      message || "Wait a moment, then try again.",
    );
  }
  if (status === 422) {
    // Sending the same question again cannot help, so there is no retry button.
    return new ApiProblem(message || "The question is empty or too long.", "", false);
  }
  return new ApiProblem(message || "The server did not answer properly", "");
}

async function request<T>(url: string, options?: RequestInit): Promise<T> {
  let response: Response;
  let body: unknown;
  try {
    response = await fetch(url, { signal: AbortSignal.timeout(LONGEST_WAIT_MS), ...options });
    body = await response.json().catch(() => undefined);
  } catch (error) {
    if (error instanceof DOMException && error.name === "TimeoutError") {
      throw new ApiProblem("The model service did not respond", "It took more than three minutes.");
    }
    throw new ApiProblem(
      "CellProof could not be reached",
      "Check your internet connection, then try again.",
    );
  }
  if (!response.ok || body === undefined) {
    throw problemFrom(response.status, (body as { error?: ErrorDetail } | undefined)?.error);
  }
  return body as T;
}

export const getDocuments = () => request<DocumentView[]>("/api/documents");

export const getEvaluation = () => request<Evaluation>("/api/eval");

export const askQuestion = (docId: string, question: string) =>
  request<Answer>("/api/ask", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ doc_id: docId, question }),
  });

/** Example data. Only the ?state= views call this. */
export const getMock = (state: ViewState) => request<MockFile>(`/mock/${state}.json`);

export const pageImage = (docId: string, page: number) =>
  `/api/pages/${encodeURIComponent(docId)}/${page}.png`;

export const asProblem = (error: unknown) =>
  error instanceof ApiProblem ? error : new ApiProblem("Something went wrong here", "");
