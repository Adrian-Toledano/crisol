# ADR-0025: A `ModelStore` port, separate from `ModelRuntime`

- Status: Accepted
- Date: 2026-12-17

## Context

Plan section 3 left a comment in `ModelRuntime`: "Phase 4: download(source) ->
Iterator[Progress], remove(id)". Phase 4 is the phase that first uses that
code (plan P4), so the port is defined now.

`ModelRuntime` is the one engine-specific port: it talks to llama-swap about
which models are available and running. Downloading and deleting GGUF files
has nothing to do with the engine. It works on files and on remote sources
(Hugging Face today), and a second runtime would reuse it unchanged.
`remove` also has a rule that spans both: a model must not be removed while
it is loaded, which needs `ModelRuntime.running()`.

Alternatives considered:

- Put `download` and `remove` in `ModelRuntime`, as the plan comment says.
  Rejected: it mixes engine and file concerns, and a runtime adapter would
  need an HTTP downloader.
- Let the CLI call an HTTP client directly. Rejected: not testable without
  the network, and it breaks the layers rule that only adapters do I/O.

## Decision

Add `ModelStore` to the domain (plan section 3): `files()`, `inspect(source)`
(remote size and SHA-256 without downloading), `download(source)` yielding
`Progress`, and `remove(name)`. `remove` of a name that is not present raises
a domain error, consistent with ADR-0019: failures must not be silent. It is a plan deviation, since section 3 has no
such port. Every implementation passes one contract test in
`tests/contracts/`. The fake lives in
`src/crisol/infrastructure/fakes/`. The rule "refuse to remove a loaded
model" lives in the application layer, which uses both ports.

## Consequences

- Downloads and removal are testable offline with the fake.
- Two adapters can implement the port (plain HTTP, ADR-0026) and share one
  contract.
- `ModelRuntime` stays as shipped in v0.2.0, with no new methods. The plan
  comment is updated to point here.
- One more port to maintain; the plan allows it because Phase 4 is its first
  user.

## Amendment (commit 66, `model pull`)

`read_head(source, length) -> bytes` was added to the port. The fit check of
`model pull` needs the GGUF header, and the header is inside the file, so
the plan's "check before downloading" needs a way to read only the start of
a file. `read_head` returns the first `min(length, size)` bytes and never
downloads or lists anything. `HttpModelStore` sends a ranged GET;
`HubModelStore` gets the file URL from `huggingface_hub.hf_hub_url` and
sends the ranged GET with httpx, since the library has no ranged read; the
fake slices its seeded bytes. The contract tests cover all three. The
caller asks for 4 MiB and doubles up to 64 MiB until the metadata is
complete (`TruncatedGguf`), then fails with a message that suggests
`--force`. It is a small addition, not a new port.

Traffic note: each retry re-fetches the prefix, so the ranged requests total
about 124 MiB in the worst case (4 + 8 + 16 + 32 + 64 MiB).
