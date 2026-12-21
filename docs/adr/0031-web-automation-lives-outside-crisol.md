# ADR-0031: Web automation lives outside Crisol

- Status: Accepted
- Date: 2026-12-19

## Context

Phase 5b was drafted as an MCP tool loop with browser automation (Playwright MCP) whose first
use is web UI testing and QA automation. The draft needed tool-call support in `LLMProvider`,
an `MCPClient` port, approval, audit, Node.js as a prerequisite and test data. Crisol is a
local AI platform (chat, models, editor and Open WebUI integration). A web-UI-testing
pipeline is a different product. Rule P4 says a port is defined in the phase that first uses
it, and nothing else in Crisol would use these ports. The endpoint
`http://127.0.0.1:8080/v1` already supports tool calls (Copilot agent mode showed it), so a
separate project needs nothing more from Crisol.

## Decision

Option A: nothing of 5b is built in Crisol. The rule is not "local AI must not touch the
browser or other programs": interfacing local AI with them is fine, and Crisol can be the
local-AI base for it. The problem was adding the web automation itself directly into the
Crisol project. Commits 91-112 and the draft ADR-0031..0034 are
withdrawn. If the web-testing tool is wanted, it is a separate project that talks to Crisol only
through the OpenAI-compatible endpoint and brings its own tool loop, MCP/browser server
(Node.js and Playwright MCP), approvals, audit and test data. Before starting it, check
whether an existing agent or browser-automation tool already covers it with Crisol as the
model server (UNVERIFIED, not checked). A
tool-selection eval goes to Phase 6 and talks to the endpoint directly.

Alternatives considered:
- A small platform-only 5b (tool-call support in `LLMProvider`, no consumer): rejected for
  now because of P4; it can return when a Crisol feature needs it (backlog).
- A separate package in the same repository: rejected; the products would still share a
  release, CI and a dependency set, which is the mixing the user wants to avoid.
- A generic agent library extracted now: rejected; extract only after two real users.

## Principle: stay lean and on objective

Crisol's objective is a local AI platform: chat, model management, the runtime, and
connecting editors and UIs. We must remain vigilant that the project complies with that
objective and stays lean. Every new feature is checked against the objective before it is
planned, and excessive or unrelated features are not added. When one is proposed, the plan
first asks "does this belong in Crisol?", as happened with Phase 5b. That includes asking
whether an existing tool already does it.

### Use case versus feature

We must not confuse the two.

- A use case is something a person wants to do. Sometimes they do it directly with Crisol
  (write code in an editor, chat); sometimes Crisol is the base for building a pipeline for
  it. For example, the use case is that a team wants to automate web UI testing; Crisol's
  part is the local AI platform and the endpoint with tool calling, and the test pipeline
  itself is a separate project built on top.
- A feature is a capability Crisol itself provides: serve models, connect editors, check
  health.
- A use case does not become a feature because someone wants it.
- Ask first which small platform capability, if any, the use case really needs, and whether an
  existing tool already covers the rest.
- Example, Phase 5b: the use case is automating web UI testing. Crisol's part is the local
  AI platform (the endpoint, with tool calling underneath). The test pipeline itself
  (browser tools, approvals, audit, test data) is a separate project built on top, not part
  of Crisol. In that project, security and human oversight matter: a human approves
  irreversible actions, and personal or test data stays local and out of its repository.

## Consequences

- Every proposed feature passes the "does this belong in Crisol?" check in the plan before it
  gets commits; this ADR is the reference for rejecting unrelated work.
- A request is first split into use case and platform capability; only the capability, if
  any, is considered for Crisol.
- Connecting local AI to the browser or other programs is allowed, with Crisol as the base;
  what stays out of the Crisol project is the web automation itself.
- Crisol stays small: no `MCPClient`, `ApprovalGate`, `AuditLog` or Node prerequisite.
- The boundary is the HTTP endpoint and nothing else; changes to it are Crisol's contract with
  every client.
- The safety-model text in plan §3 and §9 stays as a reference for the separate project.
- The research note `docs/research/phase-5b-tool-loop.md` is kept as a reference.
- Numbers 91 and up are free for plan commits again; ADR numbers continue after 0031.

## Addendum (2026-12-21): where the line is

Decided by the user on 2026-12-21: Phase 5b is dropped from Crisol, not only deferred. The
connectors stay: Open WebUI (`crisol ui`) lets a person talk to the model, and `crisol connect`
(Continue and Copilot in VS Code) lets a person code with it.

The test that separates a connector from an agent: can text the model produces change what
runs on the machine?

- A connector is plumbing. The person triggers it with a command, its action is fixed and
  written by us (write a config file, start a container), and the model's output never decides
  anything Crisol executes.
- An agent gives the model hands. The model's output chooses the action (open a page, run a
  command, drive a program), so it needs a loop, a sandbox, approvals, an allowlist and an
  audit log.

Programs that run their own loop (Copilot agent mode, Open WebUI tools) do so inside their own
process; Crisol only serves them the model. The connectors stay in Crisol because they are small
(about 2,300 of 41,000 source lines), built on the model registry, presets and `base_url`, and
have one consumer. An agent project, if it is ever built, consumes the same endpoint as any other
client and the connectors do not change. The reference note stays in
`docs/research/phase-5b-tool-loop.md`.
