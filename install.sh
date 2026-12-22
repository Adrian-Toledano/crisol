#!/usr/bin/env bash
#
# Install or update Crisol on this machine. Safe to run again: it is the
# update path too. It never uses sudo and never overwrites your files.
#
# Usage:
#   ./install.sh             # update the checkout, sync Python, write settings
#   ./install.sh --dry-run   # print what it would do, change nothing
#
# What it does:
#   1. git pull --ff-only (only in a clean checkout that has a remote).
#   2. uv sync --locked (skipped when the environment is already in sync).
#   3. Creates ~/.config/crisol/config.yaml if missing: the real server when
#      an NVIDIA GPU and Docker with the compose plugin are found, the fake
#      provider otherwise.
#   4. Creates ~/models and deploy/runtime/.env if missing.

set -euo pipefail

DRY_RUN=0
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CONFIG_DIR="${HOME}/.config/crisol"
CONFIG_FILE="${CONFIG_DIR}/config.yaml"
MODELS_DIR="${HOME}/models"
ENV_FILE="${ROOT}/deploy/runtime/.env"
DONE=()
SKIPPED=()

main() {
  parse_args "$@"
  update_checkout
  sync_python
  write_config
  make_models_dir
  write_env
  report
}

parse_args() {
  local arg
  for arg in "$@"; do
    case "${arg}" in
      --dry-run) DRY_RUN=1 ;;
      -h | --help) sed -n '3,17p' "${BASH_SOURCE[0]}"; exit 0 ;;
      *) echo "install.sh: unknown option ${arg}" >&2; exit 2 ;;
    esac
  done
}

run() {
  if [ "${DRY_RUN}" -eq 1 ]; then
    echo "[dry-run] $*"
  else
    "$@"
  fi
}

update_checkout() {
  local reason=""
  if ! git -C "${ROOT}" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    reason="not a git checkout"
  elif [ -n "$(git -C "${ROOT}" status --porcelain)" ]; then
    reason="the working tree has changes"
  elif [ -z "$(git -C "${ROOT}" remote)" ]; then
    reason="no git remote"
  fi
  if [ -n "${reason}" ]; then
    SKIPPED+=("git pull (${reason})")
    return
  fi
  local output
  if output="$(run git -C "${ROOT}" pull --ff-only 2>&1)"; then
    [ -n "${output}" ] && echo "${output}"
    DONE+=("git pull --ff-only")
  else
    echo "install.sh: git pull failed; continuing with this checkout." >&2
    SKIPPED+=("git pull (failed: $(pull_error_line "${output}"))")
  fi
}

pull_error_line() {
  local text="$1" line
  line="$(printf '%s\n' "${text}" | grep -m1 -E '^(fatal|error):' || true)"
  [ -z "${line}" ] && line="$(printf '%s\n' "${text}" | sed -n 1p)"
  echo "${line:-no message}"
}

sync_python() {
  if ! command -v uv >/dev/null 2>&1; then
    echo "install.sh: uv is not installed: https://docs.astral.sh/uv/" >&2
    exit 1
  fi
  if (cd "${ROOT}" && uv sync --locked --check >/dev/null 2>&1); then
    SKIPPED+=("uv sync --locked (already in sync)")
    return
  fi
  (cd "${ROOT}" && run uv sync --locked)
  DONE+=("uv sync --locked")
}

gpu_ready() {
  nvidia-smi >/dev/null 2>&1
}

docker_ready() {
  docker compose version >/dev/null 2>&1
}

write_config() {
  if [ -e "${CONFIG_FILE}" ]; then
    SKIPPED+=("${CONFIG_FILE} (exists, left as it is)")
    return
  fi
  run mkdir -p "${CONFIG_DIR}"
  local tmp="${CONFIG_FILE}.tmp.$$"
  run cp "${ROOT}/config/crisol.example.yaml" "${tmp}"
  if gpu_ready && docker_ready; then
    set_real_server "${tmp}"
    run mv "${tmp}" "${CONFIG_FILE}"
    DONE+=("created ${CONFIG_FILE} for the real server")
  else
    run mv "${tmp}" "${CONFIG_FILE}"
    DONE+=("created ${CONFIG_FILE} with the fake provider")
    SKIPPED+=("real server settings (no NVIDIA GPU or no Docker compose)")
    echo "To get Docker and GPU support, run: make docker-setup ARGS=--yes"
  fi
}

set_real_server() {
  local file="$1" pair
  local pairs=(
    "provider: openai_compat"
    "runtime: llamaswap"
    "hardware: nvidia-smi"
    "registry: yaml"
  )
  for pair in "${pairs[@]}"; do
    run sed -i "s/^${pair%%:*}:.*/${pair}/" "${file}"
  done
}

make_models_dir() {
  if [ -d "${MODELS_DIR}" ]; then
    SKIPPED+=("${MODELS_DIR} (exists)")
    return
  fi
  run mkdir -p "${MODELS_DIR}"
  DONE+=("created ${MODELS_DIR}")
}

write_env() {
  if [ -e "${ENV_FILE}" ]; then
    SKIPPED+=("${ENV_FILE} (exists, left as it is)")
    return
  fi
  if [ "${DRY_RUN}" -eq 1 ]; then
    echo "[dry-run] write ${ENV_FILE} (MODELS_DIR=${MODELS_DIR})"
  else
    write_env_file
  fi
  DONE+=("created ${ENV_FILE} (MODELS_DIR=${MODELS_DIR})")
}

write_env_file() {
  local tmp line
  tmp="$(mktemp "${ENV_FILE}.XXXXXX")"
  while IFS= read -r line || [ -n "${line}" ]; do
    case "${line}" in
      MODELS_DIR=*) printf 'MODELS_DIR=%s\n' "${MODELS_DIR}" ;;
      *) printf '%s\n' "${line}" ;;
    esac
  done < "${ROOT}/deploy/runtime/.env.example" > "${tmp}"
  mv "${tmp}" "${ENV_FILE}"
}

report() {
  local item heading="Done:"
  if [ "${DRY_RUN}" -eq 1 ]; then
    heading="Would do (dry run, nothing was changed):"
  fi
  echo "${heading}"
  for item in "${DONE[@]}"; do echo "  - ${item}"; done
  echo "Skipped:"
  for item in "${SKIPPED[@]+"${SKIPPED[@]}"}"; do echo "  - ${item}"; done
  echo "Next: ./quickstart.sh"
}

main "$@"
