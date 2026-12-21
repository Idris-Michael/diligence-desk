export type Status = "auto_ok" | "needs_review";

export interface VerifiedQuote {
  doc_id: string;
  text: string;
  verified: boolean;
}

export interface FieldResult {
  contract_id: string;
  field: string;
  value: string;
  confidence: "high" | "medium" | "low";
  quotes: VerifiedQuote[];
  status: Status;
  reasons: string[];
  decision: ReviewDecision | null;
}

export type Action = "accept" | "edit" | "reject";

export interface ReviewDecision {
  seq: number;
  ts: string;
  action: Action;
  final_value: string | null;
  reviewer: string;
  note: string;
  hash: string;
}

export interface DecisionRequest {
  run_id: string;
  contract_id: string;
  field: string;
  action: Action;
  seen_value: string;
  new_value?: string;
  reviewer: string;
  note: string;
}

export interface Schedule {
  run: { id: string; model: string; prompt_version: string; finished_at: string };
  fields: FieldResult[];
}

export interface CheckedClaim {
  text: string;
  passage: string;
  quote: string;
  verified: boolean;
  source: string;
}

export interface QAResult {
  question: string;
  answerable: boolean;
  claims: CheckedClaim[];
  dropped: CheckedClaim[];
  passages: string[];
  shown: string;
}

async function json<T>(res: Response): Promise<T> {
  if (!res.ok) throw new Error(`${res.status} ${(await res.text()).slice(0, 200)}`);
  return (await res.json()) as T;
}

export const getSchedule = (run = "latest") =>
  fetch(`/api/schedule?run=${encodeURIComponent(run)}`).then((r) => json<Schedule>(r));

export const ask = (question: string) =>
  fetch("/api/ask", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ question }),
  }).then((r) => json<QAResult>(r));

export const review = (body: DecisionRequest) =>
  fetch("/api/review", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  }).then(async (r) => {
    if (r.status === 422) {
      const detail = ((await r.json()) as { detail: unknown }).detail;
      throw new Error(typeof detail === "string" ? detail : "Check the form: a field is missing or too long");
    }
    return json<{ decision: ReviewDecision }>(r);
  });

export const verifyLog = () =>
  fetch("/api/review/verify").then((r) => json<{ intact: boolean; message: string; entries: number }>(r));
