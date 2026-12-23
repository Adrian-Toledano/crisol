# Security checks

On every pull request and every push to `main`, the security checks run
first and the CI `check` job starts only when they pass. This saves Actions
minutes and stops a leak before anything else runs.

```
CI workflow:    security (calls security.yml)  ->  check
Audit workflow: audit (pip-audit)              (in parallel, reports apart)
```

- `.github/workflows/ci.yml` has a first job `security` that calls
  `.github/workflows/security.yml` (workflow "Security", a reusable
  workflow). The `check` job has `needs: security`, so a failed scan skips
  `check`. The order is the same on push to `main`.
- `security.yml` has no `pull_request` or `push` trigger, so nothing runs
  twice. It also runs by hand (`workflow_dispatch`) and once a week (Monday,
  05:17 UTC).
- `.github/workflows/audit.yml` (workflow "Audit") runs pip-audit on pull
  requests, on push to `main`, weekly (Monday, 05:43 UTC) and by hand. It is
  apart on purpose: a new advisory must not block the merge of an unrelated
  change. It runs in parallel with the chain and reports separately.

There is no paths filter, so a documentation-only change is scanned like any
other: a secret pasted into a doc must still be caught. The workflows use no
secrets, have read-only permissions and never use `pull_request_target`.
Every action is pinned by commit SHA.

Four independent scanners run as three jobs, two in `security.yml` and one
in `audit.yml`.

| Job | Tool | What it checks |
| --- | --- | --- |
| `secrets` | gitleaks 8.30.1 | The full git history and the working tree, for keys, tokens and private keys. The container image is pinned by digest, runs with no network and a read-only mount, and `--redact` keeps a finding out of the log. |
| `secrets` | detect-secrets 1.5.0 | The tracked files, with a second rule set. It compares against `.secrets.baseline`. |
| `workflows` | zizmor 1.33.1 | `.github/workflows`: unpinned actions, injection through `${{ }}`, excess permissions, credentials left in the checkout. Fails at medium severity or higher. It runs offline, so it needs no token. |
| `audit` (Audit workflow) | pip-audit 2.10.1 | The locked dependencies (`uv.lock`) against the PyPI advisory database. It fails on a known vulnerability and when the database cannot be reached. |

## Audited false positives

The tree has no real secret. detect-secrets reports nine findings, all
recorded in `.secrets.baseline` with `is_secret` false:

- `"unused"` and `apiKey: unused`: the placeholder API key Crisol sends to a
  local llama-swap that checks none (`deploy/runtime/compose.yaml`,
  `continue_editor.py`, the Continue golden file, a research note).
- An sha256 `x-linked-etag` in `docs/research/phase-4-model-management.md`.
- A recorded stream id in `tests/fixtures/llamaswap_stream.sse`.
- Test literals: an image digest prefix, an os-release string and `sk-other`.

The baseline stores the SHA-1 of each finding, which gitleaks reads as a
generic API key. `.gitleaks.toml` therefore allowlists that one path
(`.secrets.baseline`) and nothing else.

A new finding fails the job. If it is real, remove the secret, rotate it and
rewrite history if it was pushed. If it is a false positive, add it with
`uvx --from detect-secrets==1.5.0 detect-secrets scan --baseline
.secrets.baseline` over the tracked files, set `is_secret` to false and say
why in the pull request.

## Run it locally

```
make secrets
```

This runs the same gitleaks image (needs Docker) over the full history and
the working tree, then detect-secrets (needs `uvx`) over the tracked files.
`make secrets-gitleaks` and `make secrets-detect` run one each. The workflow
and the Makefile use the same pins; change both together.

zizmor and pip-audit are not in the Makefile. To run them:

```
uvx zizmor==1.33.1 --offline --min-severity medium .github/workflows
uv export --frozen --all-groups --no-hashes --no-emit-project > /tmp/req.txt
uvx pip-audit==2.10.1 --no-deps --disable-pip -r /tmp/req.txt
```

## Optional pre-push hook

Not installed automatically. To scan before every push, put this in
`.git/hooks/pre-push` and make it executable:

```
#!/bin/sh
exec make secrets
```

## Updating the pins

Bump a version in `security.yml` (or `audit.yml`) and `Makefile` together. For the gitleaks
image, read the digest of the new tag from the registry (`docker buildx
imagetools inspect ghcr.io/gitleaks/gitleaks:<tag>`) and pin that digest.
