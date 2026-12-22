# ADR-0038: The model router is a rule function on the client

- Status: Accepted
- Date: 2026-12-21

## Context

Today a person (or an editor config) names one model for every request. The
machine has one 8 GB GPU and two registered models, and only one is loaded at
a time (ADR-0005). Short, easy requests could go to the small fast model and
hard ones to the large model without the person choosing each time. A swap
(unloading one model and loading the other) costs about 2.6 s
(`docs/perf-baseline.md`), so a router pays off only if it does not flip
between the models often.

Alternatives considered:

- Inside llama-swap: not verified to have any content-based routing; it
  routes by the model name only as far as this repository shows.
- A Crisol proxy in front of port 8080: it would see every request from every
  editor, but it is a new long-running process and a new failure point, the
  server was deferred (ADR-0022), and the endpoint is Crisol's contract with
  every client (ADR-0031 addendum).
- A classifier model that labels each request: it is a model call that can
  itself cost a swap before the real request starts, and its output would
  choose what loads.
- A pure function inside Crisol used by the commands that already call the
  endpoint, plus a model alias `auto`.

## Decision

The router is a pure function on the client side: `choose_model(policy,
messages, loaded)` returns the model id and a one-line reason. The rules are
simple (request size, code fence), first match wins, with a fixed default; no
classifier. The rules live in a `routing:` block of `config/models.yaml`. It
is sticky by default: it asks `ModelRuntime.running()` which model is loaded
and switches only when the rule is marked hard. `auto` works only when a
person picks it on purpose; it is never a default model, and `default_model:
auto` is an error at load time. Editors are out of scope for the first
version. There is no new port and no change to `llama-swap.yaml` or the
endpoint.

ADR-0031 reasoning: the test of the addendum is whether text the model
produces can change what runs on the machine. The router decides from the
request the person sent, before any model output exists, and its only effect
is the `model` string of the HTTP call the person already asked for. Model
output never feeds a rule. The router starts no loop and runs no command, so
it is a connector feature, not an agent.

## Consequences

- No new process and no new port; the endpoint contract is unchanged, and
  editors keep talking straight to llama-swap.
- The decision is deterministic, so unit tests check it without a model.
- Sticky mode favors the loaded model, so a hard request can reach the small
  model without a warning unless a hard rule catches it; the printed choice
  and reason make a surprise visible.
- Size in characters is a rough signal of difficulty. It is measured over the
  whole request (every message of the history plus the new text), so a long
  conversation counts as large; the code-fence rule checks only the latest
  user message. The thresholds are set
  from the dry run and the eval, not from intuition.
- The routing block names registered models; an unknown alias is an error at
  load time, so `model remove` cannot leave it silently stale.
- Routing for editors would need a proxy; it can reuse the same function and
  would get its own ADR.
