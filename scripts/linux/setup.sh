#!/usr/bin/env bash
# Sets up the library, or updates it to the program in this folder. Safe to run again, the library is kept.
#   scripts/linux/setup.sh ["/path/to/library folder"]
# LOOKUPS=off uses only arXiv, see "What leaves the computer" in the README.
set -euo pipefail
cd "$(dirname "$0")/../.."
name=research-link-mcp image=localhost/research-link-mcp
command -v podman >/dev/null || { echo "Podman is not installed. Install it with your package manager." >&2; exit 1; }

# Options of an existing installation are kept
old_folder='' old_lookups=''
if podman container exists "$name"; then
  old_folder=$(podman container inspect --format '{{range .Mounts}}{{if eq .Destination "/library"}}{{.Source}}{{end}}{{end}}' "$name")
  old_lookups=$(podman container inspect --format '{{range .Config.Env}}{{println .}}{{end}}' "$name" | sed -n 's/^RESEARCH_LOOKUPS=//p')
fi
folder=${1:-${old_folder:-$HOME/Research Library}}
lookups=${LOOKUPS:-${old_lookups:-on}}
mkdir -p "$folder"
folder=$(cd "$folder" && pwd)

podman build -t "$image" .
podman container exists "$name" && podman rm -f "$name" >/dev/null
# SELinux (Fedora and others) needs a label on the folder
label=''
if command -v getenforce >/dev/null && [ "$(getenforce)" = Enforcing ]; then label=:Z; fi
podman run -d --name "$name" --restart=always --cap-drop=all --security-opt=no-new-privileges --read-only --tmpfs /tmp \
  -e "RESEARCH_LOOKUPS=$lookups" -p 127.0.0.1:8765:8765 -v research-link-data:/data -v "$folder:/library$label" "$image" >/dev/null

for _ in $(seq 60); do
  if curl -fsS http://127.0.0.1:8765/health >/dev/null 2>&1; then
    echo "The library is running. PDFs go into: $folder/inbox"
    exit 0
  fi
  sleep 0.5
done
podman logs --tail 20 "$name" >&2
echo "The library started but does not answer, see the log above." >&2
exit 1
