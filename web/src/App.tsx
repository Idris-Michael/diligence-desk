import { useEffect, useMemo, useState } from "react";
import {
  ask,
  getSchedule,
  review,
  verifyLog,
  type Action,
  type FieldResult,
  type QAResult,
  type ReviewDecision,
  type Schedule,
} from "./api";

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

function currentValue(f: FieldResult): string | null {
  return f.decision ? f.decision.final_value : f.value;
}

function SchedulePanel() {
  const [data, setData] = useState<Schedule | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [openKey, setOpenKey] = useState<string | null>(null);
  const [onlyReview, setOnlyReview] = useState(false);
  const [chain, setChain] = useState<{ intact: boolean; message: string; entries: number } | null>(null);

  useEffect(() => {
    getSchedule().then(setData, (e: unknown) => setError(String(e)));
    verifyLog().then(setChain, () => setChain(null));
  }, []);

  const key = (f: FieldResult) => `${f.contract_id}.${f.field}`;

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

  const queue = data.fields.filter((f) => f.status === "needs_review");
  const done = queue.filter((f) => f.decision).length;
  const open = data.fields.find((f) => key(f) === openKey) ?? null;

  function decided(f: FieldResult, decision: ReviewDecision) {
    setData((d) => d && { ...d, fields: d.fields.map((x) => (key(x) === key(f) ? { ...x, decision } : x)) });
    verifyLog().then(setChain, () => setChain(null));
  }

  return (
    <section className="schedule" aria-labelledby="sch-h">
      <div className="sch-head">
        <h2 id="sch-h">Diligence schedule</h2>
        <p className="muted">
          Run {data.run.id} · {data.run.model} · {data.fields.length} fields ·{" "}
          <strong className="flag">
            {done} of {queue.length} reviewed
          </strong>
        </p>
        {chain && (
          <p className={chain.intact ? "chain ok" : "chain bad"} title="Recomputed from the review log on load">
            Review log: {chain.entries} {chain.entries === 1 ? "entry" : "entries"} · {chain.message}
          </p>
        )}
        <p className="exports">
          Red-flag report from approved fields only:{" "}
          <a href={`/api/export.xlsx?run=${encodeURIComponent(data.run.id)}`}>XLSX</a> ·{" "}
          <a href={`/api/export.docx?run=${encodeURIComponent(data.run.id)}`}>DOCX</a>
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
                {FIELDS.map(([k]) => {
                  const f = m.get(k);
                  if (!f) return <td key={k} />;
                  const v = currentValue(f);
                  const cls = f.decision ? `decided ${f.decision.action}` : f.status;
                  return (
                    <td key={k}>
                      <button
                        className={`cell ${cls}${openKey === key(f) ? " active" : ""}`}
                        onClick={() => setOpenKey(openKey === key(f) ? null : key(f))}
                        title={f.decision ? `${f.decision.action}ed by ${f.decision.reviewer}` : f.status === "needs_review" ? "Needs review" : "Auto-approved"}
                      >
                        {v === null ? "rejected" : pretty(v)}
                        {f.decision && <span className="mark">{f.decision.action === "reject" ? "✗" : "✓"}</span>}
                      </button>
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {open && (
        <Evidence key={key(open)} f={open} runId={data.run.id} onClose={() => setOpenKey(null)} onDecided={decided} />
      )}
    </section>
  );
}

function Evidence({
  f,
  runId,
  onClose,
  onDecided,
}: {
  f: FieldResult;
  runId: string;
  onClose: () => void;
  onDecided: (f: FieldResult, d: ReviewDecision) => void;
}) {
  const current = currentValue(f);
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
        {current === null ? "Rejected" : pretty(current)}{" "}
        <span className="muted">· extracted “{pretty(f.value)}”, confidence {f.confidence}</span>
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
      {f.decision && (
        <p className="decision">
          {f.decision.action === "reject" ? "Rejected" : f.decision.action === "edit" ? "Edited" : "Accepted"} by{" "}
          {f.decision.reviewer} · {new Date(f.decision.ts).toLocaleString("en-GB")}
          {f.decision.note && <> · “{f.decision.note}”</>}
          <span className="hash" title={f.decision.hash}>
            #{f.decision.seq} · {f.decision.hash.slice(0, 10)}…
          </span>
        </p>
      )}
      <ReviewForm f={f} runId={runId} current={current} onDecided={onDecided} />
    </aside>
  );
}

function ReviewForm({
  f,
  runId,
  current,
  onDecided,
}: {
  f: FieldResult;
  runId: string;
  current: string | null;
  onDecided: (f: FieldResult, d: ReviewDecision) => void;
}) {
  const [reviewer, setReviewer] = useState(() => localStorage.getItem("ddesk.reviewer") ?? "");
  const [note, setNote] = useState("");
  const [value, setValue] = useState(current ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(action: Action) {
    setBusy(true);
    setError(null);
    localStorage.setItem("ddesk.reviewer", reviewer);
    try {
      const { decision } = await review({
        run_id: runId,
        contract_id: f.contract_id,
        field: f.field,
        action,
        seen_value: current ?? "",
        new_value: action === "edit" ? value : undefined,
        reviewer,
        note,
      });
      onDecided(f, decision);
      setNote("");
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="review" onSubmit={(e) => e.preventDefault()} aria-label="Review decision">
      <div className="row">
        <label>
          Reviewer
          <input value={reviewer} onChange={(e) => setReviewer(e.target.value)} placeholder="your name" />
        </label>
        <label>
          Value
          <input value={value} onChange={(e) => setValue(e.target.value)} />
        </label>
      </div>
      <label>
        Reason <span className="muted">(needed to edit, reject, or accept without a verified quote)</span>
        <textarea value={note} onChange={(e) => setNote(e.target.value)} rows={2} />
      </label>
      <div className="actions">
        <button type="button" className="accept" disabled={busy || !reviewer.trim() || current === null} onClick={() => void submit("accept")}>
          Accept
        </button>
        <button type="button" className="edit" disabled={busy || !reviewer.trim()} onClick={() => void submit("edit")}>
          Save edit
        </button>
        <button type="button" className="reject" disabled={busy || !reviewer.trim()} onClick={() => void submit("reject")}>
          Reject
        </button>
      </div>
      {error && <p className="error">{error}</p>}
    </form>
  );
}
