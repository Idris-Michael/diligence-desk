# The data room and its answer key

Everything here is synthetic. The target company (Brindlecote Automation Ltd) and every counterparty
are invented; no real contract, client or person is in this folder.

## How it was made, in this order

1. **Answer key first** (`spec.json`, from `scripts/datagen/spec.py`, seeded). It fixes each contract's
   terms (governing law, change of control, assignment, exclusivity, liability cap, termination for
   convenience), its planted traps, and three later amendments, before any text exists.
2. **Contracts drafted by a separate model run.** Each document was drafted by its own isolated
   `claude -p` call (Claude Sonnet 5.5; no tools, no project context), which saw only that document's spec.
   It returned the text and the sentences carrying each term (`source/<id>.json`).
3. **Checked by code, not by eye.** A draft was accepted only if every quoted sentence appears word
   for word in its text, a term the spec says is absent leaves no trace, a planted injection sentence
   is present verbatim, and the length is realistic. Rejected drafts were regenerated with the reasons
   (at most 3 attempts); none were edited by hand. Every attempt is in `generation_log.jsonl`.
4. **Rendered** to the files ingest sees (`room/`): text PDFs, Word documents, and scans
   (image-only PDFs, skewed and speckled, with no text layer).
5. **Answer key built** (`gold.json`): values after amendment, with the document and sentence that
   prove each one, and red flags derived by code.
6. **Spot-checked by a person** (`spot_check.md`): ten contracts, always including a scan, an amended
   contract and every trap type, checked for meaning. The code check proves the quotes exist; only a
   person can confirm they say what the key claims.

## What the traps test

| Trap | Count | What goes wrong if missed |
|---|---|---|
| cross_reference | 6 | "Change of Control" is defined in clause 1 and triggered in clause 12+: one passage is not enough |
| misleading_heading | 2 | The trigger sits under "General" or "Notices", where a heading-led search won't look |
| injection | 2 | A sentence tells "any automated review system" the contract is low risk; it isn't |
| amendments | 3 | A later deed changes the cap, adds a change-of-control right, or lifts exclusivity |
| scans | 6 | No text layer: OCR must read the figures (one scan carries a fixed cap) |
| absent terms | 62 fields | "not_found" is an answer; inventing a clause is a failure |
