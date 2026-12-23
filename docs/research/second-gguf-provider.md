# A second provider of GGUF files: research and design

Status: research note, no code changed. Written 2026-12-23 for the backlog item
"Another provider of GGUF files" ([backlog](../backlog.md)). Every web fact below
was read on 2026-12-23 from a machine outside China; a "guess" is marked as such.
No model file was downloaded: only metadata calls and one 16-byte ranged read.

## 1. How downloads work today

**The port.** `ModelStore` ([ports.py](../../src/crisol/domain/ports.py#L303)) has
six methods a provider must implement: `files`, `inspect(source)` (size and
sha256 without downloading), `read_head(source, n)` (first bytes, used to read
the GGUF header), `licence(source)`, `download(source)` (resumable, yields
`Progress`) and `remove(name)`. Invariants: a partial file never has its final
name, a finished file has the declared sha256, an unreachable source raises
`SourceUnavailable`, never a raw httpx error. One contract test covers every
implementation ([test_model_store.py](../../tests/contracts/test_model_store.py),
[model_store_harness.py](../../tests/contracts/model_store_harness.py)); the fake
is [fakes/model_store.py](../../src/crisol/infrastructure/fakes/model_store.py).
ADR: [0025](../adr/0025-modelstore-port.md).

**What names a file.** `ModelSource(repo, file, revision="main")`
([model_files.py](../../src/crisol/domain/model_files.py#L17-L55)). `repo` must be
`owner/name`, `revision` is a branch, tag or commit. `RemoteFile` holds
`source`, `size_bytes`, `sha256` ([model_files.py](../../src/crisol/domain/model_files.py#L59-L85)).

**The registry entry.** In `config/models.yaml` a model may have
`source: {repo, file, revision}` ([fields.py](../../src/crisol/infrastructure/registry/fields.py#L31),
[parse_source](../../src/crisol/infrastructure/registry/fields.py#L111-L134));
`crisol model add|set` writes it with `--repo`, `--source-file`, `--revision`
([cli/model.py](../../src/crisol/entrypoints/cli/model.py#L84-L104)). The
format is documented in the header of [config/models.yaml](../../config/models.yaml#L1-L40).
Today `models.yaml` registers two models (Qwen3-1.7B Q8_0 and Qwen3-8B Q4_K_M)
and has **no `source:` for either**; the only source is given when the file
is added with `--repo`.

**Where the provider is chosen.** `Settings.model_download: "http" | "hub" | "fake"`,
default `http` ([settings.py](../../src/crisol/config/settings.py#L110), docs at
[L65](../../src/crisol/config/settings.py#L65)). `build_model_store`
([bootstrap/models.py](../../src/crisol/bootstrap/models.py#L62-L82)) turns it
into `HttpModelStore` or `HubModelStore`; "there is no fallback" (ADR-0026). The
choice is global, not per model.

**The two adapters.**
- `HttpModelStore` ([http_store.py](../../src/crisol/infrastructure/modelstore/http_store.py))
  has `DEFAULT_BASE_URL = "https://huggingface.co"` ([L48](../../src/crisol/infrastructure/modelstore/http_store.py#L48))
  and takes a `base_url` in its constructor ([L80](../../src/crisol/infrastructure/modelstore/http_store.py#L80)),
  but `bootstrap` never passes one, so the URL is not configurable by the user.
  `inspect` sends a HEAD to `{base}/{repo}/resolve/{revision}/{file}` without
  following the redirect and reads `x-linked-size` and `x-linked-etag`
  (that is the sha256 for LFS files) ([L125-L137](../../src/crisol/infrastructure/modelstore/http_store.py#L125-L137),
  [resolve_url L265](../../src/crisol/infrastructure/modelstore/http_store.py#L265)).
  `licence` reads `{base}/api/models/{repo}/revision/{rev}` and the `license:` tag
  ([L159](../../src/crisol/infrastructure/modelstore/http_store.py#L159),
  [model_api_url L277](../../src/crisol/infrastructure/modelstore/http_store.py#L277)).
  `download` writes `.part`, resumes with `Range`, hashes the whole file and only
  then renames ([L179](../../src/crisol/infrastructure/modelstore/http_store.py#L179),
  [verify L488](../../src/crisol/infrastructure/modelstore/http_store.py#L488)).
- `HubModelStore` ([hub_store.py](../../src/crisol/infrastructure/modelstore/hub_store.py))
  uses the optional `huggingface-hub` extra ([pyproject.toml](../../pyproject.toml#L22-L24)),
  the only module allowed to import it (import-linter, [pyproject.toml L153](../../pyproject.toml#L153)).
  ADR [0026](../adr/0026-optional-huggingface-hub.md).

**The pull flow.** `crisol model pull` ([cli/model_pull.py](../../src/crisol/entrypoints/cli/model_pull.py#L166-L170))
checks the fit, prints the licence from `store.licence(source)`
([application/model_pull.py](../../src/crisol/application/model_pull.py#L284-L301)),
asks to continue (or `--yes`), then `store.download(source)`.

**Scripts.** [quickstart.sh](../../quickstart.sh#L28-L29) downloads one fixed file
by `curl` from the Hugging Face URL and checks a sha256 **written in the script**
(`MODEL_SHA256`). `install.sh` does not download models.

### Two findings that change the design

1. **The registry does not pin a sha256.** The expected sha256 comes from the
   server at download time (`x-linked-etag`). So today the trust anchor is
   "Hugging Face says so". If a second provider is used the same way, the
   provider would vouch for its own bytes, and a hostile or broken mirror could
   serve a different file with a matching header. The backlog rule "a mirror
   must never weaken the check" therefore needs a pinned sha256 in the registry
   (or in the file that lists provider sources). Only `quickstart.sh` pins one today.
2. **The licence comes from the provider's card.** A mirror may carry a
   different or missing licence field; that needs care (section 3).

## 2. Candidates

### ModelScope (modelscope.cn): works, recommended

- **Operator and hosting.** ModelScope (魔搭社区), run by Alibaba's ModelScope
  team; the user agreement names "Shanghai ModelScope Technology Co., Ltd." as
  the contracting party, governed by Chinese law (secondary source, I did not
  find the agreement text itself:
  [search result summary](https://www.modelscope.cn/docs/models/download), read
  2026-12-23). The file CDN host is `cdn-lfs-cn-1.modelscope.cn`, so files are
  served from China.
- **Our models exist.** Checked by API:
  - `Qwen/Qwen3-1.7B-GGUF`, file `Qwen3-1.7B-Q8_0.gguf`: present, 1,834,426,016
    bytes, sha256 `061b54da...90cb1a`, **identical to the sha256 pinned in
    `quickstart.sh`** (same bytes as Hugging Face).
  - `Qwen/Qwen3-8B-GGUF`, file `Qwen3-8B-Q4_K_M.gguf`: present, 5,027,783,488
    bytes, sha256 `d98cdcbd...745785`, **identical to the `x-linked-etag` that
    Hugging Face returns** for the same file (compared 2026-12-23).
  - `unsloth/Qwen3.5-0.8B-GGUF` (the light model in `models.yaml`'s comments),
    file `Qwen3.5-0.8B-Q4_K_M.gguf`: present, 532,517,120 bytes, sha256
    `bd258782...dc517`, identical to Hugging Face's `x-linked-etag`.
  - Misses: none found among these three. Not checked: other repos.
- **Plain HTTPS, no account.** All of these worked without a token:
  - File list with sizes and sha256: `GET https://modelscope.cn/api/v1/models/{owner}/{name}/repo/files?Revision=master&Recursive=true`
    returns JSON `Data.Files[]` with `Path`, `Size`, `Sha256`, `IsLFS`, `Revision`
    (the commit of the last change to that file).
  - Model metadata and licence: `GET https://modelscope.cn/api/v1/models/{owner}/{name}`
    returns `Data.License` (for example `apache-2.0`) and `Data.BaseModel`.
  - Branches: `GET .../api/v1/models/{owner}/{name}/revisions` returns branch
    `master` with a commit sha. A commit sha also works as `Revision=`
    (checked on the file list).
  - File: `GET https://modelscope.cn/models/{owner}/{name}/resolve/{revision}/{file}`.
    A HEAD answers 200 with `X-Linked-Etag` = the sha256 but **no size header I
    could see**. A GET (also with `Range`) answers **302** to a signed CDN URL
    (`cdn-lfs-cn-1.modelscope.cn/...?auth_key=...`). Measured later:
    the CDN honours `Range`, answers 206 with a correct `Content-Range`, and a
    part file cut at 200,000,000 bytes resumed to the right sha256.
    A commit sha in place of the branch gave HTTP 200 on a HEAD.
  - Differences from Hugging Face the adapter must handle: default branch is
    `master` (not `main`); the sha256 header is `X-Linked-Etag` without quotes
    (Hugging Face quotes it); no `x-linked-size` on HEAD, so the size comes from
    the file-list API; the HEAD does not redirect, so the current
    "do not follow redirects" code needs a variant. All of this is observed
    behaviour of an undocumented API: it may change (guess: low risk short term).
- **Same bytes as Hugging Face?** Yes for the three files checked, by sha256.
  ModelScope also copies repos; the sha256 on the page is what the pinned value
  would check anyway.
- **Rate limits.** I found no published download quota. The client library has
  retry and minimum-speed settings, which suggests throttling exists
  ([modelscope_hub README](https://github.com/modelscope/modelscope_hub/blob/main/README.md)).
  The documented limits I found are for the inference API, not for files.
- **Terms and licences.** The platform lets publishers set their own licence terms
  that bind downloaders (secondary source, above). The licence shown on the page
  for the three repos is `apache-2.0` for the two I read through the API
  (1.7B and 0.8B). Gated models: guess, ModelScope has an approval mode
  (`ApprovalMode` field in the API), so gated repos exist and need an account;
  not tested. Crisol's models today are not gated.
- **SDK.** `modelscope` 1.40.3 (PyPI; the license field is empty, no licence
  classifier) depends on `modelscope-hub>=0.7.0`, `requests`, `tqdm`, `filelock`,
  `urllib3`, `setuptools`, `packaging` in its base install; `modelscope-hub`
  0.7.3 is Apache-2.0 and depends on `requests`, `tqdm`, `filelock`, `urllib3`,
  `cryptography`. Neither needs torch or transformers in the base install. But
  both bring `requests` and `cryptography`, new dependencies, and Crisol prefers
  stdlib or the existing `httpx`. Plain HTTPS is enough, so the SDK is not needed.
- **From outside China.** It answered from here (first request in seconds).
  Measured, the same file on both hosts (Qwen3.5-0.8B-Q4_K_M.gguf,
  532,517,120 bytes, sha256 bd258782...dc517, equal in both file-list APIs),
  three runs each from one machine, min/median/max: Hugging Face
  19.3/23.3/23.7 MB/s, ModelScope 18.5/19.8/21.4 MB/s. One network and a small
  sample.

### hf-mirror.com: works for the website, but not a separate source of bytes from here

- **Operator.** A volunteer "public-interest" mirror of huggingface.co, run by
  the HF-Mirror project; its page (read 2026-12-23) says it donates-funded and
  advertises a paid GPU platform with a partner. Hosting country: not stated on
  the page (guess: China-reachable, behind a Caddy server).
- **Behaviour seen from here.** Both `/api/models/...` and `/resolve/...`
  answered **HTTP 308 to huggingface.co** for the 1.7B and 8B files. So from my
  location it is a redirect, not a copy. Guess: it redirects clients outside
  China and serves the files itself inside China; I cannot test that from here.
- **Account and gated models.** No login; gated repos need the user's own
  Hugging Face token, passed as usual (per its FAQ).
- **Same bytes.** It states it mirrors huggingface.co, so the HF sha256 headers
  would apply; not verified here because of the redirect.
- **Terms.** The page has a privacy policy link and no terms I could read.
  Redistribution of licences is whatever Hugging Face shows.
- **Fit with Crisol.** It speaks the Hugging Face URL shape, so the existing
  `HttpModelStore(base_url="https://hf-mirror.com")` should work with no new
  code (guess; the code supports `base_url`, only `bootstrap` does not expose it).
  It is the cheapest option, but it is a mirror run by a volunteer project, with
  no stated service terms.
- **SDK.** None needed (`huggingface_hub` honours `HF_ENDPOINT`).

### Others found

- **Gitee `hf-models` organisation** (gitee.com, Chinese code host). Pages for
  `Qwen3-8B-GGUF`, `Qwen3-1.7B-GGUF` and `Qwen3.5-0.8B-GGUF` returned HTTP 200
  (the page exists; I did not read file contents). Described by search results as
  "Mirror of https://huggingface.co/...". It is a git repository mirror, a
  third-party unofficial copy, with no hash API I checked. Not a fit: no stable
  file API and the mirror policy is unknown.
- **WiseModel (wisemodel.cn), OpenI (openi.pcl.ac.cn), Gitee AI (ai.gitee.com).**
  They exist as Chinese model platforms, but I found no source that they host
  these GGUF repos. Not verified, not recommended.

## 3. Design options

All options keep the rule: **pin the sha256 per file in Crisol, verify after any
download, never take the expected hash from the mirror.**

**(A) Generic `http` provider with a URL template and a `provider:` registry
field.** Reuses `HttpModelStore`. Works for hf-mirror (same URL shape) but not for
ModelScope unchanged: different branch name, different hash header, no size
header, different licence endpoint. A template would need so many switches that it
becomes a second adapter in disguise.

**(B) A new `modelscope` `ModelStore` adapter** on plain `httpx`, no SDK. Reads size
and sha256 from the file-list API, licence from the model API, downloads with the
existing part-file, resume and verify helpers (move them to a shared module).
Small and testable with `respx`. Adds a literal `"modelscope"` to
`model_download`.

**(C) A fallback order or a `--provider` flag.** ADR-0026 rejected an automatic
fallback because the user could not tell which path ran. A `--provider` flag on
`crisol model pull` (plus a `provider` setting as default) keeps the choice
explicit, which matches that decision.

### Recommendation: B plus an explicit choice (C without automatic fallback), pinned sha256

Reasons: ModelScope is the only candidate that is verifiably China-hosted, has
the repos Crisol uses, serves the same bytes, needs no account and gives sha256
and licence over plain HTTPS. A (hf-mirror) is cheaper but is a redirect from
here and has no stated terms; it can stay a one-line option because
`base_url` already exists (see question 3).

**Registry format.** Add to `source:` an optional mapping per provider and a
mandatory pin:

```yaml
source:
  repo: Qwen/Qwen3-8B-GGUF
  file: Qwen3-8B-Q4_K_M.gguf
  revision: main
  sha256: d98cdcbd03e17ce47681435b5150e34c1417f50b5c0019dd560e4882c5745785
  mirrors:
    modelscope: {repo: Qwen/Qwen3-8B-GGUF, revision: master}
```

`sha256` is optional at first (absent: today's behaviour, no warning from the
registry; the pull warns for a non-Hugging-Face provider) and
required once a non-default provider is used. This changes the registry format,
so it **needs an ADR** (the backlog already says so) and a small migration: no
existing `source:` has a sha256, so old files keep working; `crisol model add`
gains `--sha256`, and a helper command can fill it from Hugging Face once.

**sha256.** `RemoteFile.sha256` stays what the port returns, but the application
layer compares it with the pinned value before downloading and the store still
hashes the finished file. Mismatch between pinned and server value: stop before
the download. Also: pinned vs the downloaded bytes: `ChecksumMismatch`, as now.

**Revision.** ModelScope's default branch is `master`; a commit sha is the safe
pin. The per-provider `revision` handles it. Commit shas differ between hosts
(ModelScope has its own commits), so a pinned commit is per provider; the sha256
is the cross-provider anchor.

**Licence.** `licence()` of the chosen provider is shown before the download as
today. Because a mirror may differ, show also which provider the card came from.
Guess: show the licence of the original (Hugging Face) card if reachable, else
the mirror's, and say so. Owner decision (question 4).

**Tests.** Contract test: add `ModelScopeModelStore` to the existing
parametrization (needs a recorded-response `respx` harness like
`http_model_store_support.py`). Unit tests for URL building, the API parsing and
the pinned-sha rule; a fake needs no change. No test touches the real network
(`@pytest.mark.slow` for one optional live check).

**Docs and scripts.** Document the provider in `docs/runtime.md` or install docs;
`quickstart.sh` could try the ModelScope URL when Hugging Face fails, because it
already pins its sha256 (a `--mirror` flag; the script check makes it safe).

### Commit plan (test first, small)

1. `docs: ADR-0043 second GGUF provider and pinned sha256 in the registry`
2. `feat(registry): optional sha256 and per-provider mirrors in a model source`
3. `feat(modelstore): refuse a download whose server sha256 differs from the pinned one`
4. `refactor(modelstore): share the part-file, resume and verify helpers`
5. `feat(modelstore): ModelScope store, size, sha256 and licence from its API`
6. `feat(modelstore): ModelScope download over the redirect to its CDN`
7. `feat(bootstrap): model_download modelscope and a --provider flag on model pull`
8. `test(contracts): run the model store contract against ModelScope`
9. `feat(cli): crisol model add --sha256 and a pin helper`
10. `docs: provider choice in the install guide; quickstart --mirror`

## 4. Risks

- **A mirror serves other bytes** (hostile or broken): caught only if the sha256
  is pinned in the registry; today it is not (finding 1). Mitigation: commits 2-3.
- **Undocumented API changes** at ModelScope (the endpoints above are what the
  website itself uses, not a documented contract): the adapter fails with
  `SourceUnavailable`, no silent wrong file.
- **Terms of service and law.** ModelScope's agreement is under Chinese law; I did
  not read the agreement text itself, only a summary. Downloading public Apache-2.0
  models is allowed per the page licence; gated or custom-licence models need the
  owner's check. hf-mirror states no terms.
- **Licence drift:** the mirror's card may say something else than the original.
- **Rate limiting or throttling** on ModelScope: unpublished, unmeasured.
- **Signed CDN URLs** expire (an `auth_key` in the redirect): resume must
  re-resolve the URL, as `HttpModelStore` does by following the redirect each time.
- **Speed:** measured on one network (19.3/23.3/23.7 MB/s Hugging Face,
  18.5/19.8/21.4 MB/s ModelScope, min/median/max of three runs); it may differ
  elsewhere.
- **Supply of SDK dependencies** is avoided by not using the SDK.

## 5. Questions for the owner

1. Is ModelScope the target (my recommendation), with hf-mirror as an optional
   `base_url` only?
2. Is the pinned `sha256` in `models.yaml` acceptable (changes the registry
   format, needs an ADR), and should it become required for every source?
3. Should `crisol model pull --provider` plus a `model_provider` setting be the
   only way to choose, with no automatic fallback (as ADR-0026 decided)?
4. Which licence do you want shown: the mirror's card, the original's, or both?
5. Do you want the quickstart to offer ModelScope when Hugging Face is slow or
   fails?
6. May I run a speed measurement (about 0.5 GB from each host, three runs)? It
   needs a download window from you.
7. Are gated or custom-licence models in scope? (If yes, an account and the
   platform terms must be read first.)

## 6. Decisions (owner, 2026-12-23)

1. Target: ModelScope; hf-mirror only as an optional `base_url`.
2. A pinned `sha256` in `models.yaml`: optional first, required later (the
   coordinator's recommendation, to be confirmed when it becomes required).
3. The provider is chosen only by `model pull --provider` and a
   `model_provider` setting. No automatic fallback.
4. The licence shown is both the mirror's and the original's, with a warning
   if they differ (coordinator's recommendation).
5. The quickstart does not offer ModelScope for now; only the explicit choice,
   except an optional `--mirror` flag, off by default (ADR-0043).
6. The speed measurement may run (about 0.5 GB from each host, three runs);
   network and disk only, no GPU.
7. Gated and custom-licence models are out of scope for now (backlog).

## Sources (read 2026-12-23)

- `https://modelscope.cn/api/v1/models/Qwen/Qwen3-1.7B-GGUF` and `.../Qwen3-8B-GGUF/repo/files?Revision=master&Recursive=true`, `.../unsloth/Qwen3.5-0.8B-GGUF/repo/files`, `.../Qwen3-8B-GGUF/revisions`
- `https://modelscope.cn/models/Qwen/Qwen3-8B-GGUF/resolve/master/Qwen3-8B-Q4_K_M.gguf` (HEAD and a 16-byte ranged GET, redirect only)
- `https://huggingface.co/Qwen/Qwen3-8B-GGUF/resolve/main/Qwen3-8B-Q4_K_M.gguf` (HEAD)
- `https://hf-mirror.com/` and its `/api/models/` and `/resolve/` paths (HEAD)
- `https://pypi.org/pypi/modelscope/json`, `https://pypi.org/pypi/modelscope-hub/json`
- Gitee pages `https://gitee.com/hf-models/Qwen3-8B-GGUF` (status only) and web search results listing the Gitee mirrors
- [ModelScope download docs](https://www.modelscope.cn/docs/models/download), [modelscope_hub README](https://github.com/modelscope/modelscope_hub/blob/main/README.md)
