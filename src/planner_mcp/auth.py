"""Delegated auth as Om via MSAL, with an on-disk token cache.

Default flow is interactive browser sign-in (authorization code + PKCE on a localhost
redirect). Device-code flow is available as a fallback (`auth_flow: device_code`) but
UNC's Conditional Access blocks it, which surfaces as "You don't have access to this...
authentication flow that is restricted by your admin".

Sign-in only ever happens from `planner-mcp login`. In server mode a missing or dead token
is an error that says so, rather than a browser window popping out of a background process.

Everything user-facing goes to stderr: stdout is the MCP transport.
"""

from __future__ import annotations

import atexit
import json
import logging
import os
import sys
import tempfile
from pathlib import Path

import msal

from .config import Config

log = logging.getLogger(__name__)

REFRESH_TOKEN = msal.TokenCache.CredentialType.REFRESH_TOKEN
ACCOUNT = msal.TokenCache.CredentialType.ACCOUNT


class AuthError(RuntimeError):
    pass


def write_token_cache(path: Path, serialized: str) -> None:
    """Replace the cache file in one step, so a crash mid-write never leaves half a cache.
    mkstemp gives each writer its own temp file, created owner-only (0600) because the
    cache holds a refresh token that acts as Om."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent)
    with os.fdopen(fd, "w") as f:
        f.write(serialized)
    os.replace(tmp, path)


def signin_problem(uploaded: str, cfg: Config, current: str | None) -> str | None:
    """Why an uploaded token cache cannot replace the server's (`current`), or None if it can.
    It must hold a refresh token for this app, for an account in this tenant, and for the
    same account the server already has, so an upload can never switch whose board it is."""
    cache = _parse_cache(uploaded)
    if cache is None:
        return "Not an MSAL token cache (expected the JSON file `planner-mcp login` writes)."
    refreshable = {
        rt.get("home_account_id")
        for rt in cache.get(REFRESH_TOKEN, {}).values()
        if rt.get("client_id") == cfg.client_id
    }
    if not refreshable:
        return f"The token cache has no refresh token for app {cfg.client_id}."
    signed_in = refreshable & {
        account.get("home_account_id")
        for account in cache.get(ACCOUNT, {}).values()
        if account.get("realm") == cfg.tenant_id
    }
    if not signed_in:
        return f"The token cache has no account in tenant {cfg.tenant_id}."
    # An unreadable server cache has no account, so it can never block its own replacement.
    server_cache = _parse_cache(current) if current else None
    server_accounts = {
        account.get("home_account_id") for account in (server_cache or {}).get(ACCOUNT, {}).values()
    }
    if server_accounts and server_accounts.isdisjoint(signed_in):
        return (
            "The token cache is for a different account than the server's. "
            "deploy/reseed-signin.sh replaces it on purpose."
        )
    return None


def _parse_cache(serialized: str) -> dict | None:
    try:
        cache = json.loads(serialized)
    except ValueError:
        return None
    return cache if isinstance(cache, dict) else None


class TokenProvider:
    def __init__(self, cfg: Config, allow_interactive: bool = False):
        self._cfg = cfg
        self._allow_interactive = allow_interactive
        self._cache = msal.SerializableTokenCache()
        self._cache_path: Path = cfg.token_cache
        self._refresh_error: str | None = None
        self._load()
        atexit.register(self._persist)
        self._app = msal.PublicClientApplication(
            cfg.client_id, authority=cfg.authority, token_cache=self._cache
        )

    def _load(self) -> None:
        if self._cache_path.exists():
            self._cache.deserialize(self._cache_path.read_text())

    def _persist(self) -> None:
        if self._cache.has_state_changed:
            write_token_cache(self._cache_path, self._cache.serialize())

    def _silent(self) -> str | None:
        """A cached or refreshed access token, or None. When Microsoft refuses the refresh,
        its reason is kept for the error Om sees."""
        self._refresh_error = None
        accounts = self._app.get_accounts()
        if not accounts:
            return None
        result = self._app.acquire_token_silent_with_error(self._cfg.scopes, account=accounts[0])
        if result is None:
            return None
        if "access_token" not in result:
            self._refresh_error = result.get("error_description") or result["error"]
            return None
        self._persist()
        return result["access_token"]

    def token(self) -> str:
        access_token = self._silent()
        if access_token is None:
            # The server is long-lived; `planner-mcp login` in a terminal may have written a
            # fresh cache after we loaded ours. Re-read it before telling Om to sign in.
            self._load()
            access_token = self._silent()
        if access_token is not None:
            return access_token

        if not self._allow_interactive:
            reason = f" Microsoft said: {self._refresh_error}" if self._refresh_error else ""
            log.warning("No usable sign-in.%s", reason)
            raise AuthError(
                "Not signed in (or the cached token can no longer be refreshed)."
                f"{reason} Run `planner-mcp login` in a terminal, then retry."
            )

        if self._cfg.auth_flow == "device_code":
            result = self._device_code()
        else:
            result = self._interactive()

        if "access_token" not in result:
            raise AuthError(
                f"Sign-in failed: {result.get('error')}: {result.get('error_description', result)}"
            )
        self._persist()
        return result["access_token"]

    def _interactive(self) -> dict:
        print(
            "[planner-mcp] Opening your browser to sign in. The app registration needs the "
            "redirect URI http://localhost under 'Mobile and desktop applications'.",
            file=sys.stderr,
            flush=True,
        )
        return self._app.acquire_token_interactive(
            scopes=self._cfg.scopes,
            prompt="select_account",
            timeout=300,
            success_template=(
                "<html><body style='font-family:sans-serif'><h3>planner-mcp: signed in.</h3>"
                "<p>You can close this tab and return to the terminal.</p></body></html>"
            ),
        )

    def _device_code(self) -> dict:
        flow = self._app.initiate_device_flow(scopes=self._cfg.scopes)
        if "user_code" not in flow:
            raise AuthError(f"Device flow failed: {flow.get('error_description', flow)}")
        print(f"\n[planner-mcp] {flow['message']}\n", file=sys.stderr, flush=True)
        return self._app.acquire_token_by_device_flow(flow)

    def signed_in_as(self) -> str | None:
        accounts = self._app.get_accounts()
        return accounts[0].get("username") if accounts else None
