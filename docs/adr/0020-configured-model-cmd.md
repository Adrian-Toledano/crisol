# ADR-0020: ConfiguredModel carries the expanded launch command

- Status: Accepted
- Date: 2026-12-13

## Context

Plan §3 says each bench row stores a fingerprint of the model's launch
command, so results stay comparable after flags or hardware change. The
only source of that command is the llama-swap file, which `ModelConfigSource`
already reads for the ttl. `ConfiguredModel` had no field for it.

Alternatives considered:

- A second port that only returns the command. It adds a port for one string
  that the same file already gives (plan §0, P4: no port before it is needed).
- Fingerprinting the raw `cmd` text. A change in a shared macro such as
  `base` (for example `--threads`) would not change the fingerprint,
  although it changes how every model runs.

## Decision

`ConfiguredModel` gets `cmd: str | None = None`, the launch command with the
file's `macros` already expanded. `LlamaSwapConfigReader` fills it, expanding
`${name}` in file order (a macro may use an earlier one) and stripping the
result. A `${name}` that is not a macro is left as written, because
llama-swap reserves names such as `${PORT}`; this is not an error. A `cmd`
that is not text, or is blank, raises `ModelConfigError`. `FakeModelConfigSource`
needs no change: it returns the models it was given.

## Consequences

- A change in a macro flag changes the cmd, so the bench fingerprint changes.
- The default of None keeps every existing caller working.
- The reader does not interpret flags. It only substitutes text; whether the
  command is valid is llama-swap's concern.
- Newlines inside a `|` block stay in the cmd. Anything that compares
  commands for meaning (the bench fingerprint) normalizes whitespace itself.
