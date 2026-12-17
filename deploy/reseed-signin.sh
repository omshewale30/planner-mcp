#!/usr/bin/env bash
# Copy this laptop's Microsoft sign-in onto the deployed server's volume with `oc cp`.
# deploy.sh runs it on the first deploy, when the server has no sign-in yet. To sign in
# again later, use `uv run planner-mcp login` with PLANNER_MCP_URL set (deploy/README.md);
# run this by hand only to replace the server's sign-in with a different account.
set -euo pipefail

APP=planner-mcp
LAPTOP_CONFIG="${PLANNER_MCP_CONFIG:-$HOME/.config/planner-mcp/config.yaml}"
REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cache="$(uv run --project "$REPO_ROOT" python -c '
import sys; from planner_mcp.config import load; print(load(sys.argv[1]).token_cache)
' "$LAPTOP_CONFIG")"

[[ -f "$cache" ]] || { echo "No sign-in at $cache. Run: uv run planner-mcp login" >&2; exit 1; }
pod="$(oc get pods -l app="$APP" --field-selector=status.phase=Running -o name | head -1)"
[[ -n "$pod" ]] || { echo "No running $APP pod. Is it idled? Open the URL once, then retry." >&2; exit 1; }

oc cp "$cache" "${pod#pod/}:/data/token_cache.json"
oc exec "${pod#pod/}" -- chmod 600 /data/token_cache.json
echo "Sign-in copied to ${pod#pod/}."
