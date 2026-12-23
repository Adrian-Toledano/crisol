# ADR-0043: A second GGUF provider and a pinned sha256 in the registry

- Status: Accepted (2026-12-23)
- Date: 2026-12-23

## Context

`crisol model pull` downloads from Hugging Face only. From some networks that host is slow
or blocked. The research note `docs/research/second-gguf-provider.md` checked the options
and found two things:

- ModelScope (modelscope.cn) hosts the repos Crisol uses, with the same bytes (same
  sha256), and answers plain HTTPS with no account: a file list with size and sha256, a
  model record with the licence, and a `resolve` URL that redirects to a signed CDN URL.
- The registry does not pin a sha256. The expected digest comes from the provider that
  serves the bytes, so a hostile or broken mirror could vouch for its own file.

The owner decided (2026-12-23): ModelScope over plain `httpx` (no SDK); the provider is
chosen only by `--provider` and a `model_provider` setting, never by an automatic fallback
(ADR-0026); the registry may pin a `sha256`; both licences are shown, with a warning when
they differ; the quickstart changes only by an optional `--mirror` flag; gated and
custom-licence models are out of scope; hf-mirror is only an optional `base_url`.

## Decision

- A new adapter, `ModelScopeModelStore`, implements the existing `ModelStore` port. No new
  port and no new dependency. It reads size and sha256 from the file list API, the licence
  from the model record, and downloads from the `resolve` URL, following the redirect to
  the CDN. Resume asks for a `Range`; if the CDN ignores it (status 200) the part file is
  restarted from zero, so a full download still works.
- The shared part-file, resume and verify helpers move out of `http_store.py` to a module
  both HTTP adapters use.
- `source:` in `config/models.yaml` gets an optional `sha256` and an optional `mirrors:`
  mapping (`modelscope: {repo, revision}`). `ModelSource` carries both; they do not take
  part in equality, so a pinned source and a seeded one are the same key.
- When a source has a `sha256`, every store compares it with the value the server declares
  before it downloads. A difference is a `ChecksumMismatch`, the part file is deleted and
  nothing is fetched. The finished file is hashed against that same value.
  Absent pin: today's behaviour. It becomes required for a non-default provider later
  (owner, 2026-12-23: optional first).
- `Settings.model_provider` ("huggingface" default, or "modelscope") and
  `crisol model pull --provider` choose the provider. `Settings.hf_base_url` is an optional
  base URL for the Hugging Face compatible store (for example hf-mirror). There is no
  fallback: an unreachable provider is an error that names it.
- `pull` shows the licence of the provider's card and, when the provider is not Hugging
  Face, the original card's licence read from Hugging Face (best effort), and warns when
  the two differ.

## Consequences

- The ModelScope API is undocumented; if it changes, the adapter raises
  `SourceUnavailable` or `ModelStoreError`, never a wrong file, because of the sha256 check.
- A signed CDN URL expires, so the adapter resolves the redirect on every GET, resume
  included.
- Commit shas differ between hosts: a mirror's `revision` is per provider; the sha256 is
  the cross-provider anchor.
- Existing registries keep working: no `sha256` means the old behaviour.
- Without a pin, integrity rests on what the provider declares in its own file list: the
  sha256 check proves the bytes match that declaration, not that the file is the one the
  model card describes. The pin is what protects against a wrong copy, so a pull from a
  non-default provider with no pin and no `mirrors:` entry prints a warning, and
  `crisol model pin` refuses to replace a different pin without `--force`.
- Transport: redirects of all three stores are followed by hand (v1.1.1) and every hop must
  be https (http only when the first URL was itself loopback), at most 10 of them; `hf_base_url` and the ModelScope base URL must be https (http
  only for loopback) and the Hugging Face token goes only to huggingface.co hosts, also for
  the `hub` downloader, where the endpoint the library actually uses is checked; `quickstart.sh` runs curl with
  `--proto '=https'`. The URL rules live in `crisol.domain.hub_url` so adapters can apply them.
- Measured with the file Qwen3.5-0.8B-Q4_K_M.gguf, 532,517,120 bytes, sha256
  bd258782e35f7f458f8aced1adc053e6e92e89bc735ba3be89d38a06121dc517, equal on both hosts and
  in both file-list APIs. Three runs each from one machine, min/median/max: Hugging Face
  19.3/23.3/23.7 MB/s, ModelScope 18.5/19.8/21.4 MB/s. ModelScope answers 206 with a
  correct `Content-Range`; resuming a part file cut at 200,000,000 bytes finished with the
  right sha256. These speeds are one network and a small sample, not a promise. The
  full-download fallback stays for a CDN that ignores `Range`.
