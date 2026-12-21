# Phase 9 review method

How the read-only readers (R1 to R8) review the code and write findings. The
source of truth is `docs/plan.md` section "Phase 9". This file is the working
form of it. Findings use the template in
[phase-9-findings/README.md](phase-9-findings/README.md).

## How a reader works

- A reader is read only. It writes exactly one file, its own findings file
  under `docs/research/phase-9-findings/`, and nothing else.
- A reader never edits `src/`, `tests/`, `config/`, `docs/plan.md` or any
  other file. A fix is a proposal in a finding, never a change.
- A reader reads the whole area it owns, not only the files a tool flagged.
  Tool output is a hint, never a finding.
- Every finding follows the template and carries its proof. A claim without
  proof is dropped.
- Stop when the next finding costs more than it saves (principle 12).

## Reviewer checklist (the 13 principles)

Cite the number in each finding.

1. **Clean code, not a dogma.** Name the rule applied (CLAUDE.md, plan §0 or a
   named principle) and state cost and benefit. A rule that costs more than it
   gives is rejected, with the reason written down.
2. **Soft software.** Does the finding make a change cheaper? Rank by churn
   and by files touched per typical change (add a probe, a CLI option, a
   setting).
3. **Boundaries are respected.** The import-linter contracts stay. Also look
   for what the linter cannot see: application code that knows CLI wording,
   domain types that carry presentation.
4. **Code or tests, never both in one commit.** A refactor changes `src/` only
   and the existing tests pass untouched. A test commit changes tests only,
   `src/` stays byte-identical, mutation survivors per module do not grow,
   line coverage does not fall, and each removed test names the test that
   keeps the same behavior. Missing tests get a characterization-test commit
   first. Each finding proposes a code-only or a tests-only commit.
5. **Do the same with less.** Deleting code is a first-class result. The main
   number is execution time (`crisol perf compare`). Lines removed is a soft
   metric. Also count files, settings keys, CLI options, ports, dependencies
   and doc pages.
6. **Code is a liability, features are assets.** One-line cost and benefit per
   finding. Code no test, doc or use path reaches is a removal candidate; the
   user decides. Deferred work (Phase 8) is marked, not removed.
7. **Readability is an asset.** Check function length and nesting, names, and
   whether the first screen of a module explains it. Quote an example.
8. **No dependency hell.** External: no new dependency without an ADR; each
   existing one is justified or dropped; check pins and `uv.lock`. Internal:
   few imports per module, no cycles, no module everything imports; count
   fan-in and fan-out and flag hubs.
9. **Do not repeat code.** Merge at the third occurrence, or sooner when the
   copies must always change together. A second copy alone does not justify an
   abstraction. Duplicate tests and docs count.
10. **Two-way doors first.** Small, reversible changes first. A change to the
    public surface needs the user's say.
11. **The agents too.** R8 only: agent definitions, CLAUDE.md and
    `docs/lessons-learned.md`; proposals only, the user decides.
12. **A budget and a stop rule.** Stop when the next finding costs more than
    it saves.
13. **Design metrics, measured the same way every time.** Quote the figure
    from `design.csv` (files per change, churn, coupling, size, robustness)
    when a finding moves one. Time figures come from `crisol perf compare`.

## How to prove absence

A removal or "unused" finding states which of these were run and what they
showed. One hint is not proof.

- `git grep -n <name>` over the whole repo (src, tests, docs, config,
  deploy, Makefile). List the hits, or write "no hits".
- `git grep -n` for the name as a string too: settings keys, `CRISOL_*`
  variables, CSV column names and CLI option names are used as text.
- `make review-hints`: runs `vulture` and `coverage` from throwaway
  `uv run --isolated --frozen --with ...` environments, plus repeated-line and
  churn hints. It writes nothing under `src/`. It needs network the first time
  to fetch the tools; without network it says so and still exits 0. Its
  output is a hint for the reader.
- Coverage: a line the fast suite never runs is a candidate, not proof; look
  for a `slow` test or a doc that uses it.
- For sameness (a duplicate), show both places side by side by file:line and
  say what differs, if anything.

## What a finding must contain

Every field of the template, in order: id (`area-NN`), title, rule or
principle cited, where (file:line links), what is wrong, cost of keeping,
benefit of changing, churn, proof, public surface yes or no, risk, proposed
commit title, expected effect on execution time, effort, depends on. Each
findings file starts with a one-line-per-finding summary table.

## How to rank

Order by value over cost, using these inputs.

- **Churn:** commits touching the file.
  `git log --name-only --pretty=format: -- <path> | grep . | sort | uniq -c | sort -rn`
  (`make review-hints` prints the top 20 for `src/`). A large file that
  changes often ranks first.
- **Size:** lines in the file or the duplicated block.
- **Risk:** low (private code, tests cover it), medium (tests thin or many
  callers), high (public surface, I/O formats, or no tests).
- **Cost and benefit:** what keeping costs per change against what the change
  gives. Two-way doors come before one-way doors.

## Public surface

A change here needs a changelog line and the user's say. The public surface is:

- commands and command groups of `crisol`;
- options and arguments of each command;
- `--help` text of `crisol` and of every group and command;
- settings keys and `CRISOL_*` environment variables;
- CSV headers (`bench.csv`, `perf.csv`, `design.csv`, tuning and eval
  results);
- config file formats and keys (`config/` and `models.yaml`).

The text of each of these is compared before and after a refactor.

## Out of scope

- New features, new ports, new dependencies (these need the plan or an ADR).
- Behavior changes of any kind.
- Model quality (the eval harness measures it).
- Work deferred on purpose (Phase 8) and the server (ADR-0022): mark, do not
  remove.
- Anything on the GPU or needing the user's hardware.
- Editing files: a reader proposes, it does not apply.
