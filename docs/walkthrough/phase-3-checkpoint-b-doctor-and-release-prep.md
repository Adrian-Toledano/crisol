# Walkthrough: doctor checks for Open WebUI and release prep (Phase 3, checkpoint B)

Plan commits 49 (`85bc261`, `feat(doctor): Open WebUI checks`) and 50
(`9df3179` and `9af1d2b`: README, diagram, warm timings, version 0.3.0,
CHANGELOG; no tag). Five fix and test commits followed review: `ab304b3`,
`2c7a9ed`, `5658722`, `5d89550`, `3cb371e`. After this, `crisol doctor` has two
more checks, "Open WebUI reachable" and "Image pinned", and the docs say
what was and was not verified. Everything below was read from the diff
`85bc261~1...HEAD`.

Unverified against a real server: the doctor checks were tested with a mock
HTTP transport and temp files. The probe was not run against a live Open WebUI
and the `.env` reader was not compared with a real `docker compose`
(it copies compose's rules, see below).

## The big picture

`build_checks` asks `bootstrap` for the probe and the `.env` reader and hands
them to the two checks as plain functions (or None, which skips the check).

```mermaid
flowchart LR
    cli["cli/doctor.py<br/>build_checks"]
    boot["bootstrap.py<br/>build_ui_probe, build_image_tags"]
    reach["ui_checks.py<br/>OpenWebUiReachableCheck"]
    pin["ui_checks.py<br/>ImagePinnedCheck"]
    probes["compose/probes.py<br/>http_status, read_env_file"]
    webui["Open WebUI"]
    env["deploy/runtime/.env"]

    cli --> boot
    boot -->|"plain function or None"| reach
    boot -->|"plain function or None"| pin
    reach -.->|"GET :3001"| probes
    pin -.->|"read"| probes
    probes --> webui
    probes --> env
```

`ui_checks.py` imports no adapter. It declares two function types,
`UrlProbe` and `TagSource`, and `bootstrap` hands in the real functions (or
`None`). No new port: the plan says a port is defined only when needed (P4)
and two one-line functions do not need one.

## Reading order

1. [application/doctor/ui_checks.py](../../src/crisol/application/doctor/ui_checks.py):
   the two checks. Start with the constants (`FLOATING_TAGS`,
   `IMAGE_TAG_VARIABLES`, `FAKE_SKIPPED`), then `OpenWebUiReachableCheck.run`,
   then `ImagePinnedCheck.run`.
2. [infrastructure/compose/probes.py](../../src/crisol/infrastructure/compose/probes.py):
   `http_status` and `get_status` (the probe), then `read_env_file` with its
   helpers `strip_export` and `clean_value`.
3. [bootstrap/doctor_sources.py](../../src/crisol/bootstrap/doctor_sources.py) (a package since 0.9.0, ADR-0037): `Container.ui_probe` and
   `image_tags` (default `None`), `build_ui_probe`, `build_image_tags`.
4. [entrypoints/cli/doctor.py](../../src/crisol/entrypoints/cli/doctor.py):
   `build_checks`, two lines added at the end.
5. [infrastructure/fakes/ui.py](../../src/crisol/infrastructure/fakes/ui.py):
   `RecordingProbe` and `fake_pinned_tags`.
6. Docs of commit 50: [README.md](../../README.md) (status, "Quickstart"
   timings, the troubleshooting table, the architecture diagram),
   [CHANGELOG.md](../../CHANGELOG.md) (`[0.3.0]`),
   [docs/backlog.md](../../docs/backlog.md), [docs/runtime.md](../../docs/runtime.md).

Then the tests, in the same order:
[test_ui_checks.py](../../tests/unit/application/doctor/test_ui_checks.py),
[test_probes.py](../../tests/unit/infrastructure/compose/test_probes.py),
[test_bootstrap.py](../../tests/unit/test_bootstrap.py),
[test_doctor.py](../../tests/unit/entrypoints/cli/test_doctor.py).

## Decisions worth understanding

- **Plain functions injected, not a port.** `UrlProbe = Callable[[str], int | None]`
  and `TagSource = Callable[[], Mapping[str, str] | None]`. Same style as
  `UiController` at checkpoint A. The tests pass a `RecordingProbe` or a
  lambda; no mock library.
- **WARN, never FAIL.** Open WebUI is optional (the CLI chat works without
  it), so a missing UI must not make `doctor` exit 1. An unpinned tag is also
  a WARN: it is a risk, not a broken system.
- **Reachable means 2xx.** Redirects are followed (`follow_redirects=True`),
  so 301 to a 200 page passes; a final 404 or 500 is a WARN that names the
  status. No answer at all (refused, timeout 2 s) is `None` and also a WARN.
  The hint says to wait: the first start can take a minute or two.
- **`FLOATING_TAGS` is a deny list.** `""`, `latest`, `main`, `master`,
  `cuda`, `dev`, `nightly`. Anything else counts as pinned, so it is a
  heuristic: `v0.14.0` passes, and so would a mutable tag with an odd name.
  A missing variable is read as `""`, so it is floating, not an error.
- **Why a fake PASS is dangerous.** On the fake runtime nothing is probed or
  read. A first version could answer PASS for something never checked
  (`ab304b3`), which tells a user without a GPU that their UI is healthy.
  Now the checks return `FAKE_SKIPPED`, a WARN "skipped: fake runtime".
- **Two different `None`s.** In the check constructor, `None` means "not
  wired" (fake runtime, skip). What `TagSource` returns, `None`, means "wired
  but the file is unreadable" (WARN with `ENV_HINT`). An empty dict is a
  readable file with no tags, so it is floating, not unreadable
  (`test_empty_env_file_means_floating_not_unreadable`).
- **The unreadable message names the absolute path** (`2c7a9ed`): `ENV_FILE`
  is relative to the working directory, so running `doctor` from another
  folder looks like a missing file. The message prints
  `env_file.absolute()` and the hint says to run from the checkout root.
- **The `.env` reader copies docker compose** (`5d89550`): `export NAME=value`,
  one pair of quotes removed, ` # note` dropped after an unquoted value,
  CRLF tolerated, later `=` kept in the value. Without it, a line like
  `OPEN_WEBUI_TAG=v0.14.0 # pinned` would be read as a different, floating
  tag. Non-UTF-8 or unreadable files return `None`.
- **The probe closes its own client** (`5d89550`): `http_status` builds a
  client in a `with` block when none is given and leaves a passed-in one
  open. It sets `trust_env=False` so proxy variables are ignored for a local
  address.
- **Mutation check drove `5658722`.** The tests were added to kill surviving
  mutants in the probe, the reader and the pin check, for example the
  boundary `200 <= status < 300` and the timeout.
- **Honest docs (commit 50).** The README gives measured warm-cache times
  only. The cold-start run (Docker install, 5 GB model, 7 GB Open WebUI image)
  was not timed, so the 15-minute definition-of-done item stays open (also in
  `docs/backlog.md`). The demo GIF is deferred (a note, not an image). Afterwards the model download was timed at about 40 minutes, so the 15-minute item cannot be met on that connection. The
  CHANGELOG says so too. `ui stop` and the effect of Open WebUI's background
  tasks on the ttl are listed as unverified. v0.3.0 is set in `pyproject.toml`
  and `src/crisol/__init__.py`; no tag is created (tags only on `main` after
  merge).
- **Diagram fix (`3cb371e`).** The README diagram's `compose` and `webui`
  arrows start at the `infrastructure/compose` functions, not at
  `application`, because `application` never imports them.

## Things to find in the code

- Which line makes a missing `LLAMA_SWAP_TAG` count as floating instead of
  crashing with a `KeyError`?
- What would `doctor` print on the fake runtime if `Container.ui_probe`
  defaulted to a probe instead of `None`? Which test in `test_doctor.py`
  or `test_bootstrap.py` would catch it?
- Why does `strip_export` check `len(words) > 1`? What happens to a variable
  that is literally named `export`?
- In `clean_value`, what is returned for `"v1 # x"` (quoted) and for
  `v1 # x` (unquoted)? Which test covers the second?
- Which test proves `http_status` does not close a client it was given?
- Where is the absolute path built, and which test fails if it goes back to
  the relative one?
- Why can `doctor` still exit 0 when Open WebUI is down and the tags are
  `latest`? Where is that decided?
- The CHANGELOG heading `[0.3.0]` is dated 2026-12-14 and no tag exists.
  Where in the repo is the version number set, and what must happen before
  the tag is created?
