import type { Answer, BBox, CellView, NoteView } from "./types";

/** Something on a page that a button can open. */
export interface Place {
  id: string;
  kind: "cell" | "note" | "match";
  page: number;
  bbox: BBox | null;
  caption: string;
}

/** What to show now. A new object is made for each click, so the same cell can be opened twice. */
export interface Target {
  page: number;
  ids: string[];
}

const MATCH = "match:";

const fromCell = (cell: CellView, kind: "cell" | "match"): Place => ({
  id: kind === "match" ? MATCH + cell.cell_id : cell.cell_id,
  kind,
  page: cell.pdf_page,
  bbox: cell.bbox,
  caption: `${cell.raw_text} (${cell.unit}), ${cell.label}, ${cell.period}`,
});

const fromNote = (note: NoteView): Place => ({
  id: note.note_id,
  kind: "note",
  page: note.pdf_page,
  bbox: note.bbox,
  caption: `a sentence from note ${note.label}`,
});

export function placesOf(answer: Answer): Place[] {
  const match = answer.reconciles_with;
  return [
    ...answer.operands.map((cell) => fromCell(cell, "cell")),
    ...answer.notes.map(fromNote),
    ...(match ? [fromCell(match, "match")] : []),
  ];
}

export const matchId = (cell: CellView) => MATCH + cell.cell_id;

/** Open the first of these places, and mark the others when they are on the same page. */
export function targetFor(places: Place[], ids: string[]): Target | null {
  const first = places.find((place) => place.id === ids.find((id) => places.some((p) => p.id === id)));
  return first ? { page: first.page, ids } : null;
}
