# Licenses of what Crisol uses

Checked on 2026-12-21 from the sources named below (the license files on GitHub, the model cards on Hugging Face and the Docker documentation). This is a technical check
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
| Qwen3.5-0.8B and Qwen3.5-2B (unsloth `-GGUF` re-quantizations, light models of the CPU backend) | n/a | Apache-2.0 | Per the Hugging Face license tag (checked 2026-12-21). Not shipped in `config/models.yaml`; Crisol does not download them unless the user runs `crisol model add` and `pull`. |

Any model that is not listed above and not in `config/models.yaml` (for
example a model the user registers with `crisol model add`) is the user's own
responsibility: read its licence before you download or use it.
`crisol model pull` helps with this: before the download it prints the licence
tag of the model card and asks to continue (`--yes` skips the question). The
two licences checked here, Apache-2.0 and MIT, are printed alone; any other
licence, or a card with no licence tag or that cannot be reached, is printed
with a warning that the licence is the user's own responsibility. The tag is
what the card claims, not a legal check; if the checked list changes, change
`CHECKED_LICENCES` in `src/crisol/application/model_pull.py` too.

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

## Docker and the GPU toolkit (installed by `install-prereqs.sh`)

The script installs Docker Engine from Docker's apt repository
(`docker-ce`, `docker-ce-cli`, `containerd.io`, the buildx and compose
plugins) and `nvidia-container-toolkit`. It does not install Docker Desktop.

- Docker Engine (moby), Docker Compose and the NVIDIA container toolkit:
  Apache-2.0 (the `LICENSE` files of `moby/moby`, `docker/compose` and
  `NVIDIA/nvidia-container-toolkit`). Docker's documentation states that the
  licensing of the open-source Docker and Moby projects, such as Docker
  Engine, is not changing.
- Docker Desktop (not used by Crisol; it is a Windows and macOS product
  and an option on Linux) is under the Docker Subscription Service Agreement.
  Per the Docker Desktop license page it is free for personal use, education,
  non-commercial open-source projects and small businesses (fewer than 250
  employees and under 10 million dollars of annual revenue); larger
  organizations need a paid subscription. If someone runs Crisol with Docker
  Desktop at work, that rule is theirs to check.
- Crisol does not redistribute Docker or the NVIDIA toolkit: the script adds
  their repositories and the user installs the packages.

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
- When `install-prereqs.sh` changes the packages it installs.
- When a dependency is added to `pyproject.toml`.
