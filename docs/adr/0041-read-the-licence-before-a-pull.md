# ADR-0041: Read the licence before a pull

- Status: Accepted (2026-12-22)
- Date: 2026-12-22

## Context

`crisol model pull` downloads a file that may be under a licence the user has not read. The
owner asked (backlog, 2026-12-22) for the licence of the model to be shown before the
download, with a question to continue, and for a plain warning when the model is not one of
the licences already checked (`docs/licenses.md`: Apache-2.0 and MIT). The licence is in the
tags of the repository card on the hub (`license:apache-2.0`). No existing `ModelStore`
method reads it: `inspect` reads the file, `read_head` the bytes.

Alternatives considered: a new port for model cards (one method, one use: too much);
reading the card inside the CLI with httpx (the CLI must not talk to the network, and
`huggingface_hub` is isolated in the hub adapter by an import contract); reading the
licence from a `licence` field in `config/models.yaml` (it would go stale and would not
cover `crisol model add`).

## Decision

Add one method to the existing `ModelStore` port, `licence(source) -> str | None`. It
returns the lower-case licence tag of the repository card at the source's revision, or
None when the card has no licence tag, and raises `SourceUnavailable` when the card cannot
be reached. Both adapters implement it (the HTTP store from `/api/models/<repo>/revision/<rev>`,
the hub store from `HfApi.model_info`), the fake is seeded with `seed_licence`, and a
contract test runs over all three. The tag parser, `licence_from_tags`, is a pure function
in the domain. No new dependency.

The application decides what to show: a licence of the checked list (`apache-2.0`, `mit`)
is printed alone; any other licence, an unreachable card or a card without a tag is
printed with a warning that the licence is the user's own responsibility. The tag is what
the card claims, not a legal check.

## Consequences

- One more request before a download (the card), and `pull` asks a question, so a script
  must pass `--yes`.
- A third-party `ModelStore` must add `licence`; there is none in the repository.
- The checked list lives in one constant of the application layer and in
  `docs/licenses.md`; a change to one needs the other.
