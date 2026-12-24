import type { DocumentView } from "./types";

export interface Example {
  label: string;
  question: string;
}

/** Demo questions D1, D2 and D4 of MASTER_CONTEXT.md, worded for the chosen filing. */
export function examplesFor(filing: DocumentView): Example[] {
  const year = filing.years.at(-1) ?? "";
  const missingBasis = filing.basis === "standalone" ? "consolidated" : "standalone";
  return [
    {
      label: "Profit growth without one-offs",
      question:
        `By how much did ${filing.company}'s profit before tax grow in ${year} excluding the ` +
        "non-recurring charge? What was the charge, why is it non-recurring, and how much of it " +
        "was gratuity?",
    },
    {
      label: "Free cash flow share of revenue",
      question:
        `What share of ${year} revenue did ${filing.company} keep as free cash flow, meaning ` +
        "operating cash flow less capital expenditure?",
    },
    {
      label: "A question it refuses",
      question: `What was ${filing.company}'s ${missingBasis} revenue in ${year}?`,
    },
  ];
}
