import { useEffect, useMemo, useState } from "react";
import { ask, getSchedule, type FieldResult, type QAResult, type Schedule } from "./api";

const FIELDS: [string, string][] = [
  ["governing_law", "Governing law"],
  ["change_of_control", "Change of control"],
  ["assignment", "Assignment"],
  ["exclusivity", "Exclusivity"],
  ["liability_cap", "Liability cap"],
  ["liability_cap_text", "Cap as written"],
  ["termination_for_convenience", "Termination for convenience"],
];

const EXAMPLES = [
  "Which contracts let the counterparty terminate on a change of control of Brindlecote?",
  "What is the liability cap in the Master Services Agreement with Ashgrove Fulfilment Ltd?",
  "Does the target have to pay a termination fee to Vanta Systems?",
];

const REASON: Record<string, string> = {
  unverified_quote: "a quote is not in the document word for word",
  no_evidence: "no verified quote supports the value",
  confidence_medium: "model confidence medium",
  confidence_low: "model confidence low",
  weak_ocr: "evidence comes from a weak OCR scan",
  injection_screen: "a document addresses an automated reader",
  model_flagged_instructions: "model reported instructions in the documents",
};

const pretty = (v: string) => (v === "not_found" ? "—" : v.replaceAll("_", " "));

export function App() {
  return (
    <div className="page">
      <header className="masthead">
        <div>
          <p className="kicker">Project Brindlecote · buy-side due diligence</p>
          <h1>Diligence Desk</h1>
        </div>
        <p className="standfirst">
          43 data-room documents in, a cited schedule out. The model proposes; code checks every quote
          word for word and decides what a lawyer must review.
        </p>
      </header>
      <AskPanel />
      <SchedulePanel />
      <footer className="foot">
        Synthetic data room, contracts drafted by a separate model run. Claude via <code>claude -p</code>,
        embeddings by local nomic-embed-text, Postgres + pgvector, Prefect ingest.
      </footer>
    </div>
  );
}

function AskPanel() {
  const [question, setQuestion] = useState("");
  const [result, setResult] = useState<QAResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [seconds, setSeconds] = useState<number | null>(null);

  async function run(q: string) {
    setQuestion(q);
    setBusy(true);
    setError(null);
    setResult(null);
    const t0 = performance.now();
    try {
      setResult(await ask(q));
      setSeconds((performance.now() - t0) / 1000);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="ask" aria-labelledby="ask-h">
      <h2 id="ask-h">Ask the data room</h2>
      <form
        className="ask-form"
        onSubmit={(e) => {
          e.preventDefault();
          if (question.trim().length >= 3) void run(question.trim());
        }}
      >
        <input
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          placeholder="e.g. Which contracts need consent on a change of control?"
          aria-label="Question"
        />
        <button disabled={busy}>{busy ? "Reading…" : "Ask"}</button>
      </form>
      <div className="examples">
        {EXAMPLES.map((q) => (
          <button key={q} className="chip" onClick={() => void run(q)} disabled={busy}>
            {q}
          </button>
        ))}
      </div>

      {busy && <p className="muted">Retrieving passages, drafting claims, checking every quote…</p>}
      {error && <p className="error">Request failed: {error}</p>}
      {result && (
        <div className="answer">
          <ol className="claims">
            {result.claims.length === 0 && <li className="refusal">{result.shown}</li>}
            {result.claims.map((c, i) => (
              <li key={i}>
                <p>{c.text}</p>
                <blockquote>
                  <span className="src">{c.source}</span> “{c.quote}”
                  <span className="tick" title="Quote found word for word in the passage">
                    ✓ verified
                  </span>
                </blockquote>
              </li>
            ))}
          </ol>
          {result.dropped.length > 0 && (
            <details className="dropped">
              <summary>{result.dropped.length} claim(s) dropped: quote not found in the cited passage</summary>
              <ul>
                {result.dropped.map((c, i) => (
                  <li key={i}>
                    <s>{c.text}</s> <span className="src">{c.source || c.passage}</span>
                  </li>
                ))}
              </ul>
            </details>
          )}
          <p className="meta">
            Retrieved: {result.passages.join(" · ")}
            {seconds !== null && ` · ${seconds.toFixed(1)} s`}
          </p>
        </div>
      )}
    </section>
  );
}

function SchedulePanel() {
  const [data, setData] = useState<Schedule | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [open, setOpen] = useState<FieldResult | null>(null);
  const [onlyReview, setOnlyReview] = useState(false);

  useEffect(() => {
    getSchedule().then(setData, (e: unknown) => setError(String(e)));
  }, []);

  const rows = useMemo(() => {
    const byContract = new Map<string, Map<string, FieldResult>>();
    for (const f of data?.fields ?? []) {
      if (!byContract.has(f.contract_id)) byContract.set(f.contract_id, new Map());
      byContract.get(f.contract_id)!.set(f.field, f);
    }
    return [...byContract.entries()].filter(
      ([, m]) => !onlyReview || [...m.values()].some((f) => f.status === "needs_review"),
    );
  }, [data, onlyReview]);

  if (error) return <p className="error">Schedule unavailable: {error}</p>;
  if (!data) return <p className="muted">Loading schedule…</p>;

  const review = data.fields.filter((f) => f.status === "needs_review").length;

  return (
    <section className="schedule" aria-labelledby="sch-h">
      <div className="sch-head">
        <h2 id="sch-h">Diligence schedule</h2>
        <p className="muted">
          Run {data.run.id} · {data.run.model} · {data.fields.length} fields ·{" "}
          <strong className="flag">{review} sent to review</strong>
        </p>
        <label className="toggle">
          <input type="checkbox" checked={onlyReview} onChange={(e) => setOnlyReview(e.target.checked)} />
          Only contracts with fields to review
        </label>
      </div>
      <div className="grid-wrap">
        <table className="grid">
          <thead>
            <tr>
              <th scope="col">Doc</th>
              {FIELDS.map(([, label]) => (
                <th key={label} scope="col">
                  {label}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map(([cid, m]) => (
              <tr key={cid}>
                <th scope="row">{cid}</th>
                {FIELDS.map(([key]) => {
                  const f = m.get(key);
                  if (!f) return <td key={key} />;
                  return (
                    <td key={key}>
                      <button
                        className={`cell ${f.status}${open === f ? " active" : ""}`}
                        onClick={() => setOpen(open === f ? null : f)}
                        title={f.status === "needs_review" ? "Needs review" : "Auto-approved"}
                      >
                        {pretty(f.value)}
                      </button>
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {open && <Evidence f={open} onClose={() => setOpen(null)} />}
    </section>
  );
}

function Evidence({ f, onClose }: { f: FieldResult; onClose: () => void }) {
  return (
    <aside className="evidence" aria-label="Evidence">
      <div className="ev-head">
        <h3>
          {f.contract_id} · {FIELDS.find(([k]) => k === f.field)?.[1]}
        </h3>
        <button className="close" onClick={onClose} aria-label="Close">
          ×
        </button>
      </div>
      <p className="ev-value">
        {pretty(f.value)} <span className="muted">· confidence {f.confidence}</span>
      </p>
      {f.reasons.length > 0 ? (
        <ul className="reasons">
          {f.reasons.map((r) => (
            <li key={r}>Review: {REASON[r] ?? r}</li>
          ))}
        </ul>
      ) : (
        <p className="ok">Auto-approved: verified quote, high confidence, clean source.</p>
      )}
      {f.quotes.map((q, i) => (
        <blockquote key={i} className={q.verified ? "" : "bad"}>
          <span className="src">{q.doc_id}</span> “{q.text}”
          <span className={q.verified ? "tick" : "cross"}>{q.verified ? "✓ verified" : "✗ not in document"}</span>
        </blockquote>
      ))}
      {f.quotes.length === 0 && <p className="muted">No quote: the contract is silent on this.</p>}
    </aside>
  );
}
