# ADR-0026: Plain HTTP download by default, `huggingface_hub` as an optional extra

- Status: Accepted
- Date: 2026-12-17

## Context

`crisol model pull` needs a downloader behind the `ModelStore` port
(ADR-0025). Research (sections D and E) found:

- Plain HTTP is enough. A HEAD on the resolve URL, not following the
  redirect, returns `x-linked-size` and `x-linked-etag`, which is the file's
  SHA-256 (checked against our local file). A ranged GET resumes. The CDN
  `ETag` after the redirect is the xet hash, not the SHA-256, so it must not
  be used. About 80 lines on the existing `httpx`.
- `huggingface_hub` 2.8.0 adds xet multi-connection speed, automatic resume,
  and 429 waiting, but it is a brand new major version (2.0.0 on 2026-09-24)
  and brings `httpx2`, `hf-xet`, `fsspec`, `filelock`, `tqdm` and others. It
  has no progress callback (only a `tqdm_class`). It writes a hidden
  `.cache/` inside the models directory. Whether it re-checks the SHA-256
  after a fresh download is unverified.
- It needs no torch, transformers or unsloth, so it fits the CLAUDE.md rule,
  but it is a new dependency.

Alternatives considered:

- Hub only, as a required dependency. Rejected: heavy and new for a feature
  that plain HTTP covers.
- Plain HTTP only. Rejected as the sole option: the user wants xet speed
  available on a slow connection (the 8B took 40 minutes, ADR-0023).
- `llama download` or `llama-server -hf`. Rejected: they write into
  llama.cpp's own cache layout, not `/models`.
- Plain HTTP with automatic fallback to the hub (or the reverse). Rejected:
  two code paths that differ in speed, hidden state and failure modes; the
  user could not tell which one ran.

## Decision

Two `ModelStore` adapters. `HttpModelStore` is the default and uses the
existing `httpx`: HEAD for `x-linked-size` and `x-linked-etag`, ranged GET
into `<name>.part`, SHA-256 check, then `os.replace`. `HubModelStore` is
optional, installed with `crisol[hf]` (`huggingface-hub>=2.8,<3`), imported
lazily inside the adapter. The setting `model_download: http|hub` selects one,
default `http`. The choice is explicit: there is no automatic fallback. If
`hub` is set and the extra is not installed, Crisol fails with the install
command.

## Consequences

- The default install stays small. Nothing in the domain or application layer
  imports the hub.
- Both adapters must pass the same contract, including the SHA-256 check, so
  the unverified hub behavior does not affect correctness.
- The hub adapter's real download is a `slow` test.
- Open items: handle the `.cache/` folder in the models directory.
  Dependency names VERIFIED (commit 63): `huggingface-hub` 2.8.0 requires
  `httpx2>=2`, `hf-xet`, `click`, `filelock`, `fsspec`, `packaging`,
  `pyyaml`, `tomli<3.11`, `tqdm` and `typing-extensions`; no torch.
- Plain HTTP is a single stream; its speed against xet is not measured.
- The hub store maps every library error to `SourceUnavailable`, and its
  progress reporting depends on the `.incomplete` file layout of the cache.
