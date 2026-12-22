# Status: what was checked and what was not

Last reviewed: 2026-12-22.

Checked by hand: Phase 3 on an RTX 4060 (8 GB) with llama-swap v280, Qwen3-1.7B
and Qwen3-8B, and Open WebUI v0.14.0; Phase 4 on a throwaway llama-swap with
Qwen3-0.6B (2026-12-18); Copilot Chat in a real VS Code session (2026-12-19,
Agent mode answers with `Qwen3 1.7B · agent`). Continue was tried on
2026-12-19: the models load and chat works, agent edits failed (see
[editor.md](editor.md)). The cause was found on 2026-12-22: Continue's default
`maxTokens` of 4096 cuts a long answer when the model thinks; at 8192 the same
request finished (backlog, "Found during Phase 15"). Tool-call quality is unverified.

Not verified or not done yet:

- On a real server, not yet run: `model_download: hub`, a gated repo with a
  token, `model pull --force`, larger models and a ttl expiring (see
  `docs/backlog.md`).
- The onboarding has not been timed on a clean machine yet. The goal is the
  setup excluding downloads (under 2 minutes), with downloads reported and
  not capped (ADR-0023); that definition-of-done item stays open, see
  "Quickstart" in [install.md](install.md#quickstart).
- The effect of Open WebUI's background-task switches on the ttl is
  unmeasured (`crisol ui stop` and `start` were checked on 2026-12-22).
- There is no screen recording of Crisol; the README GIFs are illustrations
  (`docs/gif-guidelines.md`).

The live smoke run on the real stack (2026-12-22, RTX 4060): `doctor`, a chat, a quick eval, and the full `tune` design (18 runs) passed; `perf run` timed only the `cli` and `memory` groups, so the `stack` group was not compared with the baseline.
