#!/usr/bin/env bash
# Test of the container, for development. Uses throwaway data and leaves a real library alone.
# To run the library use scripts/linux/container.sh.
set -euo pipefail
cd "$(dirname "$0")/.."
name=research-link-test-$$ volume=research-link-test-$$ port=${PORT:-8799}
image=localhost/research-link-mcp-test
folder=$(mktemp -d)
cleanup() {
  podman rm -f "$name" >/dev/null 2>&1 || true
  podman volume rm "$volume" >/dev/null 2>&1 || true
  podman rmi "$image" >/dev/null 2>&1 || true
  rm -rf -- "$folder"
}
trap cleanup EXIT
healthy() {
  for _ in $(seq 60); do
    curl -fsS "http://127.0.0.1:$port/health" 2>/dev/null && { echo; return; }
    sleep 0.5
  done
  podman logs "$name"; echo "FAILED: the server did not start"; exit 1
}
ask() { podman exec -i "$name" python - "$@" <<'PY'
import asyncio, sys
from mcp.client import Client
async def main():
    async with Client("http://127.0.0.1:8765/mcp") as c:
        if sys.argv[1] == "add":
            r = await c.call_tool("add_paper", {"identifier": "1907.00847"})
        else:
            r = await c.call_tool("search_library", {"query": "interlace theorem"})
        text = r.content[0].text
        print(text[:300])
        return not r.is_error and "Hao Huang" in text
sys.exit(0 if asyncio.run(main()) else "FAILED: unexpected answer")
PY
}
echo "== build"; podman build -t "$image" .
echo "== start"
podman run -d --name "$name" --cap-drop=all --security-opt=no-new-privileges --read-only --tmpfs /tmp \
  -p "127.0.0.1:$port:8765" -v "$volume:/data" -v "$folder:/library" "$image" >/dev/null
healthy
echo "== add a paper"; ask add
echo "== files are in the folder"; ls -l "$folder/papers"; [ -n "$(ls -A "$folder/papers")" ]
echo "== still there after a restart"; podman restart -t 5 "$name" >/dev/null; healthy; ask search
echo "== stdio, as Claude Desktop uses it"
printf '%s\n' '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"test","version":"1"}}}' \
  | timeout 20 podman exec -i "$name" research-link stdio | grep -o '"serverInfo":{[^}]*}'
echo "== backup"; podman exec "$name" research-link backup
echo "ALL PASSED"
