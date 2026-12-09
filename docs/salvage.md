# Salvage audit

**Status: the audit has not been done yet.** This file holds the checklist
from `docs/plan.md` §1 and empty tables, so nothing is invented. Fill it in
before any old code is ported. A rewrite must be justified by this table, not
by feel.

## Decision (3 lines, written last)

- KEEP: _not counted yet_
- PORT: _not counted yet_
- DISCARD: _not counted yet_

## A. Inventory (10 min)

- [ ] List every file with LOC and last-modified date.
- [ ] Tag each file: `prompt`, `config`, `algorithm`, `glue/IO`, `UI`,
      `script`, `notes`.
- [ ] Note the runtime it assumes (server, flags, quantization, context size).

## B. Does it run? (10 min, hard stop)

- [ ] Try the documented start path. Record: works / works with fixes / broken.
- [ ] If broken after 10 minutes, stop. "Broken" is a valid finding.

## C. Module scores (25 min)

| Module | Pure? (no I/O) | Tests? | Clear inputs/outputs? | Coupled to runtime/UI? | Understood in <5 min? | Verdict |
|---|---|---|---|---|---|---|
| | | | | | | |

Verdicts:
- **KEEP as data:** copy verbatim into `config/` (prompts, system messages,
  sampling parameters that worked, compose files, benchmark notes, model
  choices).
- **PORT:** rewrite behind a port, with a characterization test written first
  from the old behavior.
- **DISCARD:** glue code, custom daemons, ad-hoc UI, anything not understood
  in under 5 minutes and without tests.

## D. Root causes of the rot (10 min)

One line per pain point: what coupling caused it, and which ADR or guard in
the plan prevents it. If none does, add a guard or an ADR.

| Pain point | Coupling that caused it | Guard that prevents it |
|---|---|---|
| | | |

## E. Decision (5 min)

Fill in the three counts above. Port items become Phase 0–2 tasks.
