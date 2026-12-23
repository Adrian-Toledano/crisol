#!/usr/bin/env bash
#
# First chat with Crisol. Run ./install.sh first. It never uses sudo.
#
# Usage:
#   ./quickstart.sh             # asks once: model download, image pulls
#   ./quickstart.sh --yes       # model download and image pulls, no question
#   ./quickstart.sh --dry-run   # print the commands, run nothing
#   ./quickstart.sh --mirror    # download the model from ModelScope
#                               # (modelscope.cn) instead of Hugging Face
#                               # (off by default; same pinned sha256)
#
# With no NVIDIA GPU, no Docker compose or no real-server settings it says
# so and chats with the fake provider (canned text, no model).
#
# After docker compose up -d it waits for Open WebUI, each poll limited to
# 2 s, up to CRISOL_WAIT_SECONDS (default 60) in total.

set -euo pipefail

DRY_RUN=0
ASSUME_YES=0
IMAGES_CONFIRMED=0
COMPOSE_FILE="deploy/runtime/compose.yaml"
UI_URL="http://127.0.0.1:3001"
WAIT_SECONDS="${CRISOL_WAIT_SECONDS:-60}"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CONFIG_FILE="${HOME}/.config/crisol/config.yaml"
ENV_FILE="${ROOT}/deploy/runtime/.env"
MODEL_FILE="Qwen3-1.7B-Q8_0.gguf"
MODEL_URL="https://huggingface.co/Qwen/Qwen3-1.7B-GGUF/resolve/main/${MODEL_FILE}"
MIRROR_URL="https://modelscope.cn/models/Qwen/Qwen3-1.7B-GGUF/resolve/master/${MODEL_FILE}"
MODEL_SHA256="${CRISOL_MODEL_SHA256:-061b54daade076b5d3362dac252678d17da8c68f07560be70818cace6590cb1a}"

main() {
  parse_args "$@"
  require_uv
  cd "${ROOT}"
  if ! real_server_ready; then
    run uv run crisol chat "hello" --provider fake
    return
  fi
  ensure_model
  ensure_images
  run docker compose -f deploy/runtime/compose.yaml up -d
  wait_for_ui
  run uv run crisol doctor
  run uv run crisol chat "hello" --no-think
}

wait_for_ui() {
  local waited=0
  if [ "${DRY_RUN}" -eq 1 ]; then
    echo "[dry-run] wait for ${UI_URL} (up to ${WAIT_SECONDS} s)"
    return
  fi
  until curl -fs -m 2 "${UI_URL}" >/dev/null 2>&1; do
    if [ "${waited}" -ge "${WAIT_SECONDS}" ]; then
      echo "Open WebUI did not answer at ${UI_URL} after ${WAIT_SECONDS} s."
      return
    fi
    sleep 1
    waited=$((waited + 1))
  done
}

parse_args() {
  local arg
  for arg in "$@"; do
    case "${arg}" in
      --dry-run) DRY_RUN=1 ;;
      --yes) ASSUME_YES=1 ;;
      --mirror) MODEL_URL="${MIRROR_URL}" ;;
      -h | --help) sed -n '3,17p' "${BASH_SOURCE[0]}"; exit 0 ;;
      *) echo "quickstart.sh: unknown option ${arg}" >&2; exit 2 ;;
    esac
  done
}

require_uv() {
  if ! command -v uv >/dev/null 2>&1; then
    echo "quickstart.sh: uv is not installed: https://docs.astral.sh/uv/" >&2
    exit 1
  fi
}

run() {
  if [ "${DRY_RUN}" -eq 1 ]; then
    echo "[dry-run] $*"
  else
    "$@"
  fi
}

real_server_ready() {
  local missing=""
  missing="$(missing_for_real_server)"
  if [ -n "${missing}" ]; then
    echo "Real server not available: ${missing}."
    echo "Using the fake provider instead (canned text, not a model)."
    echo "For Docker and GPU support: make docker-setup ARGS=--yes"
    return 1
  fi
}

missing_for_real_server() {
  local fix="run ./install.sh"
  if ! nvidia-smi >/dev/null 2>&1; then
    echo "no working NVIDIA GPU (nvidia-smi)"
  elif ! docker compose version >/dev/null 2>&1; then
    echo "Docker with the compose plugin is not ready"
  elif [ ! -f "${ENV_FILE}" ]; then
    echo "${ENV_FILE} is missing (${fix})"
  elif ! grep -qs '^provider: openai_compat' "${CONFIG_FILE}" \
    || ! grep -qs '^runtime: llamaswap' "${CONFIG_FILE}"; then
    echo "${CONFIG_FILE} does not use the real server (${fix})"
  fi
}

models_dir() {
  local value=""
  if [ -f "${ENV_FILE}" ]; then
    value="$(sed -n 's/^MODELS_DIR=//p' "${ENV_FILE}" | tail -n 1)"
  fi
  value="$(clean_env_value "${value}")"
  case "${value}" in
    "~") value="${HOME}" ;;
    "~/"*) value="${HOME}/${value#"~/"}" ;;
  esac
  echo "${value:-${HOME}/models}"
}

clean_env_value() {
  local value="$1" comment trimmed
  comment='[[:space:]][[:space:]]*#.*$'
  trimmed='^[[:space:]]*\(.*[^[:space:]]\)[[:space:]]*$'
  value="$(printf '%s' "${value}" | sed -e "s/${comment}//" -e "s/${trimmed}/\\1/")"
  case "${value}" in
    \"*\") value="${value#\"}"; value="${value%\"}" ;;
    \'*\') value="${value#\'}"; value="${value%\'}" ;;
  esac
  printf '%s' "${value}"
}

ensure_model() {
  local path
  path="$(models_dir)/${MODEL_FILE}"
  if [ -f "${path}" ]; then
    echo "Model found: ${path}"
    return
  fi
  confirm_download "${path}"
  IMAGES_CONFIRMED=1
  download_model "${path}"
}

download_model() {
  local path="$1" part="$1.part"
  run mkdir -p "$(dirname "${path}")"
  # -C - resumes from the size of the .part file. When the .part file
  # already holds every byte the server answers 416; curl treats that as
  # "already downloaded" and exits 0 (checked with curl 8.5 against a
  # local Range server), so the sha256 check below runs on the full file.
  if ! run curl -fL --proto '=https' --proto-redir '=https' -C - -o "${part}" "${MODEL_URL}"; then
    echo "The download failed; run again to resume: ${part}" >&2
    exit 1
  fi
  verify_model "${part}"
  run mv "${part}" "${path}"
}

confirm_download() {
  local path="$1"
  echo "The model ${MODEL_FILE} is missing: ${path}"
  echo "Download: about 1.8 GB (about 15 min at 2 MB/s) from ${MODEL_URL}"
  echo "Then 'docker compose up -d' may also pull the llama-swap and"
  echo "Open WebUI images (several GB, only the first time)."
  ask "Download the model and pull the images if needed?" "download"
}

ensure_images() {
  if [ "${IMAGES_CONFIRMED}" -eq 1 ] || images_present; then
    return
  fi
  echo "'docker compose up -d' will pull the llama-swap and Open WebUI"
  echo "images (several GB, only the first time)."
  ask "Pull the images?" "pull"
}

images_present() {
  local image found=0
  while read -r image; do
    if ! docker image inspect "${image}" >/dev/null 2>&1; then
      found=1
    fi
  done < <(compose_images)
  return "${found}"
}

compose_images() {
  local swap_tag open_webui_tag
  swap_tag="$(env_value LLAMA_SWAP_TAG)"
  open_webui_tag="$(env_value OPEN_WEBUI_TAG)"
  sed -n 's/^[[:space:]]*image:[[:space:]]*//p' "${COMPOSE_FILE}" \
    | sed -e "s/\${LLAMA_SWAP_TAG}/${swap_tag}/" \
      -e "s/\${OPEN_WEBUI_TAG}/${open_webui_tag}/"
}

env_value() {
  local value
  value="$(sed -n "s/^$1=//p" "${ENV_FILE}" | tail -n 1)"
  clean_env_value "${value}"
}

ask() {
  local question="$1" action="$2" answer=""
  if [ "${ASSUME_YES}" -eq 1 ]; then
    return
  fi
  if [ "${DRY_RUN}" -eq 1 ]; then
    echo "[dry-run] Would ask: ${question}"
    return
  fi
  if [ ! -t 0 ]; then
    echo "Not a terminal, so I cannot ask. Run with --yes to ${action}." >&2
    exit 1
  fi
  read -r -p "${question} [y/N] " answer
  case "${answer}" in
    y | Y | yes) ;;
    *) echo "Cancelled; nothing done."; exit 1 ;;
  esac
}

verify_model() {
  local path="$1"
  if [ "${DRY_RUN}" -eq 1 ]; then
    echo "[dry-run] check sha256 of ${path} is ${MODEL_SHA256}"
    return
  fi
  if ! echo "${MODEL_SHA256}  ${path}" | sha256sum -c --quiet -; then
    rm -f "${path}"
    echo "The download is corrupt (sha256 differs), removed: ${path}" >&2
    exit 1
  fi
}

main "$@"
