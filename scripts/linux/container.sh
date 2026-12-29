#!/usr/bin/env bash
# Runs the research library in a Podman container.
set -euo pipefail

name=research-link-mcp
image=localhost/research-link-mcp
health=http://127.0.0.1:8765/health
self=$(readlink -f "$0")
project=$(dirname "$(dirname "$(dirname "$self")")")

usage() {
  cat <<'TEXT'
Usage: scripts/linux/container.sh <command>

  setup [folder]   build and start the library. Run it again after a change, the library is kept.
                   folder: for PDFs and backups, "~/Research Library" at first, remembered later
  start            start it
  stop             stop it
  restart          stop and start it
  status           show whether it runs, its version and its folder
  logs             show the last messages, -f keeps following them
  backup           save a copy of the database into the backups folder
  update           make a backup, get the newest version with git, and set it up

LOOKUPS=off before setup uses only arXiv, see "What leaves the computer" in the README. It is remembered.
TEXT
}

fail() { echo "$*" >&2; exit 1; }
exists() { podman container exists "$name"; }
running() { exists && [ "$(podman container inspect --format '{{.State.Status}}' "$name")" = running ]; }
folder() { podman container inspect --format '{{range .Mounts}}{{if eq .Destination "/library"}}{{.Source}}{{end}}{{end}}' "$name"; }
answer() { curl -fsS --max-time 3 "$health" 2>/dev/null; }

wait_ready() {
  for _ in $(seq 60); do
    if answer >/dev/null; then echo "The library is running. PDFs go into: $(folder)/inbox"; return; fi
    sleep 0.5
  done
  podman logs --tail 20 "$name" >&2
  fail "The library started but does not answer, see the messages above."
}

setup() {
  local old_folder='' old_lookups='' target lookups label=''
  if exists; then
    old_folder=$(folder)
    old_lookups=$(podman container inspect --format '{{range .Config.Env}}{{println .}}{{end}}' "$name" | sed -n 's/^RESEARCH_LOOKUPS=//p')
  fi
  target=${1:-${old_folder:-$HOME/Research Library}}
  lookups=${LOOKUPS:-${old_lookups:-on}}
  mkdir -p "$target"
  target=$(cd "$target" && pwd)

  podman build -t "$image" "$project"
  if exists; then podman rm -f "$name" >/dev/null; fi
  # SELinux (Fedora and others) needs a label on the folder
  if command -v getenforce >/dev/null && [ "$(getenforce)" = Enforcing ]; then label=:Z; fi
  podman run -d --name "$name" --restart=always --cap-drop=all --security-opt=no-new-privileges --read-only --tmpfs /tmp \
    -e "RESEARCH_LOOKUPS=$lookups" -p 127.0.0.1:8765:8765 -v research-link-data:/data -v "$target:/library$label" "$image" >/dev/null
  wait_ready
}

backup() { running || fail "The library is not running, so it cannot be backed up. Start it first."; podman exec "$name" research-link backup; }

update() {
  echo "Backup: $(backup)"
  git -C "$project" pull --ff-only
  exec "$self" setup  # the new version of this script
}

command -v podman >/dev/null || fail "Podman is not installed. Install it with your package manager."
command=${1:-help}
shift || true
case $command in
  setup) setup "$@" ;;
  help | -h | --help) usage ;;
  start | stop | restart | status | logs | backup | update)
    exists || fail "The library is not set up yet. Run: scripts/linux/container.sh setup"
    case $command in
      start) podman start "$name" >/dev/null; wait_ready ;;
      stop) podman stop "$name" >/dev/null; echo "The library is stopped." ;;
      restart) podman restart "$name" >/dev/null; wait_ready ;;
      status)
        running || fail "The library is stopped. Start it with: scripts/linux/container.sh start"
        now=$(answer) || fail "The container runs, but the library does not answer. Look at: scripts/linux/container.sh logs"
        echo "The library is running: $now"
        echo "Folder: $(folder)"
        ;;
      logs) podman logs --tail 50 "$@" "$name" ;;
      backup) backup ;;
      update) update ;;
    esac
    ;;
  *) usage >&2; exit 2 ;;
esac
