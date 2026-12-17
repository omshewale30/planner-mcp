# Hosting planner-mcp on Carolina CloudApps

`planner-mcp serve` runs the same 15 tools over HTTP instead of stdio, so any MCP client can reach the board from any machine without the laptop being on: Codex, Claude Code, Claude desktop. Callers send an API key in the `Authorization: Bearer` header. Without the key the server answers 401, and it will not start without one.

The stdio mode for Claude desktop on this Mac is unchanged and still works.

## How sign-in stays on

Microsoft sign-in happens on the laptop (`uv run planner-mcp login`), because UNC allows only the browser flow. The first deploy copies the resulting sign-in onto the server's persistent volume. From then on the server refreshes the token by itself and writes it back to the volume, about every hour while it is used.

It keeps working until Microsoft ends the sign-in, which in practice happens every few days (Microsoft signs you out of all sessions at once). Tool calls then return `"Not signed in"` with Microsoft's `AADSTS` reason.

Once, put the https URL `deploy.sh` printed in your shell profile next to the API key:

```bash
export PLANNER_MCP_URL=https://<route host>/mcp
```

Then, whenever the server reports `"Not signed in"`, run `uv run planner-mcp login`. It opens the browser for the UNC sign-in and sends the new sign-in to the server: no `oc`, rebuild or restart. The server refuses a sign-in for another app, tenant or account; `deploy/reseed-signin.sh` replaces it regardless. Without `PLANNER_MCP_URL`, `login` signs in on the laptop only.

## First deploy

1. **Sign in to the cluster.** Connect to the UNC VPN if you're off campus. Then open the CloudApps web console, choose your name (top right), then **Copy login command**, and run the `oc login --token=... --server=https://api.cloudapps.unc.edu:6443` line it shows. Select your project: `oc project <your-project>`.
2. **GitHub token for the server.** Create a classic personal access token with `repo` and `read:org` scopes ([github.com/settings/tokens](https://github.com/settings/tokens)). If FO-AI enforces SSO, GitHub shows a **Configure SSO** button next to the token; authorize it for FO-AI there. Then `export GH_TOKEN=<token>` and check it before it goes up: `uv run python e2e/container_check.py` uses `$GH_TOKEN` when set. That check covers reading issues. The two GitHub write tools (`close_issue`, `set_issue_fields`) have not been tried with this narrower token yet.
3. **Deploy:** `deploy/deploy.sh`. It:
   1. builds the image from the GitHub repo's `main` branch
   2. creates the secrets (your config, a generated API key, the GitHub token)
   3. rolls out the server
   4. copies your sign-in onto it
   5. prints the URL

   Step 4 runs only on the first deploy. After that the server's sign-in is the live copy, and `uv run planner-mcp login` replaces it (see above).

Re-run `deploy/deploy.sh` after pushing to `main` to ship new code. It keeps the API key.

Get the API key any time with:

```bash
oc extract secret/planner-mcp-secrets --keys=PLANNER_MCP_API_KEY --to=-
```

## Connecting clients

Put the key in your shell profile, e.g. `export PLANNER_MCP_API_KEY=...` in `~/.zshrc`. Replace `<URL>` with the URL `deploy.sh` printed, ending in `/mcp`.

**Codex**

```bash
codex mcp add planner-board --url <URL> --bearer-token-env-var PLANNER_MCP_API_KEY
```

**Claude Code**

```bash
claude mcp add --transport http --scope user planner-board <URL> \
  --header 'Authorization: Bearer ${PLANNER_MCP_API_KEY}'
```

**Claude desktop** (Settings → Developer → Edit Config; needs Node.js). This replaces the local `planner-board` entry:

```json
"planner-board": {
  "command": "npx",
  "args": ["-y", "mcp-remote", "<URL>", "--transport", "http-only",
           "--header", "Authorization:${AUTH_HEADER}"],
  "env": { "AUTH_HEADER": "Bearer <the API key>" }
}
```

A claude.ai web or mobile connector would need OAuth sign-in on the server, which this does not implement.

## Things to know

- **Idling.** CloudApps pauses apps with no traffic. The first call after a quiet spell wakes the pod and can time out once; retry it.
- **One pod.** The token cache lives on a single-writer volume, so the Deployment runs one replica and replaces it rather than overlapping two (`strategy: Recreate`).
- **Secrets stay out of git and the image.** `config.yaml`, the token cache, the API key and the GitHub token live only in OpenShift Secrets and the volume.
- **Rotate the API key** by deleting the secret and re-running the deploy: `oc delete secret planner-mcp-secrets` (with `GH_TOKEN` exported), then `deploy/deploy.sh`. Then update the clients.

## Testing the image before deploying

```bash
uv run python e2e/container_check.py
```

It builds the image and runs it the way OpenShift does: a random non-root user, a writable `/data`, and the config mounted read-only. It then checks, against the real board and GitHub using read-only tools:

- the server refuses to start without a key
- requests with no key or a wrong key, and sign-in uploads with no key, get 401; uploads to a plain `http://` URL are refused
- all 15 tools are listed behind a non-localhost hostname
- a call with no sign-in returns a clear error, and a dead sign-in returns Microsoft's `AADSTS` reason
- after the sign-in is uploaded the way `planner-mcp login` does it, the same running server reads the board and GitHub, and the file is owner-only
- the server writes the refreshed token back to the volume
- uploads that are not a sign-in, or are for another app, tenant or account, are refused and leave the server's sign-in untouched

The report is written to `e2e/out/container-check.json`.
