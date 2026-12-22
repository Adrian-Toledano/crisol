# Config, deploy, dependencies and agents findings (Phase 15)

Reader scope: `config/**`, `deploy/**`, `pyproject.toml`, `uv.lock`,
`.claude/agents/*.md`, `CLAUDE.md`, `docs/decision-policy.md`. Method:
[../phase-9-method.md](../phase-9-method.md). Template:
[README.md](README.md). Docs-versus-code accuracy is covered by a separate
audit and is not repeated here.

Checks run: every dependency in `pyproject.toml` against `git grep` of its
import in `src` and `tests`; the `Settings` fields against
`config/crisol.example.yaml` (all 15 file keys present, `hf_token` is env
only and said so); the committed `deploy/runtime/llama-swap.yaml` against the
generator (a test already compares them, see
[test_llama_swap_config.py:223](../../../tests/unit/application/test_llama_swap_config.py#L223),
so no drift finding); the compose files, `.env.example`, eval data licence
files, and the six agent files against `CLAUDE.md` and
`docs/decision-policy.md`. No dependency is non-permissive or banned: the
import-linter contract "No ML training stacks in crisol" is in place and
`uv.lock` has no torch, transformers or unsloth.

| Id | Title | Principle | Public surface | Risk | Effort | Proposed commit |
|---|---|---|---|---|---|---|
| cda-01 | Coordinator agent forbids parallel coders, CLAUDE.md requires them | 9 | no | low | S | docs: coordinator agent follows the splitting directive (docs-only) |
| cda-02 | Coordinator and coder agents stop on a new port, dependency or ADR, policy grants it | 9 | no | low | S | docs: agents follow the conditional grant (docs-only) |
| cda-03 | Coordinator agent says never merge or tag, CLAUDE.md has two standing merge rules | 9 | no | low | S | docs: coordinator agent lists the standing merge rules (docs-only) |
| cda-04 | decision-policy and CLAUDE.md disagree on Phase 15 | 9 | no | low | S | docs: one rule for Phase 15 in the policy and CLAUDE.md (docs-only) |
| cda-05 | decision-policy keeps grants that are used up and a "takes effect when" sentence | 6, 9 | no | low | S | docs: retire the spent grants in the decision policy (docs-only) |
| cda-06 | Docs-only merge rule overlaps the README tier 3 rule | 9 | no | low | S | docs: say that README and licence wording are excluded from the docs-only merge (docs-only) |
| cda-07 | `psutil` is used once, for total RAM (still open from Phase 9) | 5, 8 | no | medium | M | refactor: read total RAM from the standard library (code-only) |
| cda-08 | `huggingface-hub` is in the dev group and the optional extra | 8 | no | low | S | chore(deps): one source for huggingface-hub (config-only) |
| cda-09 | Lower bounds are never tested | 8 | no | low | S | chore(deps): raise the floors to tested versions (config-only) |
| cda-10 | CLAUDE.md carries finished phase checkpoints and agents omit its token and cleanup rules | 6, 9 | no | low | S | docs: trim CLAUDE.md phase history (docs-only) |
| cda-11 | `.env` is mounted into the llama-swap container | 8 | no | low | S | chore: mount only llama-swap.yaml's folder without .env (config-only) |

Counts: 11 findings; risk low 10, medium 1, high 0. Nothing in `config/`
data (eval sets all carry an attribution and licence file) or the example
configs needed a finding.

## Findings

### cda-01: Coordinator agent forbids parallel coders, CLAUDE.md requires them

- **Rule or principle:** CLAUDE.md "Splitting work" directive; principle 9.
- **Where:** [crisol-coordinator.md:15-18](../../../.claude/agents/crisol-coordinator.md#L15-L18),
  [CLAUDE.md:76-93](../../../CLAUDE.md#L76-L93).
- **What is wrong:** the agent says "Run the coders one after the other,
  never in parallel, because commits share bootstrap/__init__.py,
  CHANGELOG.md and tests/contracts/harness.py". CLAUDE.md says "Split every
  task into as many small pieces as possible ... hand them to several agents
  at the same time ... keep about four writers at once", each in its own
  worktree, merged with `--no-ff`. A coordinator started with
  `--agent crisol-coordinator` follows the stricter agent text.
- **Cost of keeping:** the directive is silently ignored in the mode the
  project uses for checkpoints; the human is the bottleneck the directive
  was written to remove.
- **Benefit of changing:** one rule. The shared-file reason stays as the
  case where pieces do run in sequence.
- **Churn:** `.claude/agents` 5 commits, `CLAUDE.md` 30.
- **Proof:** sameness: coordinator.md:15-18 against CLAUDE.md:76-93; they
  say never and by default.
- **Public surface:** no.
- **Risk:** low, text only.
- **Proposed commit:** `docs: coordinator agent follows the splitting directive`, docs-only.
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none.

### cda-02: Coordinator and coder agents stop on a new port, dependency or ADR, policy grants it

- **Rule or principle:** `docs/decision-policy.md` "Conditional grant";
  CLAUDE.md "Stop before the checkpoint only when"; principle 9.
- **Where:** [crisol-coordinator.md:21-23](../../../.claude/agents/crisol-coordinator.md#L21-L23),
  [crisol-coder.md:41-43](../../../.claude/agents/crisol-coder.md#L41-L43),
  [decision-policy.md:92-100](../../../docs/decision-policy.md#L92-L100),
  [CLAUDE.md:62-65](../../../CLAUDE.md#L62-L65).
- **What is wrong:** both agents list "a new port, dependency or ADR is
  needed" as an unconditional stop. CLAUDE.md says that "no longer stops the
  work when the conditions in `docs/decision-policy.md` hold". The policy's
  own queue rule (decision-policy.md:76-78) still lists "a new port,
  dependency or ADR" as what stops the queue, so the policy also disagrees
  with its own grant.
- **Cost of keeping:** an agent stops where the owner has said not to, or a
  reader must guess which text wins.
- **Benefit of changing:** three places say the same: stop for a
  non-permissive or banned dependency, a layering break, a missing choice;
  otherwise go on and list it in the report.
- **Churn:** as cda-01; `docs/decision-policy.md` 3 commits.
- **Proof:** sameness, the four locations above; the first two say stop
  without a condition.
- **Public surface:** no.
- **Risk:** low, but wording of a stop rule: the owner should read it.
- **Proposed commit:** `docs: agents follow the conditional grant`, docs-only.
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none.

### cda-03: Coordinator agent says never merge or tag, CLAUDE.md has two standing merge rules

- **Rule or principle:** CLAUDE.md workflow, standing rules of 2026-12-20 and
  2026-12-22; principle 9.
- **Where:** [crisol-coordinator.md:37](../../../.claude/agents/crisol-coordinator.md#L37),
  [CLAUDE.md:31-39](../../../CLAUDE.md#L31-L39).
- **What is wrong:** the agent ends with "Never merge a PR or create a tag
  unless the user asks". CLAUDE.md lets the coordinator squash-merge a
  docs-only PR and a small code PR without asking (tags stay with the owner).
  The agent never states the conditions: CI green on the head commit, fresh
  locked `make check`, no real bug left, no port, dependency or default.
- **Cost of keeping:** the coordinator either stops on every docs PR or acts
  on CLAUDE.md alone and contradicts its own definition.
- **Benefit of changing:** the agent file carries the conditions, so they
  are checked the same way every time.
- **Churn:** as cda-01.
- **Proof:** sameness, coordinator.md:37 against CLAUDE.md:31-39.
- **Public surface:** no.
- **Risk:** low. It restates a grant the owner already gave; no new power.
- **Proposed commit:** `docs: coordinator agent lists the standing merge rules`, docs-only.
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** cda-01, cda-02 (same file; apply in one pass or in order).

### cda-04: decision-policy and CLAUDE.md disagree on Phase 15

- **Rule or principle:** principle 9; owner decision recorded in
  [README.md](README.md) "Status".
- **Where:** [CLAUDE.md:39](../../../CLAUDE.md#L39),
  [decision-policy.md:122](../../../docs/decision-policy.md#L122),
  [decision-policy.md:130](../../../docs/decision-policy.md#L130),
  [decision-policy.md:138-140](../../../docs/decision-policy.md#L138-L140).
- **What is wrong:** three statements: "Phase 15 still needs the user" (CLAUDE.md),
  "Phase 15 (consolidation) is not covered" (twice), and "the coordinator
  applies the low-risk behavior-preserving [Phase 15 findings]". The README
  status then records a third level: the owner approved a named list of
  findings. A reader cannot tell what the coordinator may do alone.
- **Cost of keeping:** each Phase 15 batch needs a fresh argument about which
  sentence applies.
- **Benefit of changing:** one sentence: the owner approves a list of
  findings, the coordinator applies exactly that list.
- **Churn:** `CLAUDE.md` 30, `decision-policy.md` 3.
- **Proof:** sameness, the four line ranges above.
- **Public surface:** no.
- **Risk:** low, but it is an authority rule; owner reads the new wording.
- **Proposed commit:** `docs: one rule for Phase 15 in the policy and CLAUDE.md`, docs-only.
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none.

### cda-05: decision-policy keeps grants that are used up and a "takes effect when" sentence

- **Rule or principle:** principle 6 (no dead text), 9.
- **Where:** [decision-policy.md:110-111](../../../docs/decision-policy.md#L110-L111),
  [decision-policy.md:114-122](../../../docs/decision-policy.md#L114-L122),
  [decision-policy.md:132-135](../../../docs/decision-policy.md#L132-L135).
- **What is wrong:** "This takes effect when the owner approves this policy
  and the stop rule in `CLAUDE.md` is updated to match": both happened
  (CLAUDE.md:62-65 is updated). The release grant for "Phases 12, 14 and 13
  ... v0.10.0, v0.11.0, v0.12.0" is spent, those tags exist. The 75 minute
  machine-time window names Phase 14 and 13 runs that are finished.
- **Cost of keeping:** a new reader may think a grant is still open, or that
  the new-dependency right is pending.
- **Benefit of changing:** the policy lists only live grants; the spent ones
  move to one dated line ("used 2026-12-22, v0.10.0 to v0.12.0").
- **Churn:** `decision-policy.md` 3 commits.
- **Proof:** absence: `git tag` shows v0.10.0, v0.11.0, v0.12.0 (and v0.12.2);
  `git grep -n "takes effect when" docs` finds only this sentence.
- **Public surface:** no.
- **Risk:** low; deleting the record of a grant is only safe if the dated
  line stays.
- **Proposed commit:** `docs: retire the spent grants in the decision policy`, docs-only.
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** cda-04 (same file).

### cda-06: Docs-only merge rule overlaps the README tier 3 rule

- **Rule or principle:** principle 9; decision-policy tier 3.
- **Where:** [CLAUDE.md:33-37](../../../CLAUDE.md#L33-L37),
  [decision-policy.md:19-21](../../../docs/decision-policy.md#L19-L21),
  [decision-policy.md:45-49](../../../docs/decision-policy.md#L45-L49).
- **What is wrong:** tier 1 and CLAUDE.md allow the coordinator to merge any
  PR that changes only docs. Tier 3 says public wording ("README, licence
  notices") and the README review always belong to the owner. A PR that
  edits only `README.md` meets both rules.
- **Cost of keeping:** the coordinator may merge a README change unseen, or
  stop on a harmless typo fix, depending on which line it read first.
- **Benefit of changing:** one exclusion sentence, "except README.md, LICENSE,
  NOTICE and `docs/licenses.md`", in CLAUDE.md and tier 1.
- **Churn:** as cda-04.
- **Proof:** sameness: the three line ranges above.
- **Public surface:** no.
- **Risk:** low; it makes the stricter reading explicit.
- **Proposed commit:** `docs: say that README and licence wording are excluded from the docs-only merge`, docs-only.
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** cda-04.

### cda-07: `psutil` is used once, for total RAM (still open from Phase 9)

- **Rule or principle:** `docs/decision-policy.md` "A dependency must carry
  its own weight"; principle 8, 5.
- **Where:** [nvidia_smi.py:16](../../../src/crisol/infrastructure/hardware/nvidia_smi.py#L16),
  [nvidia_smi.py:237-244](../../../src/crisol/infrastructure/hardware/nvidia_smi.py#L237-L244),
  [pyproject.toml:14](../../../pyproject.toml#L14),
  [pyproject.toml:35](../../../pyproject.toml#L35) (`types-psutil`).
- **What is wrong:** one call, `psutil.virtual_memory().total // MIB`. The
  Phase 9 finding deps-05 proposed the standard library
  (`os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")`) and the repo
  still carries both pins. The policy now says "a dependency used in one
  small place is a reason to write that place ourselves".
- **Cost of keeping:** 2 pins and a compiled wheel for one number; the
  `except Exception` at nvidia_smi.py:139 exists because psutil "can fail in
  many ways".
- **Benefit of changing:** 2 dependencies fewer (psutil has no transitive
  ones in `uv.lock`), 1 ADR line less to maintain in `docs/licenses.md:74-75`.
- **Churn:** `pyproject.toml` 39 commits; `nvidia_smi.py` not counted.
- **Proof:** absence: `git grep -nE "^\s*(import|from) psutil" src` gives one
  line, `nvidia_smi.py:16`; `git grep -n psutil src scripts` shows no other
  module. Sameness is not needed.
- **Public surface:** no.
- **Risk:** medium: one test patches `psutil`; plan section 6 names the
  dependency, and dropping a dependency needs the owner's say.
- **Proposed commit:** `refactor: read total RAM from the standard library`
  (code-only), then `chore(deps): drop psutil and types-psutil` (config-only).
- **Expected effect on execution time:** none measurable; confirm with
  `crisol perf` import probe.
- **Effort:** M.
- **Depends on:** none.

### cda-08: `huggingface-hub` is in the dev group and the optional extra

- **Rule or principle:** principle 8; policy "carry its own weight".
- **Where:** [pyproject.toml:25-27](../../../pyproject.toml#L25-L27),
  [pyproject.toml:37](../../../pyproject.toml#L37),
  [test_hub_store.py:419](../../../tests/unit/infrastructure/modelstore/test_hub_store.py#L419).
- **What is wrong:** the same pin `huggingface-hub>=2.8,<3` is written twice,
  once in `hf` and once in `dev`. The dev copy exists for one test that does
  `pytest.importorskip("huggingface_hub")`; the other hub tests use a fake
  module (`hub_model_store_support.py`).
- **Cost of keeping:** two pins to bump together; a change in one edits the
  floor silently while `uv sync` still installs the dev copy.
- **Benefit of changing:** one line. Either `dev` points at the extra
  (`crisol-ai[hf]`) or CI runs `uv sync --locked --extra hf`.
- **Churn:** `pyproject.toml` 39 commits.
- **Proof:** sameness: pyproject.toml:26 and :37 are the same string; absence:
  `git grep -n "huggingface_hub" tests` shows the real import in one test
  only; the rest use the fake.
- **Public surface:** no (the extra name `hf` is unchanged).
- **Risk:** low; `uv.lock` is regenerated and CI proves it.
- **Proposed commit:** `chore(deps): one source for huggingface-hub`, config-only.
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none.

### cda-09: Lower bounds are never tested

- **Rule or principle:** principle 8; a floor that no run installs is a
  claim without evidence.
- **Where:** [pyproject.toml:9-15](../../../pyproject.toml#L9-L15),
  [pyproject.toml:29-36](../../../pyproject.toml#L29-L36),
  [ci.yml:21](../../../.github/workflows/ci.yml#L21).
- **What is wrong:** floors such as `pydantic>=2.7`, `typer>=0.12`,
  `httpx>=0.27`, `rich>=13.7`, `pydantic-settings>=2.3` sit beside a lock
  that resolves 2.14.4, 0.29.3, 0.29.0, 15.0.0 and 2.16.4. CI runs only
  `uv sync --locked`, so nothing installs the floors. `types-PyYAML` and
  `types-psutil` have no bound, and dev tools sit at `ruff>=0.5` and
  `mypy>=1.10` while the lock has 0.17.6 and 2.4.1 (the ruff config uses
  preview rules the 0.5 line may not accept).
- **Cost of keeping:** a user who installs `crisol-ai` next to an older
  pydantic or typer gets an error the project never saw.
- **Benefit of changing:** one of two, owner's choice: a CI job with
  `uv sync --resolution lowest-direct` and a test run, or raise each floor to
  the oldest version that run passes on (a step of one or two lines each).
- **Churn:** `pyproject.toml` 39 commits.
- **Proof:** absence: `git grep -n "lowest" .github Makefile pyproject.toml`
  shows nothing; the lock versions above come from `uv.lock`.
- **Public surface:** no (the wheel metadata changes, the commands do not).
- **Risk:** low if only the floors are raised; a lowest-direct CI job may
  expose real incompatibilities, which would be separate findings.
- **Proposed commit:** `chore(deps): raise the floors to tested versions`, config-only.
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** cda-07, cda-08 (they change the same lines).

### cda-10: CLAUDE.md carries finished phase checkpoints and agents omit its token and cleanup rules

- **Rule or principle:** principle 6, 9.
- **Where:** [CLAUDE.md:70-76](../../../CLAUDE.md#L70-L76),
  [CLAUDE.md:95-116](../../../CLAUDE.md#L95-L116),
  [crisol-coordinator.md](../../../.claude/agents/crisol-coordinator.md).
- **What is wrong:** the batch rule lists checkpoint numbers for Phases 1, 3
  and 4 ("Phase 2 is dropped ... commits 42-46 stay deferred", "Phase 4 ...
  51-73, v0.4.0"), all released and recorded in `docs/plan.md`. Meanwhile the
  token-budget directive, the resume note and the "after a release, delete
  merged branches" rule live only in CLAUDE.md; the coordinator agent has
  seven steps and none of them. The coordinator also never mentions the
  `code-review` skill that CLAUDE.md requires at each checkpoint.
- **Cost of keeping:** every session loads about 8 lines of finished
  history, and the one agent that runs the checkpoints does not carry three
  rules it must obey.
- **Benefit of changing:** the history moves to the plan; the coordinator
  file gets three short steps (code review, resume note, branch cleanup).
- **Churn:** `CLAUDE.md` 30 commits.
- **Proof:** absence: `git tag` has v0.2.0, v0.4.0 (and later); `git grep -n
  "resume note\|delete the merged" .claude/agents` finds nothing.
- **Public surface:** no.
- **Risk:** low.
- **Proposed commit:** `docs: trim CLAUDE.md phase history`, docs-only; the agent edit may ride in cda-03's commit since it is the same file.
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** cda-03.

### cda-11: `.env` is mounted into the llama-swap container

- **Rule or principle:** principle 8 (least access); decision-policy tier 3
  ("anything that touches the owner's running stack"), so the owner decides.
- **Where:** [compose.yaml:17-23](../../../deploy/runtime/compose.yaml#L17-L23),
  [compose.cpu.yaml:15](../../../deploy/runtime/compose.cpu.yaml#L15).
- **What is wrong:** `./:/app/cfg:ro` exposes the whole folder, including
  `.env`, to a container on host networking. The comment says "Keep secrets
  out of this folder", and `.env` today holds only a models path and image
  tags, so nothing leaks now. The mount exists because Crisol writes
  `llama-swap.yaml` by rename (ADR-0024). A future `.env` key such as a token
  would be exposed without anyone deciding so.
- **Cost of keeping:** a standing rule in a comment instead of a structure.
- **Benefit of changing:** move generated config to `deploy/runtime/cfg/`
  and mount only that, so `.env`, compose files and the install script stay
  outside the container. It touches `llama_swap_config` default and the
  test at test_llama_swap_config.py:223.
- **Churn:** `deploy/runtime/.env.example` 3 commits.
- **Proof:** sameness: both compose files mount `./`; absence: no listed
  `.env` key is a secret (`deploy/runtime/.env.example`).
- **Public surface:** yes: the default `llama_swap_config` path and the
  user's compose setup change.
- **Risk:** medium in effect (user stack, a config path default), low in code.
  Likely better closed as "kept, comment is enough"; the owner decides.
- **Proposed commit:** `chore: mount only the generated llama-swap folder`, config-only.
- **Expected effect on execution time:** none.
- **Effort:** M.
- **Depends on:** none.

## Checked and dropped

- Deploy drift: the committed `llama-swap.yaml` matches the generator and a
  test enforces it. No finding.
- Config keys never read: all `Settings` fields appear in
  `config/crisol.example.yaml`; the `models.yaml` keys are validated by the
  loader, which rejects unknown keys. No finding.
- Eval data (`config/bench/bfcl`, `ifeval`, `gsm8k`): each folder has an
  ATTRIBUTION file and its licence text (Apache-2.0 or MIT). No finding.
- `pydantic-settings`, `rich`, `typer`, `httpx`, `pyyaml`: each is imported
  in `src` (18 files for rich, 24 for typer, 9 for httpx). They carry their
  weight.
- `respx` (9 test files), `import-linter` (Makefile `lint-imports`): used.
- Mutmut `also_copy` names `install.sh`, `quickstart.sh`, `scripts`: all exist.
- Agent `model: sonnet` in all six files and the hard-coded trailer in
  `crisol-coder.md:23` ("Claude Sonnet 5.5"): the trailer will go stale with
  the model; dropped as too small to commit alone.
