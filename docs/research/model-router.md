# Model router: plan draft (for the owner to review)

Status: DRAFT, 2026-12-21. Nothing here is built or decided. Source of the
request: the "PRIORITY: a model router" entry in `docs/backlog.md`. This note
only uses what was read in the repository; guesses are marked GUESS and
things not checked are marked NOT VERIFIED.

## 1. The problem and what you gain

Today a person (or an editor config) names one model for every request. The
machine has one 8 GB GPU and two registered models, `qwen3-1.7b-q8_0` (the
default, `config/models.yaml`) and `qwen3-8b-q4_k_m`. Only one is loaded at a
time (ADR-0005, runtime.md says not to add llama-swap `groups`).

Measured numbers we have (runtime.md, "Real numbers"; thinking on, all items
for the 1.7B; thinking off, 20 items for the 8B): the 1.7B scores IFEval 68%,
GSM8K 88%, BFCL 95%; the 8B scored GSM8K 90% and BFCL 100% in the 20-item
no-think run (the owner's brief quotes 94% and 95%; those two figures are NOT
in runtime.md, so this note does not rely on them). With 20 items the 1.7B vs
8B differences "cannot be told from noise" (runtime.md). So the gain of the
8B is real in direction but not proven in size. The 8B costs more VRAM and is
slower (tokens per second not compared in this note: NOT VERIFIED).

What you gain: short, easy requests go to the small fast model and hard ones
to the large model without you choosing each time. The price is a swap of
about 2.6 s whenever the other model is needed (`perf-baseline.md`, first
call after a swap 2.633 s median, second call 0.178 s). So a router only
pays off when it does not flip between the two models often.

## 2. The open questions, one recommendation each

### Q1. Where is the choice made: a Crisol layer or llama-swap?

Options:
- A. Inside llama-swap. GUESS: llama-swap routes by the `model` name only; I
  did not find any content-based routing in this repository, and I did not
  check its docs (NOT VERIFIED). If it has none, this option is closed.
- B. A Crisol proxy server in front of port 8080. It sees every request from
  every editor. But Crisol has no server today; it was deferred (ADR-0022)
  and the backlog marks the endpoint as "Crisol's contract with every
  client" (ADR-0031). A proxy is a new long-running process, a new failure
  point, and streaming has to be passed through.
- C. A pure function inside Crisol that turns a request into a concrete
  model id, used by the Crisol commands that already call the endpoint
  (`crisol chat`, `bench`), plus a model alias `auto`.

Recommendation: C first. It needs no server and no new process. Editors keep
talking straight to llama-swap, so nothing about the endpoint contract
changes. If the owner later wants routing for editors, B can reuse the same
function (see Q6). Reason: smallest thing that is useful and testable, and
it keeps the door to B open.

### Q2. What decides: size, preset, tag or a classifier?

Signals Crisol can see before sending (all from the `ChatRequest`):
total prompt size in characters, whether the last message has a code fence,
an explicit hint from the person, and which model/preset was asked.

Options: (a) request size, (b) the preset name, (c) an explicit tag the
person adds, (d) a small classifier model.

Recommendation: rules over (a) and (c), first match wins, with a fixed
default. No classifier in version 1. Reasons: a classifier is itself a model
call, and with one resident model it can cost a swap (2.6 s) before the real
request starts, which cancels the gain on short requests. Rules are
deterministic, so unit tests can check them without a model (CLAUDE.md:
never assert on model output). The preset (b) is not a good signal: a
preset is a flag set of one base model (the `agent` preset only changes the
context size), not a difficulty class.

### Q3. How does it stay inside the ADR-0031 connector line?

The test of the addendum: "can text the model produces change what runs on
the machine?" The router decides from the request the person sent, before any
model output exists, and its only effect is the `model` string in the same
HTTP call the person already asked for. Model output never feeds the rule.
That is why option (d) is also borderline: a classifier's output would
choose what loads. It is probably still fine (the choice is one of two
fixed ids), but it is the exact thing to avoid in a first version. The
recommendation (rules) passes cleanly. A router also never starts a loop or
runs a command, so it is a connector feature, not an agent. State this in
the ADR (section 3).

### Q4. How is the swap cost handled?

Options: ignore it; or make the router sticky.

Recommendation: sticky by default. The router asks `ModelRuntime.running()`
(an existing port method, see `ports.py`) which model is loaded. If a rule
would pick the other model, it only switches when the rule is a hard one
(for example the prompt is larger than the small model's context, or the
person tagged it). Otherwise it keeps the loaded model. A config value
`stickiness_seconds` is not needed: the idle `ttl` of llama-swap already
decides when a model leaves memory. The reason: one wrong switch costs 2.6 s
and a ping-pong between two models makes every request slower than
always using the 8B. The router must also print which model it chose and
why (one line), so a surprise swap is visible.

### Q5. How do we measure that it picks well?

The eval harness (`crisol bench eval`, suites IFEval, GSM8K, BFCL, with a
paired comparison, runtime.md) scores a fixed model per run. Proposed method:
1. Add `auto` as a "model" the eval runner can resolve per item (the runner
   already resolves ids; the router function is called per prompt).
2. Run the three suites with `auto`, always-1.7B and always-8B, same
   settings, and compare with the existing paired comparison.
3. Accept the router only if `auto` is not worse than always-1.7B on any
   suite, and the share of items sent to the 8B (printed per suite) is
   below an agreed number, so there is a real saving. The thresholds are for
   the owner (section 6).
Caveat: the three suites are short exact-answer tasks. They do not measure
code editing or long chat, which is the real reason to want a router. A
GPU-free part exists: the routing decision itself (which model per item) can
be counted offline, because the rules do not call a model. NOT VERIFIED:
whether the eval runner stores per-item results so quality could be replayed
without the GPU; check before relying on it.

### Q6. Editors (Continue, Copilot): in scope?

`crisol connect` writes a static config where each model has
`editor_roles` (chat, edit, apply, autocomplete; `models.yaml` header). That
is already a fixed routing by job, with no code. Warning, found while
reading: if autocomplete goes to the 1.7B and chat to the 8B, every
alternation between the two jobs swaps the model (2.6 s). Recommendation:
out of scope for version 1; the first version only covers `crisol chat`.
Later option: the proxy (Q1 B), only if the owner wants it, with its own ADR.

## 3. Proposed first version (smallest useful thing)

Behavior: `crisol chat --model auto` (and `model: auto` in the settings as
`default_model`, if the owner wants) picks `qwen3-1.7b-q8_0` or
`qwen3-8b-q4_k_m` for each user turn from fixed rules, prints the choice,
and sends the request to the chosen id. Nothing else changes.

Placement in the layers:
- `domain`: `routing.py`, frozen slotted dataclasses `RouteRule`,
  `RoutePolicy`, `RouteDecision(model, reason)`. Stdlib only.
- `application`: `model_router.py`, a pure function
  `choose_model(policy, messages, loaded) -> RouteDecision`, where `loaded`
  is the id from `ModelRuntime.running()` or `None`. `ChatSession` gets the
  decision before it builds the `ChatRequest`.
- `infrastructure`: a reader of the YAML `routing:` block, next to the
  registry reader (`infrastructure/registry/`). No new adapter for the
  runtime.
- `entrypoints`: `chat` accepts `--model auto`; a new `crisol model route`
  command (see below). Adapters are still created only in `bootstrap`.
- Port: none new. Rule P4 (a port only in the phase that first uses it) is
  met because the router uses the existing `ModelRuntime`.
- ADR: yes, one (proposed number 0038, check the next free one): "The model
  router is a rule function on the client side, not a proxy". It records
  Q1 to Q4 and the ADR-0031 reasoning, because it is a significant decision
  and the backlog says a plan must be agreed first.

Config sketch (a new block in `config/models.yaml`, or a separate
`config/routing.yaml`; the owner chooses, section 6). The aliases must exist
in the registry; an unknown alias is an error at load time.

```yaml
routing:
  default: qwen3-1.7b-q8_0         # used when no rule matches
  sticky: true                     # keep the loaded model unless a rule is hard
  rules:                           # first match wins
    - when: {prompt_chars_over: 6000}
      use: qwen3-8b-q4_k_m
      hard: true                   # allowed to cause a swap even if sticky
    - when: {code_fence: true}
      use: qwen3-8b-q4_k_m
    - when: {prompt_chars_under: 400}
      use: qwen3-1.7b-q8_0
```

The numbers above are placeholders (GUESS), to be set from the eval in
Q5, not from intuition. A tag (Q2c) is the same mechanism: a prefix such as
`/big` in the user text is removed and forces `use`; not in the sketch to keep
the first version small.

Commands that change:
- `crisol chat --model auto`: new accepted value; prints
  `route: qwen3-8b-q4_k_m (rule 2: code fence)` before the reply.
- `crisol model route "<text>"`: dry run, prints the decision without any
  request (no GPU, no server needed, so it is the easy first manual test).
- `crisol bench eval -m auto`: the eval runner resolves `auto` per item.
- `crisol doctor`: one new check that the routing block names registered
  models (not needed for the first commits; optional).
No change to `llama-swap.yaml` generation and none to the endpoint.

## 4. Proposed commit list

Plan-style titles, test first, one behavior each. Numbers are left out on
purpose: take the next free plan numbers when the plan section is added to
`docs/plan.md` (the plan is the source of truth, so a short plan section and
the ADR go in first).

1. `docs: add the model router plan section and ADR-0038`
2. `feat(domain): add routing rule and decision entities`
3. `feat(application): choose a model from size and code-fence rules`
4. `feat(application): keep the loaded model unless a rule is hard`
5. `feat(infrastructure): read the routing block from the models file`
6. `feat(cli): add crisol model route for a dry run`
7. `feat(cli): accept --model auto in chat and print the choice`
8. `feat(evals): resolve auto per item in crisol bench eval`
9. `docs: record the router eval result and tune the rules`
   (GPU window; owner's go-ahead and a time cap needed)

Parallel work (separate files, so separate worktrees):
- 1 can run alone and first (it fixes the names).
- 2 first of the code commits. Then 3 and 5 are independent (different
  packages); 4 follows 3 (same file).
- 6 and 8 touch different CLI/eval files and can run in parallel after 3 and
  5. 7 touches `chat.py` and `ChatSession`, so it runs after 4.
- 9 is last and needs the GPU.
Merge order: 1, 2, (3 then 4) with 5, then 6, 7, 8, then 9.

## 5. Risks and what is NOT verified

- NOT VERIFIED: that llama-swap has no content-based routing of its own
  (Q1 A). Check its documentation before the ADR; if it does, the ADR
  changes.
- NOT VERIFIED: tokens per second of the 8B against the 1.7B on this card,
  and whether the 8B is slower enough to matter for short chat. Take it
  from `crisol bench` (GPU).
- NOT VERIFIED: the swap time when the 8B is the one loading (the 2.6 s
  figure is from the perf baseline; which model pair it used is not checked
  in this note).
- The 20-item evals cannot separate the models (runtime.md). The rules may
  look good or bad by chance. The full-run table for the 8B was not read
  completely in this note (only the 1.7B rows and the 20-item rows).
- Quality risk: sending a hard request to the 1.7B gives a worse answer
  with no warning. Sticky mode makes it more likely, because it prefers
  the loaded model. Mitigation: hard rules (large prompt, tag) override it.
- Size measured in characters is a rough GUESS for difficulty. A short
  question can be hard and a long paste can be easy.
- Eval suites do not cover code or long chat (Q5).
- Scope creep: the backlog asks "choose the right model automatically". The
  proxy (editors) is a different, larger feature; keeping it out of
  version 1 is a deliberate choice.
- Config drift: the routing block names models that `model remove` could
  delete. The load-time check (unknown alias is an error) covers it.

## 6. Decisions the owner must make

1. Agree with option C (client-side rule function, no proxy) for version 1?
2. Rules and an explicit tag, no classifier, in version 1?
3. Sticky mode on by default?
4. Where does the config live: a `routing:` block in `config/models.yaml`
   or a new `config/routing.yaml`?
5. Acceptance rule for the eval: how much worse than always-8B is allowed,
   and what share of items must stay on the 1.7B?
6. Is a GPU window for the final eval commit (9) allowed, with what time cap?
7. Do editors (Continue, Copilot) matter now? If yes, a proxy is a second
   decision and a second ADR; the editor swap ping-pong warning in Q6 is
   worth reading first.
8. Is `auto` also allowed as `default_model`, or only on the command line?
