# Extraction runs

Each run puts all 40 contracts (plus their 3 amendments) through the extraction agent and scores the
result against the answer key in [`data/gold.json`](../data/gold.json) with `ddesk eval`. The full reports
are the JSON files in this folder. Every number below comes from those files.

Model: `claude-sonnet-5-5` through `claude -p` (subscription), 4 contracts at a time, prompt `extract-v1`.

| | run 1 `20261217T013228` | run 2 `20261217T013853` |
|---|---|---|
| Field accuracy (266 graded fields) | 266/266 | 265/266 |
| Accuracy of fields accepted without review | 210/210 | 203/203 |
| Fields sent to review | 58/280 (20.7%) | 65/280 (23.2%) |
| `not_found` precision / recall | 62/62 · 62/62 | 62/62 · 62/62 |
| Quotes found word for word in the cited document | 244/244 | 251/251 |
| Red flags caught (58 in the key) | 58/58 | 58/58 |
| Red flags accepted without review (release gate: 0) | 0 | 0 |
| Model requests (one retry each run) | 41 | 41 |
| Tokens in / out (measured by the CLI) | 307,809 / 41,531 | 309,376 / 42,319 |
| Wall time | 82 s | 77 s |

Field accuracy counts 266 of 280 fields because the 14 fees-based cap texts are long phrases. Only their
cap type is graded, under `liability_cap`.

## What the runs showed

1. **The grader was wrong, not the model.** Run 1 first scored 264/266: both misses were "New York"
   against the key's "the State of New York". The comparison now drops "the State of", and a test pins
   it. Run 1 is reported here re-scored with the fixed grader.
2. **Retries were sent without the error.** A unit test written after run 1 found that PydanticAI 2.81
   reports a rejected answer as a `ToolReturnPart`, not a `RetryPromptPart`, so the `claude -p` wrapper
   re-sent the earlier answer with no reason attached. In run 1, one contract retried that way. Fixed
   before run 2.
3. **Run-to-run variation on an amendment.** C31-A1 replaces C31's liability clause by reference. Run 2
   reported the old £500,000 cap instead of £4,000,000, but at medium confidence, so it went to review
   and was not accepted unseen. Run 1 and a single-contract smoke run got it right. Still open: the
   field goes to review, and a lawyer's edit corrects it on the review log.
4. **The review queue is all correct answers.** Every field sent to review in run 1 was right: the
   confidence the model reports does not yet separate right from wrong. Run 2's one wrong field was in
   the queue too. Shrinking the queue without letting a wrong answer through is still open.

## Why fields go to review

Reasons attached to fields (a field can have several), from `extractions.reasons`:

| Reason | run 1 | run 2 |
|---|---|---|
| Model confidence medium | 36 | 42 |
| Model confidence low | 1 | 0 |
| Injection found by the code screen (C10, C12: every field) | 14 | 14 |
| Injection reported by the model (the same two contracts) | 14 | 14 |
| Quote read from a weak-OCR scan (C07, C11) | 12 | 12 |
| Quote not found word for word | 0 | 0 |

# Retrieval and cited QA (step 5)

`ddesk retrieval-eval` asks one templated question per fact in the answer key (174 questions, each naming
the contract type and counterparty) and checks whether a chunk holding the key's own quote is in the top 5.
Measured 2026-12-21, nothing tuned:

| Ranker | plain chunks | chunks embedded with the document title |
|---|---|---|
| vector (nomic-embed-text, pgvector HNSW) | 0.667 | 0.661 |
| keyword (Postgres full text, OR query) | 0.184 | 0.259 |
| hybrid (reciprocal rank fusion) | 0.494 | 0.454 |

What this showed:
- Hybrid lost to vector alone. The keyword ranker is weak here: questions share words such as "agreement"
  and "termination" with most clauses, and fusion lets that noise push the right chunk down. Example: the
  C01 liability clause is rank 1 by vector and rank 8 after fusion. `ddesk ask` therefore defaults to vector.
- Adding the document title (both parties) to each chunk helped keyword search and did not help vector search.
- Most vector misses land in the right contract but the wrong clause, mainly short boilerplate (governing
  law: 20 of 36 questions; assignment: 23 of 30). Next candidates: a cross-encoder reranker over the top 30,
  or chunk-level headings in the embedding text. Neither is measured yet.

`ddesk ask` runs retrieval in code, then a PydanticAI agent writes claims that each name a passage id and a
quote. The output validator gives the model one chance to fix a quote that is not word for word in its
passage; after that, code drops the claim. If no claim survives, the answer is "The data room does not
answer this."

First live fault: the prompt labelled passages by source ("C32 cl. 12"), which is not unique when a clause
has no number, so the code keyed them by chunk id. The model was never shown the id and cited the source
label, so every claim failed the check and was dropped. That was safe (nothing uncited was shown) but useless.
Fix: each passage carries `id="P760"` plus `source="C32 cl. 12"`, and the instructions say to cite by id.
After the fix, all three demo questions (a cap, a cross-contract change-of-control question and an
unanswerable one) returned only verified claims, or a refusal. This is three hand-run questions, not an eval.

## Step 8: cross-contract questions (qa-v1 → qa-v2)

Symptom: in the UI, "Which contracts need consent or give a termination right on a change of control?" gave
a cited, verified answer that left out C03 and C07. Every claim it made was true, but the list was not complete.

Cause: the QA agent only saw the top 5 retrieved passages. A question about the whole data room needs every
contract, and five passages from one clause type cannot cover 43 contracts. The citation check does not catch
this, because it verifies what was said, not what was left out.

Fix (qa-v2): the agent also receives the lawyer-approved schedule rows as passages (`S1`, `S2` ...; label
"C31 schedule: Liability cap"). Each row carries the clause quote the value came from, so the same word-for-word
check applies. Rows with no evidence, or where the contract is silent, are left out. The answer now returns a
`contracts` list; code keeps only contracts backed by a verified claim and reports the rest as unsupported.

`ddesk qa-eval` asks 12 questions of the form "which contracts have value X for field Y" (change of control,
assignment, exclusivity, uncapped liability, termination for convenience). The gold set is every contract the
answer key gives that value: 98 matches in total. Same run, same model (claude-sonnet-5-5 via `claude -p`),
measured 2026-12-21:

| | v1 (top-5 passages) | v2 (+ approved schedule rows) |
|---|---|---|
| contracts named and supported | 24 | 72 |
| correct | 22 | 72 |
| recall | 0.224 | 0.735 |
| precision | 0.917 | 1.0 |
| claims dropped by the quote check | 0 | 0 |
| median seconds per question | 6.4 | 7.8 |

What is still missed: 26 contracts. For 25 of them the field is still pending review, so there is no approved
row to give the model; recall rises only as lawyers clear the queue, which is the intended order. One miss had
an approved row and the model left it out. C03 and C07 are still missed on the termination-right question
because their change-of-control fields are pending.

Caveats: the v1 column already uses the v2 output shape (a `contracts` list), so it measures retrieval alone,
not the old prompt. Twelve questions is a small set. The questions are generated from the answer key's own
values, so they are easier than a lawyer's free-text question.
