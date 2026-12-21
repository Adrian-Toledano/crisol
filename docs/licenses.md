# Licenses of what Crisol uses

Checked on 2026-12-21 from the sources named below. This is a technical check
by the maintainer, not legal advice. Crisol itself is under the Apache License
2.0 ([LICENSE](../LICENSE)). Material copied into this repository is listed in
[NOTICE](../NOTICE), with the license text next to each data set under
`config/bench/`.

## Not in the repository: run as separate programs

Crisol starts these in containers or talks to them over HTTP. It does not
copy, modify or ship their code.

| Component | Version pinned | License | Notes |
|---|---|---|---|
| llama.cpp (inside the llama-swap image) | build b13119 | MIT, Copyright 2023-2026 The ggml authors | Permissive. |
| llama-swap | v280 | MIT, Copyright 2024 Benson Wong | Permissive. |
| Open WebUI | v0.14.0 | Open WebUI License (BSD-3-Clause style, plus a branding clause) | See below. The image label says `NOASSERTION`, so the `LICENSE` file at the tag is the source. |
| Qwen3-1.7B and Qwen3-8B (and their `-GGUF` repositories) | n/a | Apache-2.0 | Per the Hugging Face model cards (`license: apache-2.0`). |

### Open WebUI: the one condition

The license is BSD-3-Clause with a fourth clause: a licensee may not alter,
remove, obscure or replace the "Open WebUI" name, logo or other branding in a
deployment or distribution, unless (i) the deployment has at most 50 end users
in any rolling 30 days, (ii) the licensee has written permission, or (iii) the
licensee has an enterprise license. Crisol does not change the branding: it
runs the unmodified image from `ghcr.io/open-webui/open-webui`, and no
setting, file or text in this repository renames or re-skins it (searched for
`WEBUI_NAME`, `branding`, `logo`, `favicon`). So the condition does not
affect Crisol as it is. **Rule for the future: never rebrand Open WebUI inside
Crisol, and never bundle its code in this repository, without checking this
clause again.** Contributing to Open WebUI itself needs its contributor
agreement; Crisol does not do that.

## Python dependencies

Read from the installed package metadata of the locked environment. None is
copied into this repository; users install them with `uv`.

- Runtime (`pyproject.toml`): typer MIT, rich MIT, httpx BSD-3-Clause,
  pydantic MIT, pydantic-settings MIT, PyYAML MIT, psutil BSD-3-Clause.
- Optional (`hf` extra): huggingface-hub Apache-2.0.
- Their dependencies and the dev tools (pytest, ruff, mypy, import-linter and
  others) are MIT, BSD, ISC, PSF or Apache-2.0, plus three with the Mozilla
  Public License 2.0 (certifi, tqdm, pathspec). The MPL 2.0 applies to changes
  of those files only; Crisol does not modify or redistribute them, so it
  places no condition on Crisol's license.

## Data and code copied into the repository

Already attributed in [NOTICE](../NOTICE): IFEval (Apache-2.0, a modified
subset and a port of its checks), GSM8K (MIT, 50 problems), BFCL (Apache-2.0,
40 derived items). Each keeps its license text and attribution file under
`config/bench/`.

## What to re-check

- When a pinned image tag changes (`LLAMA_SWAP_TAG`, `OPEN_WEBUI_TAG`): read
  the `LICENSE` file at the new tag. Open WebUI's license has a branding
  clause, so do not assume a newer version keeps the same terms.
- When a model other than Qwen3 becomes a default or is added to the
  examples: read the model card license.
- When a dependency is added to `pyproject.toml`.
