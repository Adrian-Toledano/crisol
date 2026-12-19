# ADR-0029: Localhost only, client-server kept open

- Status: Accepted
- Date: 2026-12-18

## Context

Phase 5 connects the local models to other programs, first VS Code through
Continue.dev and the Copilot Chat custom endpoint (plan §4, Phase 5a). Those clients call llama-swap's
OpenAI-compatible API directly (`docs/research/phase-5-editor-integration.md`,
sections A and C).

Today llama-swap listens on `127.0.0.1:8080` (`--listen` in
`deploy/runtime/compose.yaml`), with `network_mode: host` and no API key.
llama-swap is default-allow: with an empty `apiKeys` any caller may load models
and run generations. Open WebUI uses the placeholder key `unused`, and the
Crisol probes send no key.

The user wants the editor on the same machine now. Remote clients (another
computer, a phone, a shared server) may come later. That would be a
client-server setup, which ADR-0022 deferred together with `crisol server`
(the wrapper that would publish `reflect/*` models).

Alternatives considered:

- Bind to the LAN now with `apiKeys`. Rejected: no remote client exists, and
  it adds an attack surface (anyone on the network can load models) and a
  secret to manage, with TLS still open (a key sent over plain HTTP is
  readable on the LAN).
- Hard-code loopback and no key everywhere, and redo it later. Rejected: the
  later change would touch the generator, the probes and the client config.
- Build `crisol server` as the single remote entry point. Rejected: nothing
  needs it yet (ADR-0022).

## Decision

llama-swap stays bound to loopback with no API key. Phase 5 adds no server and
no authentication.

The integration code keeps the door open:

- It does not hard-code `127.0.0.1`. The generated client config and every
  new check read `Settings.base_url`, which already exists.
- It does not assume there is no key. A later `api_key` setting is read as a
  hidden secret, as `HF_TOKEN` is (`SecretStr`, environment only, never
  printed, never written to a generated file). Until then the generated client
  config carries a dummy `apiKey`. The generated llama-swap config may later
  gain `apiKeys` built from `${env.X}` macros.
- The doctor checks send the key when one is set, and a 401 is reported as a
  key problem, not as "server down".

## Consequences

- The default is as safe as today: nothing outside the machine can reach the
  models.
- Turning remote access on later is a separate piece of work. Facts from the
  research note, section C, for a future ADR:
  - llama-swap `--listen` takes a non-loopback address. The image default is
    `0.0.0.0:8080` and logs a warning when the bind is not loopback. With
    `network_mode: host` this flag is the only knob.
  - `apiKeys` (Bearer, `x-api-key` or Basic) must be set from `${env.X}`.
    The compose file mounts the config folder read-only, so the variable has
    to be passed to the container, not written in that folder.
  - TLS is needed or the key travels in clear text; the exact flags are not
    verified.
  - Open WebUI (`OPENAI_API_KEY`) and the Crisol probes must carry the key.
    Which llama-swap routes `apiKeys` covers was not traced.
  - The host firewall decides who reaches the port.
  - llama-server children stay on `--host 127.0.0.1`; only llama-swap's port
    is exposed.
- Phase 8 (remote access, plan §4) is the placeholder for this work. The user deferred
  API keys on 2026-12-18; it has no commits yet.
- The `crisol server` of ADR-0022 stays deferred and is not required for
  remote access: clients can talk to llama-swap directly.
- Reviewers should reject any Phase 5 change that writes `127.0.0.1` outside
  the defaults of `Settings.base_url`, or that treats a missing key as a
  given.
