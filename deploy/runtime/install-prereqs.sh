#!/usr/bin/env bash
#
# Install Docker Engine, the Compose plugin and the NVIDIA container toolkit
# on an Ubuntu-based, apt-based Linux (tested target: Linux Mint 22, which is
# based on Ubuntu 24.04 "noble").
#
# Usage:
#   deploy/runtime/install-prereqs.sh --dry-run   # review what would run
#   deploy/runtime/install-prereqs.sh --yes       # install, no prompts
#   deploy/runtime/install-prereqs.sh --yes --verify
#   deploy/runtime/install-prereqs.sh --upgrade --yes   # update only
#
# Options:
#   --dry-run   Print what would run and change nothing.
#   --yes       Consent to everything without asking, including removing
#               conflicting packages (docker.io, podman-docker, ...).
#   --upgrade   Update the installed Docker and NVIDIA toolkit packages
#               and restart docker if any changed. Does not install,
#               remove or touch the driver; skips the install steps.
#   --verify    At the end, run the GPU check with `sudo docker`.
#   -h, --help  Show this help.
#
# Run it as your normal user, not as root: it calls sudo where needed. It
# does not install the NVIDIA driver. Every step is skipped when already
# satisfied, so running it twice is safe.

set -euo pipefail

DRY_RUN=0
ASSUME_YES=0
VERIFY=0
UPGRADE=0

DOCKER_KEYRING=/etc/apt/keyrings/docker.asc
DOCKER_LIST=/etc/apt/sources.list.d/docker.list
NVIDIA_KEYRING=/usr/share/keyrings/nvidia-container-toolkit-keyring.gpg
NVIDIA_LIST=/etc/apt/sources.list.d/nvidia-container-toolkit.list
NVIDIA_LIST_URL=https://nvidia.github.io/libnvidia-container/stable/deb/nvidia-container-toolkit.list
DOCKER_PACKAGES=(
  docker-ce docker-ce-cli containerd.io
  docker-buildx-plugin docker-compose-plugin
)
NVIDIA_PACKAGE=nvidia-container-toolkit
CONFLICTING_PACKAGES=(
  docker.io docker-doc docker-compose docker-compose-v2
  podman-docker containerd runc
)
OS_RELEASE_FILE="${OS_RELEASE_FILE:-/etc/os-release}"

main() {
  parse_args "$@"
  step "Checking user and operating system"
  check_not_root
  check_apt_system
  if [ "$UPGRADE" -eq 1 ]; then
    upgrade_packages
    finish_upgrade
    return 0
  fi
  UBUNTU_CODENAME_RESOLVED="$(ubuntu_codename)"
  echo "Ubuntu codename for the apt repositories: ${UBUNTU_CODENAME_RESOLVED}"
  step "Checking the NVIDIA driver"
  check_nvidia_driver
  install_docker
  install_nvidia_toolkit
  configure_docker_runtime
  add_user_to_docker_group
  finish
}

usage() {
  sed -n '2,/^set -euo/p' "$0" | sed '$d' | sed 's/^# \{0,1\}//'
}

parse_args() {
  while [ "$#" -gt 0 ]; do
    case "$1" in
      --dry-run) DRY_RUN=1 ;;
      --yes) ASSUME_YES=1 ;;
      --verify) VERIFY=1 ;;
      --upgrade) UPGRADE=1 ;;
      -h | --help) usage; exit 0 ;;
      *) die "unknown option: $1 (try --help)" ;;
    esac
    shift
  done
}

step() {
  echo
  echo "==> $*"
}

die() {
  echo "error: $*" >&2
  exit 1
}

# Run a command, or only print it with --dry-run.
run() {
  if [ "$DRY_RUN" -eq 1 ]; then
    echo "[dry-run] $*"
  else
    echo "+ $*"
    "$@"
  fi
}

# Same as run, for a shell pipeline given as one string.
run_shell() {
  if [ "$DRY_RUN" -eq 1 ]; then
    echo "[dry-run] $1"
  else
    echo "+ $1"
    bash -c "$1"
  fi
}

confirm() {
  if [ "$ASSUME_YES" -eq 1 ] || [ "$DRY_RUN" -eq 1 ]; then
    return 0
  fi
  [ -t 0 ] || die "$1 Re-run with --yes to agree, or from a terminal."
  local answer
  read -r -p "$1 Continue? [y/N] " answer
  [ "$answer" = "y" ] || [ "$answer" = "Y" ] || die "cancelled."
}

check_not_root() {
  if [ "$(id -u)" -eq 0 ]; then
    die "do not run as root; run as your user, the script uses sudo."
  fi
  command -v sudo >/dev/null || die "sudo is required."
}

check_apt_system() {
  command -v apt-get >/dev/null || die "this script needs an apt-based system."
  [ -r "$OS_RELEASE_FILE" ] || die "cannot read ${OS_RELEASE_FILE}."
  local family
  family="$(os_release_value ID) $(os_release_value ID_LIKE)"
  case " ${family} " in
    *" ubuntu "*) ;;
    *) die "needs Ubuntu or an Ubuntu derivative (found: ${family})." ;;
  esac
}

os_release_value() {
  (
    # shellcheck disable=SC1090
    . "$OS_RELEASE_FILE"
    eval "printf '%s' \"\${$1:-}\""
  )
}

# Docker's repo is keyed by the Ubuntu codename, never the derivative's
# (Linux Mint 22 is "wilma"; its Ubuntu base is "noble").
ubuntu_codename() {
  local codename
  codename="$(os_release_value UBUNTU_CODENAME)"
  if [ -z "$codename" ]; then
    codename="$(os_release_value VERSION_CODENAME)"
  fi
  [ -n "$codename" ] || die "no UBUNTU_CODENAME or VERSION_CODENAME found."
  printf '%s' "$codename"
}

check_nvidia_driver() {
  if nvidia-smi >/dev/null 2>&1; then
    echo "nvidia-smi works; driver is installed."
  else
    die "nvidia-smi failed. Install the NVIDIA driver first; this script does not."
  fi
}

is_installed() {
  dpkg-query -W -f='${Status}' "$1" 2>/dev/null | grep -q "install ok installed"
}

# Print the packages of "$@" that are installed.
installed_among() {
  local package
  for package in "$@"; do
    if is_installed "$package"; then
      echo "$package"
    fi
  done
}

upgrade_packages() {
  step "Upgrading the installed Docker and NVIDIA toolkit packages"
  local all=("${DOCKER_PACKAGES[@]}" "$NVIDIA_PACKAGE")
  local package present=()
  for package in "${all[@]}"; do
    if is_installed "$package"; then
      present+=("$package")
    else
      echo "not installed, skipping: ${package}"
    fi
  done
  run sudo apt-get update
  if [ "${#present[@]}" -eq 0 ]; then
    echo "Nothing to upgrade."
    return 0
  fi
  local before
  before="$(package_versions "${present[@]}")"
  run sudo apt-get install -y --only-upgrade "${present[@]}"
  restart_if_upgraded "$before" "${present[@]}"
}

# Print "name version" lines for the given installed packages.
package_versions() {
  dpkg-query -W -f='${Package} ${Version}\n' "$@" 2>/dev/null || true
}

restart_if_upgraded() {
  local before="$1"
  shift
  if [ "$DRY_RUN" -eq 0 ] && [ "$before" = "$(package_versions "$@")" ]; then
    echo "No package was upgraded; docker is not restarted."
    return 0
  fi
  step "Restarting docker to load the upgraded packages"
  run sudo systemctl restart docker
}

finish_upgrade() {
  if [ "$DRY_RUN" -eq 1 ]; then
    echo
    echo "Dry run: nothing was changed."
  fi
}

install_docker() {
  step "Docker Engine and the Compose plugin"
  local missing
  missing="$(missing_packages "${DOCKER_PACKAGES[@]}")"
  if [ -z "$missing" ]; then
    echo "already installed: ${DOCKER_PACKAGES[*]}"
    return 0
  fi
  remove_conflicting_packages
  add_docker_repository
  run sudo apt-get update
  # shellcheck disable=SC2086  # word splitting of the package list is wanted
  run sudo apt-get install -y ${DOCKER_PACKAGES[*]}
}

missing_packages() {
  local package
  for package in "$@"; do
    if ! is_installed "$package"; then
      echo "$package"
    fi
  done
}

remove_conflicting_packages() {
  local found
  found="$(installed_among "${CONFLICTING_PACKAGES[@]}" | tr '\n' ' ')"
  if [ -z "${found// /}" ]; then
    return 0
  fi
  echo "These installed packages conflict with Docker's official packages"
  echo "(the official guide removes them; your images and containers in"
  echo "/var/lib/docker are not deleted):"
  echo "  ${found}"
  confirm "They will be removed with apt-get."
  # shellcheck disable=SC2086
  run sudo apt-get remove -y $found
}

add_docker_repository() {
  local arch line
  arch="$(dpkg --print-architecture)"
  line="deb [arch=${arch} signed-by=${DOCKER_KEYRING}] https://download.docker.com/linux/ubuntu ${UBUNTU_CODENAME_RESOLVED} stable"
  if [ -f "$DOCKER_LIST" ] && [ "$(cat "$DOCKER_LIST")" = "$line" ]; then
    echo "Docker apt repository already configured."
    return 0
  fi
  run sudo install -m 0755 -d /etc/apt/keyrings
  run sudo curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o "$DOCKER_KEYRING"
  run sudo chmod a+r "$DOCKER_KEYRING"
  run_shell "echo '${line}' | sudo tee ${DOCKER_LIST} >/dev/null"
}

install_nvidia_toolkit() {
  step "NVIDIA container toolkit"
  if is_installed nvidia-container-toolkit; then
    echo "already installed: nvidia-container-toolkit"
    return 0
  fi
  add_nvidia_repository
  run sudo apt-get update
  run sudo apt-get install -y nvidia-container-toolkit
}

add_nvidia_repository() {
  if [ -f "$NVIDIA_LIST" ] && [ -f "$NVIDIA_KEYRING" ]; then
    echo "NVIDIA apt repository already configured."
    return 0
  fi
  run_shell "curl -fsSL https://nvidia.github.io/libnvidia-container/gpgkey | sudo gpg --dearmor --yes -o ${NVIDIA_KEYRING}"
  run_shell "curl -fsSL ${NVIDIA_LIST_URL} | sed 's#deb https://#deb [signed-by=${NVIDIA_KEYRING}] https://#g' | sudo tee ${NVIDIA_LIST} >/dev/null"
}

configure_docker_runtime() {
  step "Docker runtime for the NVIDIA GPU"
  if grep -qs '"nvidia"' /etc/docker/daemon.json; then
    echo "/etc/docker/daemon.json already lists the nvidia runtime."
    return 0
  fi
  run sudo nvidia-ctk runtime configure --runtime=docker
  run sudo systemctl restart docker
}

add_user_to_docker_group() {
  step "Docker group membership"
  local user members
  user="${USER:-$(id -un)}"
  members="$(getent group docker | cut -d: -f4 || true)"
  case ",${members}," in
    *",${user},"*)
      echo "${user} is already in the docker group."
      return 0
      ;;
  esac
  run sudo usermod -aG docker "$user"
  echo "Log out and back in (or run 'newgrp docker') so the new group"
  echo "applies to your shell. Until then use 'sudo docker'."
}

finish() {
  step "Verification"
  echo "After logging in again, run:"
  echo "  docker compose version"
  echo "  docker run --rm --gpus all ubuntu nvidia-smi"
  if [ "$VERIFY" -eq 1 ]; then
    run sudo docker compose version
    run sudo docker run --rm --gpus all ubuntu nvidia-smi
  fi
  if [ "$DRY_RUN" -eq 1 ]; then
    echo
    echo "Dry run: nothing was changed."
  fi
}

main "$@"
