# Research: Phase 4 model management

Retrieved: 2026-12-17. Scope: facts to decide the design of Phase 4 (model
management: config generator, profiles, download, fit checks).
Target runtime: image `ghcr.io/mostlygeek/llama-swap:v280-cuda-b13119`
(llama-swap v280, commit acb9e0b, built 2026-12-07; llama.cpp build 13119).

Confidence tags: `[verified-primary]` = read in official docs or source code, or
checked on this machine. `[secondary]` = blog, forum or search summary.
`[unverified]` = could not confirm.

Method notes. I cloned llama-swap at tag v280 into a scratch folder and read the
Go source. I also ran read-only commands inside the running container with
`docker exec` (`-version`, `-validate` on stdin, `--help`). I did not start or
stop containers and did not download any model. HF checks were HEAD requests,
one 1-byte ranged GET (on the redirect only), and JSON API calls.

Source IDs: S1..S29 are listed at the end.

---

## A. llama-swap config reload

### A1. Mechanisms: file watch, SIGHUP, validate. No HTTP reload endpoint.

- Flag `-watch-config` (boolean, default false in the binary). [verified-primary, S1]
- The pinned image's ENTRYPOINT is
  `/app/llama-swap -config /app/config.yaml -watch-config`. I read it with
  `docker inspect` on the running container, and it matches
  `docker/llama-swap.Containerfile` at v280. So watching is ON for us even
  though our compose `command:` does not pass `-watch-config`. Compose `command`
  replaces CMD, not ENTRYPOINT. The container log shows
  "watching configuration for changes (poll-based, 2s interval)". [verified-primary, S1, S2, local]
- Flag added in PR #963 (changelog v245). [verified-primary, S3]
- SIGHUP also reloads (`signal.Notify(... SIGHUP)` then `go reload()`).
  Added in v205 (PR #685), the same release that replaced fsnotify by polling.
  [verified-primary, S1, S4]
  Usable as `docker kill --signal=HUP <container>` (llama-swap is PID 1 via
  ENTRYPOINT). [verified-primary for the signal handler; the docker command is
  standard usage, not run by me]
- No `/api/reload` or similar route exists in the v280 server. The documented
  API list has `/running`, `/api/models/unload[/{id}]`, `/api/models/pause`,
  `/api/models/resume`, `/api/profiles`, `PUT /api/profiles/active`. [verified-primary, S5]
- `-validate` flag (PR #1046, v252): loads the config, prints a result, exits 0
  or 1. No server, no listener. [verified-primary, S1, S6]
  I ran it in the live container: our current file gives
  `config is valid: 3 model(s), 0 peer(s)`. [verified-primary, local]
- Also exists: `-config-dir DIR` (v230, PR #873). It merges every `*.yml`/`*.yaml`
  directly in the directory, in sorted name order, after `-config`. A model id
  defined in two files is a hard error. It has its own poll watcher. [verified-primary, S1, S7, source `internal/config/merge.go`]

### A2. How the watcher detects changes: polling, not inotify

- It is `os.Stat` every 2 seconds on the config path. It fires when mtime OR size
  changes, or when the file reappears after being missing. A present-to-missing
  step is ignored on purpose. [verified-primary, S8: `internal/watcher/watcher.go`]
- The source comment says polling was chosen because it "works correctly inside
  Docker containers where the config file is bind-mounted as an individual
  file". [verified-primary, S8]
- A `:ro` mount does not matter. The watcher only reads.

### A3. The bind-mount trap with rename (important for a generator)

- llama-swap polls the path INSIDE the container. A single-file bind mount is
  bound to the host file's inode when the container is created.
- If the generator replaces the host file by rename (write temp, `os.replace`,
  which is also what `sed -i` and most editors do), the host path points to a new
  inode. The container keeps seeing the old, orphaned inode. mtime and size never
  change there. So the watcher never fires and the reload never happens.
  [secondary, S9, S10; this is Linux/Docker behavior reported by several
  independent sources. I could not test a bind mount here without starting a
  container.]
- Written IN PLACE (open the same file, truncate, write; same inode) the change
  is visible and the poll fires within about 2 s. [secondary, S9, S10]
- `docker restart` does NOT re-resolve the mount. `docker compose up -d
  --force-recreate llama-swap` does. [secondary, S9]
- Current host file inode: 82455327 (`ls -i`). A generator can check this.
- Fixes, from safest: (1) mount the parent directory (for example
  `./runtime-config:/app/cfg:ro`) and pass `--config /app/cfg/llama-swap.yaml`;
  rename-replacement then works, because the name is looked up on each stat.
  (2) Write in place. (3) Use `-config-dir` with a directory mount and let the
  generator own one file in it. Fix 1 needs a compose change and one container
  recreate. Go's `flag` package takes the LAST value of a repeated flag, so
  the compose `--config` after the ENTRYPOINT `-config` overrides it.
  [verified-primary for flag semantics (stdlib behavior), not tested here]

### A4. What happens to running models and requests on reload

Read from `llama-swap.go` `reload()` at v280 [verified-primary, S1]:

1. A reload is triggered. Overlapping reloads are skipped (a mutex flag).
2. `config.LoadConfigSources` parses and validates the new file.
3. It builds a whole new `server.New(newCfg ...)`.
4. It swaps `activeSrv` atomically, so new HTTP requests go to the new server.
5. It calls `old.Shutdown(30s)`.

What that means:

- A RUNNING model is NOT kept. `Server.Shutdown` calls each router's `Shutdown`,
  and `handleShutdown` calls `Stop()` on every process (SIGTERM, then kill after
  the unload timeout; default 10 s). [verified-primary, S1, `internal/router/base.go`]
  The new server starts with nothing loaded. So every reload unloads the model.
  The next request loads it again (a cold start, a few seconds from page cache).
- A reload happens on ANY mtime or size change, even if the content is the same.
  There is no content-hash check. [verified-primary, S8]
- In-flight requests: the reload path does not drain the HTTP requests of the old
  server before stopping its processes. The source comment on `Server.Shutdown`
  says callers must drain in-flight requests first or "inflight requests 502
  when their processes are torn down", and `reload()` does not do that (only
  the SIGTERM path does). So an in-flight chat stream will most likely be cut.
  [verified-primary for the code and the comment; the exact client-side symptom
  is inferred, not observed]
- Paused state survives a reload (issue #1268). `hooks.on_startup` (profile,
  preload) is re-applied on reload. [verified-primary, S1, S11 (example config)]
- Safe pattern for a generator: write only when the content changed; write when
  `GET /running` returns `{"running":[]}` (or after `POST /api/models/unload`);
  tell the user when a reload will drop the loaded model.

### A5. Invalid new config: the old one is kept

- In `reload()`: `config.LoadConfigSources` error -> `proxyLog.Warnf("failed to
  reload config: %v")` and `return`. Same for a failure building the new server.
  The old server stays active. [verified-primary, S1]
- But a WARN in the log is the only signal. There is no API answer.
  So run `llama-swap -config <new> -validate` BEFORE writing (see B4).
- Caveat on -validate: unknown YAML keys are NOT rejected. `bogus: 1` under a
  model passed validation on my test. A typo in a key name (`tll:`) is silently
  ignored. The schema file `docs/config-schema.json` exists (no top-level
  `additionalProperties`) and CI validates the example against it. [verified-primary, local test, S12]

---

## B. Config schema features a generator must keep

All from `docs/config.example.yaml` at v280 [verified-primary, S11] unless noted.

| Feature | Exists in v280 | Used by our current file | Notes |
|---|---|---|---|
| `macros` (global and per model) | yes | yes (`base`) | Names `^[a-zA-Z0-9_-]+$`, under 64 chars. Reserved: PID, PORT, MODEL_ID. A macro may use earlier macros only. `${env.VAR}` pulls env, fails if unset. Values may be numbers or bools. |
| `${PORT}` auto macro, `startPort` | yes | yes (via base) | `proxy` default is `http://localhost:${PORT}`. Using `${PORT}` in `proxy` without it in `cmd` is an error (I got this error). |
| `healthCheckTimeout` | yes | yes (300) | Seconds. |
| `models.*.ttl` | yes | yes (900) | -1 = use `globalTTL`, 0 = never unload. |
| `globalTTL`, `unloadTimeout` (global and per model) | yes | no | Unload grace period, default 10 s. |
| `aliases` | yes | no | Must be unique globally. `includeAliasesInList` controls `/v1/models`. |
| `env` | yes | no | List of `NAME=value` strings. |
| `cmdStop` | yes | no | For docker-style commands. `${PID}` available. Default is SIGTERM. |
| `checkEndpoint` | yes | no | Default `/health`. `none` skips the check. |
| `useModelName` | yes | no | Overrides the model name sent upstream. |
| `concurrencyLimit`, `globalConcurrencyLimit` | yes | no | Over the limit gives HTTP 429, no queue. |
| `filters` (`stripParams`, `setParams`, `setParamsByID`) | yes | no | `setParams` key ending in `?` = set only if the request lacks it. |
| `name`, `description`, `metadata`, `unlisted` | yes | no | `metadata` shows under `meta.llamaswap` in `/v1/models`. |
| `capabilities`, `compat`, `timeouts`, `disableKeepAlives`, `sendLoadingState` | yes | no | Newer per-model fields. |
| `hooks.on_startup` (`profile`, `preload`) | yes | no | Only `on_startup` exists. |
| `profiles` (llama-swap sense) | yes | no | Request ROUTING pins (see C3), not launch flags. |
| `selectors` | yes | no | Virtual model ids (`warm`, `pin`, `spillover`, `fit`). |
| `routing.router.*` (`group`, `matrix`, `capacity`) and legacy top-level `groups` | yes | no | Our file says "do not add groups". Default group router = one model at a time. |
| `apiKeys`, `security`, `peers`, `tailcat`, `upstream`, `performance`, `store`, `ui`, `logLevel`... | yes | no | Preserve unknown top-level keys if the generator merges into an existing file. |

Generator design consequence: the safest design is to emit the file from a full
template and treat anything it does not model as a pass-through block. Our file
uses only `healthCheckTimeout`, `macros`, `models.*.cmd`, `models.*.ttl`.

Comments inside `cmd`: our file's header says "never put a comment inside a cmd
block". In v280 the loader strips lines starting with `#` from `cmd` (and the
example file documents this: "using `|` allows for comments in the command,
these will be parsed out"). [verified-primary, source `internal/config/commands.go`
`StripComments`, `macros.go`] The project rule is stricter than needed, not
wrong. A generated file can also simply emit no comments in `cmd`.

### B2. Model ids with `.`, `:`, `@`, `/`

- The loader has no character check on model ids (I grepped `load.go` and
  `config.go`; the only id-related errors are about TTL, proxy and macros).
  [verified-primary, source]
- Live `-validate` accepted `qwen3-8b-q4_k_m@long`, `a:b/c.d` and `q@long`.
  [verified-primary, local]
- `.` is already in use in our ids (`qwen3-1.7b-q8_0`) and works.
- `:` is used by llama-swap's own docs for variants: `"${MODEL_ID}:high"` in
  `setParamsByID`. [verified-primary, S11]
- `/` is supported: README says log streams work for "IDs with slashes, like
  `author/model`". [verified-primary, S5]
- `@`: accepted by the loader, but I found no documented use and did not test a
  request that routes to it. Routing reads the id from the JSON `model` field, so
  there is no URL-encoding issue for POST. For GET routes with `?model=` or
  `/upstream/<id>` the id must be URL-encoded. [verified-primary for loader;
  `@` end-to-end routing: unverified]
- Macro NAMES are restricted; model ids are not. Do not confuse them.
- Our own registry (`config/models.yaml`) takes `id` as a plain string, so `@`
  there is a Crisol decision, not a llama-swap one.

### B3. Port assignment

`${PORT}` is auto-incremented per model starting at `startPort`. Two entries
that share a GGUF still get two ports. Only one runs at a time under the
default router, so no clash. [verified-primary, S11]

### B4. Validation / dry run

- `llama-swap -config FILE -validate`, exit 0 or 1, human text on stdout.
  [verified-primary, S1, local]
- No need to start a server. A generator can run it in a throwaway container
  (`docker run --rm IMAGE -config /path -validate`) or `docker exec` into the
  running one with the candidate file piped to `-config /dev/stdin` (that is what
  I did; it worked). The `-validate` flag is not mapped by the unified image's
  env vars, but our pinned legacy image passes arguments straight to the
  binary. [verified-primary, S13]
- Error examples I got: `unknown macro '${NOPE}' found in x.cmd`,
  `model x: invalid TTL value -5`, the `${PORT}` error above.
- Validation covers syntax and these semantic checks. It does NOT check that the
  GGUF path exists, that flags are valid for llama-server, or that the model fits
  VRAM.

---

## C. Profiles: two entries, one GGUF

### C1. Plain approach works

Two model entries can point `--model` at the same file with different flags
(ctx, `--n-cpu-moe`, cache type). Nothing in llama-swap forbids it. Each is its
own process and port. [verified-primary, source (no uniqueness check on `--model`)]

### C2. Pitfalls

- Default router = `group` with one group (`swap: true`, `exclusive: true`):
  asking for the second profile STOPS the first and starts the second. A switch
  costs a full unload plus load (weights come back from the OS page cache if RAM
  is free, so it is a few seconds, not a re-read from disk; this is expected
  Linux behavior, not measured here). [verified-primary for router default;
  timing: unverified]
- VRAM: they never run together, so no double counting. If someone adds a `groups`
  block with `swap: false`, two profiles of an 8B model would both try to load and
  fail on 8 GB. Keep the rule "no groups" or generate groups on purpose.
- RAM: weights are mmapped, so the page cache is shared between the two
  entries. [secondary, standard llama.cpp behavior]
- Idle `ttl` applies per entry.
- Open WebUI shows each id as a separate model, so profile ids will be visible
  in its picker unless marked `unlisted: true`. [verified-primary, S11]
- Switching profile via a request: the first request for a different id blocks
  until the old one stops and the new one passes `/health`
  (`healthCheckTimeout` 300 s in our file).
- Changing which profile is the "current" one by editing the config triggers a
  reload (A4) and unloads the model. A profile switch done by requesting a
  different `model` id does NOT touch the config file.

### C3. What already exists (do not reinvent)

1. llama-swap `setParamsByID` + `aliases`: "combine with aliases to create
   variant behaviour without reloading the model". It sets REQUEST parameters
   (temperature, `chat_template_kwargs`, ...) per alias on the same loaded
   process. It cannot change launch flags such as `--ctx-size`. [verified-primary, S11]
   Good fit for sampling or reasoning-effort variants. Not for ctx or offload
   variants.
2. llama-swap `profiles` + `PUT /api/profiles/active` + `hooks.on_startup.profile`:
   "a runtime-selectable set of model ID rewrites" (pins: public id -> target id).
   Selection is not persisted: restarts and reloads return to the configured
   profile. It routes names; it does not hold flags. [verified-primary, S11, S1 `config.go`]
3. llama-swap `selectors` (`warm`, `pin`, `spillover`, `fit`): virtual ids chosen
   per request. `fit` needs `routing.router.use: capacity`. [verified-primary, S11]
4. llama-server router mode (separate from llama-swap): `--models-dir`,
   `--models-preset FILE.ini`, `--models-max` (default 4), `--models-memory-margin`,
   `--models-autoload`. The flags exist in OUR build: I read them in
   `llama-server --help` inside the container (build 13119). [verified-primary, local, S14]
   Preset INI format (from current master README): sections are model names;
   keys are CLI args without dashes (`c = 8192`, `n-gpu-layers = 8`); a `[*]` section
   holds global values; CLI beats the model section beats `[*]`; extra keys
   `load-on-startup`, `stop-timeout`, `dedup-cache-models`. [verified-primary for
   master README (S14); whether the build-13119 README text is identical:
   unverified. Only the flag list is confirmed for 13119.]
   This is an alternative to llama-swap, not an add-on. Using it would replace
   the llama-swap process management that Crisol already depends on
   (`ttl`, `/running`, OpenAI routing by `model`). I would not mix them.
5. llama-server `--fit` is ON by default in build 13119 (help text: "whether to
   adjust unset arguments to fit in device memory, default: on"). It only changes
   arguments you did NOT set. Our cmd sets `--ctx-size` and `--n-gpu-layers`, so
   it should not change them. For a profile that leaves ctx unset, `--fit`
   may pick a ctx at load time, which makes the result machine-dependent.
   [verified-primary, local `--help`; the "should not change set args" reading is
   from the help text, not tested]

### C4. Suggested shape

Keep Crisol profile ids as the llama-swap model ids (`<family>-<size>-<quant>` +
optional `@<profile>`), generate one `models:` entry per (model, profile) from
`config/models.yaml`, share one macro (`base`), and put differing flags
(`--ctx-size`, `--n-cpu-moe`) in the entry. This keeps the rule "model ids are
keys of `models`" from `config/models.yaml`'s header.

---

## D. Hugging Face metadata and plain-HTTP download

All calls below were run on 2026-12-17 against `Qwen/Qwen3-1.7B-GGUF`
(public, not gated). [verified-primary, local]

### D1. Size and SHA-256 without downloading

Option 1, one HEAD on the resolve URL, do NOT follow the redirect:

```
curl -sI https://huggingface.co/Qwen/Qwen3-1.7B-GGUF/resolve/main/Qwen3-1.7B-Q8_0.gguf
HTTP/2 302
x-linked-size: 1834426016
x-linked-etag: "061b54daade076b5d3362dac252678d17da8c68f07560be70818cace6590cb1a"
x-xet-hash: 0765e157...e1a6d          (xet content hash, NOT sha256)
x-repo-commit: 90862c4b9d2787eaed51d12237eafdfe7c5f6077
accept-ranges: bytes
location: https://us.aws.cdn.hf.co/xet-bridge-us/...   (signed, short-lived)
```

`x-linked-etag` is the SHA-256 of the file (quotes included). It matched
`sha256sum` of our local `Qwen3-1.7B-Q8_0.gguf`
(`061b54da...6590cb1a`), and `x-linked-size` matched its byte size. [verified-primary]

Option 2, tree API (JSON), also one request per directory:

```
GET https://huggingface.co/api/models/Qwen/Qwen3-1.7B-GGUF/tree/main
-> {"path":"Qwen3-1.7B-Q8_0.gguf","size":1834426016,
    "lfs":{"oid":"061b54da...","size":1834426016},"xetHash":"0765e157..."}
```

`lfs.oid` is the SHA-256. Non-LFS files (README) have no `lfs` field and `oid`
is a git blob sha1. Option 2b: `POST /api/models/{repo}/paths-info/main` with body
`{"paths":["file"]}` returns the same record for chosen files only (I tried it;
it worked). Option 2c: `GET /api/models/{repo}?blobs=true` gives `siblings[]`
with `size` and `lfs.sha256`. [verified-primary]

Pitfall: after following the redirect, the CDN answer's `ETag` is the XET hash
(`0765e157...`), not the SHA-256. A downloader that reads `ETag` from the final
response will compare against the wrong value. Use the first response's
`x-linked-etag`, or the tree API. [verified-primary]

### D2. Redirects, xet, plain download

- The resolve URL answers 302 to a signed `us.aws.cdn.hf.co/xet-bridge-...` URL.
  The signed URL contains `Expires=` (about 1 hour ahead in my sample) and a
  `Signature`. The final response is a normal HTTP 200 with `content-length` and
  `accept-ranges: bytes`. So a plain HTTP client works even though the storage
  is xet. xet is a server-side storage detail; `hf_xet` is only a faster client.
  [verified-primary, local]
- Resume: a ranged request works. `curl -r 0-0` on the resolve URL returned a
  302, then 206 with `content-range: bytes 0-0/1834426016`. So `Range:
  bytes=N-` resumes. [verified-primary, local]
- Because the signed URL expires, a resume after a long pause must go back to
  the resolve URL and get a new redirect. Do not store the `location`.
- Redirects are cross-host (huggingface.co to hf.co CDN). httpx does not follow
  redirects by default; set `follow_redirects=True`. The `Authorization` header
  is not forwarded to a different host by httpx, which is what you want for the
  CDN. [secondary, standard httpx behavior; I did not test a gated download]
- Always verify the SHA-256 after download. HF documents the ETag of LFS files
  as the sha256. [verified-primary, S15]

### D3. Gated repos and tokens

- Header: `Authorization: Bearer hf_...`. [verified-primary, S15]
- Unauthenticated HEAD on `meta-llama/Llama-3.2-1B` resolve returns `401` with
  `x-error-code: GatedRepo` and a message "Access to model ... is restricted.
  You must have access to it and be authenticated". [verified-primary, local]
  The tree API on the same repo returned 200 (listing is public even when the
  files are gated). So size and sha256 checks still work without a token; the
  download does not.
- Token must not appear in the generated config (llama-swap has a redactor for
  `hf_...` patterns in its logs, `internal/config/redact.go`, but do not rely on it).
  [verified-primary, source]

### D4. Rate limits

- Three buckets, fixed 5-minute windows: API, Resolvers, Pages. Anonymous per IP:
  API 500, Resolvers 3,000, Pages 100. Free account: 1,000 / 5,000 / 200. (Docs
  table dated September 2025; "subject to change".) [verified-primary, S16]
- Live headers confirm it: `ratelimit-policy: "fixed window";"resolvers";q=3000;w=300`
  on a resolve call and `"api";q=500;w=300` on a tree call. 429 is returned when
  exceeded; the `RateLimit` header says `r=` remaining and `t=` seconds to reset. [verified-primary, local, S16]
- A resolve HEAD counts against Resolvers (high limit), the tree API against API
  (500). Prefer resolve HEAD for single-file checks.
- Response also carries `x-hf-warning: unauthenticated ... set a HF_TOKEN`. [verified-primary, local]

---

## E. huggingface_hub

Latest on PyPI today: 2.8.0 (2.0.0 was released 2026-09-24; 1.0.0 on 2025-10-27).
`requires_python >=3.10`. [verified-primary, S17]

### E1. Download one file into a plain folder

```python
hf_hub_download(repo_id=..., filename=..., local_dir="/models", token=...)
```

Signature in 2.8.0: `repo_id, filename, subfolder, repo_type, revision,
library_name, library_version, cache_dir, local_dir, user_agent, force_download,
etag_timeout=10, token, local_files_only, headers, endpoint, tqdm_class,
dry_run`. [verified-primary, S18]

- `local_dir`: the repo file structure is replicated under `local_dir`
  (`local_dir/Qwen3-1.7B-Q8_0.gguf` is a real file, not a symlink). The shared
  cache is not used. A `.cache/huggingface/` folder is created in `local_dir`
  with metadata and `*.incomplete` partial files. [verified-primary, S18, S19]
  So a `/models` dir gets a hidden `.cache/` folder: llama-server ignores it, but
  note it if the directory is scanned.
- `local_dir_use_symlinks` and `resume_download` are NOT parameters any more in
  2.8.0 (they were deprecated in the 0.2x line). Resume is automatic.
  [verified-primary, S18 signature]
- Resume: partial data is kept as `<hash>.<etag>.incomplete` under
  `.cache/huggingface/download/`. The code sends `Range:` from the partial size
  and retries "Trying to resume download..." on a transient error; if the server
  ignores Range and returns 200, it restarts from zero. [verified-primary, source
  `file_download.py` lines ~340-500, `_local_folder.py`]
- `dry_run=True` returns a `DryRunFileInfo` (commit hash, file name, size,
  cached or not, will download) without downloading. Good for a size check
  before download. [verified-primary, S19]
- Progress: there is no callback argument. You pass `tqdm_class=` (a subclass of
  `tqdm.auto.tqdm`) and override `update()`. That is the only hook. For xet
  downloads progress goes through the same bar. [verified-primary, S18]
- Rate-limit retries: since 1.2.0 it reads the `RateLimit` header on 429 and
  waits exactly that long. [verified-primary, S16]
- Integrity: the code has a sha256 comparison helper for local files vs an etag
  (`_local_file_matches_sha256_etag`) used to skip re-downloads. I did not
  confirm that it re-verifies the hash after a fresh download. Verify it
  yourself. [verified-primary for the helper; post-download verification: unverified]

### E2. xet and hf_transfer

- `hf_xet` is installed with huggingface_hub (since 0.32.0, per docs) and is a
  normal dependency in 2.8.0 on x86_64/arm64/aarch64 only
  (`hf-xet<2.0.0,>=1.8.0`; also offered as an `hf-xet` extra). [verified-primary, S17, S19]
- `hf_transfer` is deprecated and unused: "hf_transfer was formerly used with the
  LFS storage backend and is now deprecated; use hf_xet instead". In 2.8.0 the
  env var `HF_HUB_ENABLE_HF_TRANSFER` only prints a deprecation warning;
  `HF_XET_HIGH_PERFORMANCE=1` is the replacement. Disable xet with
  `HF_HUB_DISABLE_XET=1` (falls back to the plain HTTP path). [verified-primary, S19, source `constants.py`]
- `hf_xet` 1.8.2 wheel for x86_64: about 4.4 MB (abi3, Python >=3.8). [verified-primary, S20]

### E3. Dependencies of huggingface-hub 2.8.0 (from PyPI metadata)

Required (no extra), Python 3.12, Linux x86_64:

| Package | Pin | Wheel size | Note |
|---|---|---|---|
| click | >=8.4.2,<9 | 126 KB | CLI (`hf` command); Typer already pulls click |
| filelock | >=3.10 | 250 KB | |
| fsspec | >=2023.5.0 | 222 KB | |
| hf-xet | >=1.8.0,<2 | 4.4 MB | Rust binary wheel |
| httpx2 | >=2.0.0,<3 | 99 KB | New HTTP client; requires Python >=3.11. Depends on anyio>=4.10, httpcore2==2.18.1, idna>=3.18, truststore>=0.10, typing-extensions (<3.13) |
| packaging | >=20.9 | 140 KB | |
| pyyaml | >=5.1 | about 190 KB | already a Crisol dependency |
| tqdm | >=4.42.1 | 80 KB | |
| typing-extensions | >=4.1.0 | 46 KB | |
| tomli | only Python <3.11 | n/a | not needed on 3.12 |

- huggingface-hub itself: wheel 875 KB, source tree about 3.6 MB unpacked. [verified-primary, S17, S21]
- Transitive of httpx2 not measured: anyio, httpcore2, idna, truststore (and
  sniffio/h11 or similar, not checked). Total new install is small (my estimate:
  under 20 MB) but I did not install it. [unverified for total]
- Heavy extras (`torch`, `fastai`, `gradio`, `mcp`, `oauth`) are optional and not
  pulled by default. No torch, transformers or unsloth: fits the CLAUDE.md rule.
  [verified-primary, S17]
- Python 3.12: fine for huggingface-hub (>=3.10). `httpx2` needs >=3.11,
  `filelock` 4.6.2 needs >=3.11; Crisol is 3.12. [verified-primary, S17]
- Optional extra of another package: yes. Example for Crisol's pyproject:
  `[project.optional-dependencies] download = ["huggingface-hub>=2.8,<3"]`. Import
  it lazily inside the adapter. This also fits plan rule "add a port only when
  used" (a `ModelDownloader` port with an infrastructure adapter). Needs the
  user's OK (new dependency, per CLAUDE.md).

### E4. Changes 2025-2026 that matter

- 0.32.0 (mid 2025): hf_xet becomes a default dependency. [verified-primary, S19]
- 1.0.0 (2025-10-27) and 1.x: HTTP client moved from requests to httpx; smart
  429 handling since 1.2.0; `hf_transfer` retired. [secondary for the 1.0 httpx
  switch (my reading of release notes was not fetched); verified for the 1.2.0
  rate-limit text in S16]
- 2.x (from 2026-09-24): HTTP client is now `httpx2` (the docs say `etag_timeout`
  is "passed to `httpx2.request`"). New in 2.8.0: `dry_run`, `ResolvedRevision`,
  `get_cached_repo_tree`, `hf://` URIs. [verified-primary, S18]
  Risk: this is a very new major version. Pin an upper bound `<3` and test the
  adapter in a `slow` test.

### E5. Alternative: no huggingface_hub

Crisol already depends on `httpx`. A small adapter can do: HEAD resolve (no
redirect) to read `x-linked-size` and `x-linked-etag`; free-space check; stream
GET with `Range` into `<name>.part`; resume from the `.part` size; verify
SHA-256; `os.replace`. This is about 80 lines, gives byte-level progress for
free, and adds no dependency. What it gives up: xet multi-connection speed,
automatic 429 waiting (you read `RateLimit: ...;t=` yourself), and HF's
token/endpoint handling. Plain HTTP speed is a single stream from the CDN. [verified-primary
for the HTTP facts (D1, D2); the speed difference is not measured]
Also: our image ships `llama download` (`-hf`, `-mu` URL, `-dr`), and
`llama-server -hf <repo>:<quant>` can download into `LLAMA_CACHE`. Those write
into llama.cpp's own cache layout, not `/models`. [verified-primary, local `--help`]

---

## F. Disk and VRAM fit

### F1. Disk

`shutil.disk_usage(path).free` against `x-linked-size` plus a margin. On this
machine `/home` has 720 GB free. A `.part` file already on disk counts toward
what is still needed. [verified-primary, local df]

### F2. VRAM estimate from the GGUF header (no load)

Needed header keys (read from our `Qwen3-8B-Q4_K_M.gguf` with a 25-line parser;
no model load) [verified-primary, local]:

```
general.architecture      = qwen3
qwen3.block_count         = 36        (n_layer)
qwen3.attention.head_count    = 32
qwen3.attention.head_count_kv = 8     (n_head_kv)
qwen3.attention.key_length    = 128   (K head dim)
qwen3.attention.value_length  = 128
qwen3.embedding_length    = 4096
qwen3.context_length      = 40960
```

Key names are `<arch>.block_count`, `<arch>.attention.head_count_kv`,
`<arch>.attention.key_length`, `<arch>.attention.value_length`. If `key_length`
is absent, head dim = `embedding_length / head_count`. MoE models add
`<arch>.expert_count` and `<arch>.expert_used_count` (name pattern follows the
same `<arch>.` rule; I have not read an MoE header here). [verified-primary for
qwen3 keys; MoE key names: secondary]

KV cache bytes (attention layers, full cache):

```
elements_per_token = n_layer * n_head_kv * (key_length + value_length)
bytes = n_ctx * elements_per_token * bytes_per_element
  f16 = 2.0, q8_0 = 34/32 = 1.0625, q4_0 = 18/32 = 0.5625
```

Check against our own comment in `llama-swap.yaml`: Qwen3-8B at 16384 ctx, q8_0:
36 * 8 * 256 = 73,728 elements/token; times 16384 = 1.208e9 elements; times
1.0625 = 1.28e9 bytes = 1.19 GiB. The file says "q8_0 KV cache ~1.2 GiB".
It matches. [verified-primary, calculation]
Total need = weights (about the file size) + KV + compute buffer (hundreds of MB,
grows with `--ubatch-size`, flash-attn) + driver overhead. Sliding-window or
hybrid architectures use less KV than this formula, so it is an upper bound
for them. [secondary]
With `--n-cpu-moe`, expert tensors move to RAM, so VRAM weights drop by roughly
the expert share. The header alone does not give that share exactly; use tensor
sizes from the header tensor table. [unverified]

### F3. llama.cpp's own tool

- `llama-fit-params` exists in our image as `/app/llama fit-params`. With
  `-fitp/--fit-print` it prints the estimated memory. Its README: it "prints the
  CLI arguments corresponding to these adjustments", using `llama_params_fit`,
  and the log line `projected to use N MiB of device memory vs. M MiB of free
  device memory`. [verified-primary, S22, local `--help`]
- It needs the real GPU and queries FREE device memory at that moment. It loads
  model metadata, not the weights (the README run takes about 1 s). When another
  model is loaded in llama-swap, "free" is lower, so unload first. I did NOT run
  it (would touch the GPU). [verified-primary for README; behavior on our box:
  unverified]
- The router mode memory measurement (`--models-memory-margin`) uses the same
  idea per model. [verified-primary, S14]
- Recommendation for Crisol: header formula for an instant offline estimate
  and a clear "will not fit" warning; `fit-params` as an optional exact check run
  on demand with the model unloaded.

---

## Recommendations for the user

1. Treat every config reload as "unloads the running model". Generate the file only
   when the content changed, and warn or wait when `GET /running` is not empty.
2. Do not rely on rename-style writes with the current single-file bind mount.
   Either mount the parent directory (one-time compose change plus a container
   recreate) or write the file in place. Test it once on the real container.
3. Always run `llama-swap -config <candidate> -validate` before replacing the live
   file. A bad file otherwise only produces a WARN in the log and the old config
   stays. Add your own check for unknown keys: `-validate` ignores them.
4. Keep Crisol profile ids as llama-swap model ids. `@`, `:`, `.` and `/` all load.
   Pick one separator. `@` is not documented by llama-swap; `:` is the one its
   docs use. Test one request to a `@` id before committing to it.
5. Use two model entries for flag-level profiles (ctx, `--n-cpu-moe`). Use
   `setParamsByID` aliases only for request-level variants (sampling, reasoning
   effort). Do not build on llama-swap `profiles` (they are routing pins) or on
   llama-server `--models-preset` (it replaces llama-swap).
6. Keep "no groups" so two profiles of one GGUF never load together on 8 GB.
7. For download, read size and SHA-256 from the first resolve response
   (`x-linked-size`, `x-linked-etag`) and verify after download. Never use the
   CDN `ETag` (it is the xet hash).
8. Decide: `huggingface-hub` as an optional extra (xet speed, auto resume, 429
   waits, 2.x is brand new) or a small httpx adapter (no new dependency,
   simple). Both need the same port. Either way it is a new-dependency/ADR
   decision for you.
9. Use the header formula for the quick fit check; it reproduced the
   1.2 GiB we already documented. Add `llama fit-params` only as an optional
   exact check with the model unloaded.
10. Remember `--fit` is on by default in this llama.cpp build. Keep `--ctx-size`
    explicit in every generated entry so the result does not depend on free VRAM.

## Disagreements between sources

- Docs vs our file about comments in `cmd`: llama-swap's example says `#` lines
  in a `|` block are stripped; our `llama-swap.yaml` header says never write them.
  Source code supports llama-swap (only for lines that START with `#`).
- Our file says "do not add `groups`". In v280 the example moves group config
  under `routing.router.settings.groups` and keeps top-level `groups` as legacy
  (cannot combine with the new form). The advice is still right; the key
  location changed.
- Docs `hf_hub_download` mentions the cache "symlink" layout, but with `local_dir`
  real files are written. These are two modes, not a conflict.
- HF `ETag` doc says "its sha256 if stored in git-lfs", but the live final
  response after the xet redirect returns the xet hash as `ETag`. The sha256 is
  in `x-linked-etag` on the first response. I treat the live behavior as true.
- README of llama.cpp master (router/preset docs) vs our build 13119: only flag
  names confirmed to match. Details of the INI format may differ in 13119.
- The llama-swap README top still lists "profiles" among customization items; in
  v280 these are routing pins (config docs), not launch-flag sets.

## What I could not verify

- Real behavior of the watcher on our bind mount after a rename-style host
  write (needs a container test; I inferred it from Docker/inode behavior).
- What exactly an in-flight request sees during a reload (I read the code and a
  source comment, I did not trigger a reload).
- That `@` in a model id routes end to end through requests, the UI and Open WebUI.
- Whether `hf_hub_download(local_dir=...)` re-checks SHA-256 after a fresh
  download, and its resume behavior on a killed process (read code, did not run).
- Total install size of `huggingface-hub` with all transitive deps (did not
  install). Whether the 1.0 switch to httpx matches release notes (not fetched).
- MoE GGUF header key names and how much VRAM `--n-cpu-moe` frees (no MoE file
  here; `<moe-30b-a3b>` is a placeholder).
- How `llama fit-params` behaves on this GPU (not run, to avoid loading the GPU).
- HF behavior with a valid token on a gated repo (no token used).
- Load/swap time for the same GGUF under two entries (not measured).

## Sources

- S1 llama-swap source at tag v280, `llama-swap.go`: https://github.com/mostlygeek/llama-swap/blob/v280/llama-swap.go (cloned 2026-12-17, commit acb9e0b)
- S2 `docker/llama-swap.Containerfile` v280 (ENTRYPOINT): https://github.com/mostlygeek/llama-swap/blob/v280/docker/llama-swap.Containerfile
- S3 changelog v245 (`-watch-config`): https://github.com/mostlygeek/llama-swap/blob/v280/changelog/v245.md
- S4 changelog v205 (poll watcher, SIGHUP): https://github.com/mostlygeek/llama-swap/blob/v280/changelog/v205.md
- S5 README at v280 (API list, env vars): https://github.com/mostlygeek/llama-swap/blob/v280/README.md
- S6 changelog v252 (`-validate`): https://github.com/mostlygeek/llama-swap/blob/v280/changelog/v252.md
- S7 changelog v230 and `internal/config/merge.go` (`-config-dir`): https://github.com/mostlygeek/llama-swap/blob/v280/internal/config/merge.go
- S8 `internal/watcher/watcher.go`, `dirwatcher.go` v280: https://github.com/mostlygeek/llama-swap/blob/v280/internal/watcher/watcher.go
- S9 Bind-mount inode trap: https://dev.to/anand_rathnas_d5b608cc3de/your-sed-i-edit-isnt-reaching-the-container-the-bind-mount-inode-trap-4ip6
- S10 Docker forum thread on single-file mounts: https://forums.docker.com/t/sharing-a-single-file-via-a-volume-mount-does-not-work-as-expected/57088
- S11 `docs/config.example.yaml` v280: https://github.com/mostlygeek/llama-swap/blob/v280/docs/config.example.yaml
- S12 `docs/config-schema.json` v280: https://github.com/mostlygeek/llama-swap/blob/v280/docs/config-schema.json
- S13 `docker/unified/README.md` and `run.sh` v280 (`-validate` note): https://github.com/mostlygeek/llama-swap/blob/v280/docker/unified/README.md
- S14 llama.cpp `tools/server/README.md` (router, presets, memory margin): https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md
- S15 HF `hf_hub_url` docs (ETag = sha256 for LFS): https://huggingface.co/docs/huggingface_hub/package_reference/file_download
- S16 HF Hub rate limits: https://huggingface.co/docs/hub/rate-limits
- S17 PyPI JSON, huggingface-hub 2.8.0: https://pypi.org/pypi/huggingface-hub/json
- S18 huggingface_hub 2.8.0 file download reference: https://huggingface.co/docs/huggingface_hub/package_reference/file_download
- S19 huggingface_hub download guide: https://huggingface.co/docs/huggingface_hub/guides/download
- S20 PyPI JSON hf-xet, hf-transfer, httpx2, click, fsspec, filelock, tqdm, packaging: https://pypi.org/pypi/hf-xet/json (and the same path for the others)
- S21 huggingface_hub 2.8.0 wheel source (`file_download.py`, `_local_folder.py`, `constants.py`), read from the PyPI wheel
- S22 llama.cpp `tools/fit-params/README.md`: https://github.com/ggml-org/llama.cpp/blob/master/tools/fit-params/README.md
- S23 Live HF calls: `https://huggingface.co/Qwen/Qwen3-1.7B-GGUF/resolve/main/Qwen3-1.7B-Q8_0.gguf` (HEAD, ranged GET), `/api/models/Qwen/Qwen3-1.7B-GGUF/tree/main`, `/paths-info/main`, `?blobs=true`, and `meta-llama/Llama-3.2-1B` resolve (gated), all 2026-12-17
- S24 Live local checks: `docker exec` on `runtime-llama-swap-1` (`llama-swap -version` = v280 acb9e0b, `-validate`, `llama-server --help` build 13119, `llama help all`, `llama fit-params --help`), `docker inspect`, `sha256sum` and GGUF header parse of files in `/home/s0l/models`
- S25 `deploy/runtime/compose.yaml`, `deploy/runtime/llama-swap.yaml`, `config/models.yaml` in this repo
- S26 llama-swap `internal/router/base.go` v280 (Shutdown stops processes): https://github.com/mostlygeek/llama-swap/blob/v280/internal/router/base.go
- S27 llama-swap `internal/server/server.go` v280 (`Shutdown` doc comment on in-flight requests): https://github.com/mostlygeek/llama-swap/blob/v280/internal/server/server.go
- S28 llama-swap `internal/config/commands.go` v280 (`StripComments`): https://github.com/mostlygeek/llama-swap/blob/v280/internal/config/commands.go
- S29 Medium/Polaris/other bind-mount reports found by search: https://github.com/AutumnsGrove/Polaris/issues/193 , https://medium.com/@jonsbun/why-need-to-be-careful-when-mounting-single-files-into-a-docker-container-4f929340834
