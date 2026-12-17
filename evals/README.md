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
   and was not accepted unseen. Run 1 and a single-contract smoke run got it right. This is open, and
   is the starting point for the v1 → v2 work in step 8.
4. **The review queue is all correct answers.** Every field sent to review in run 1 was right: the
   confidence the model reports does not yet separate right from wrong. Run 2's one wrong field was in
   the queue too. Shrinking the queue without letting a wrong answer through is the other step 8 target.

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
