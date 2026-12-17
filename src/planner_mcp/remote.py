"""`planner-mcp serve`: the same MCP tools over Streamable HTTP, for hosting the server.

Any MCP client that can send a header (Codex, Claude Code, Claude desktop through
mcp-remote) connects with `Authorization: Bearer <PLANNER_MCP_API_KEY>`. Without the key
anyone who finds the URL could edit the board and close issues as Om, so the server
refuses to start without one.

Stateless JSON responses, because the hosting platform idles and restarts the pod and
its router cuts long-lived streams: no session has to survive between requests.

`POST /signin`, behind the same key, replaces the server's Microsoft sign-in with the token
cache `planner-mcp login` wrote on the laptop, since UNC allows sign-in only in a browser.
`upload_signin` is the laptop side.
"""

from __future__ import annotations

import hmac
import logging
import os

import httpx
import uvicorn
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from starlette.requests import Request
from starlette.responses import PlainTextResponse, Response
from starlette.status import HTTP_400_BAD_REQUEST
from starlette.types import ASGIApp, Receive, Scope, Send

from . import config as cfgmod
from .auth import signin_problem, write_token_cache

log = logging.getLogger(__name__)

API_KEY_ENV = "PLANNER_MCP_API_KEY"
SERVER_URL_ENV = "PLANNER_MCP_URL"
SIGNIN_PATH = "/signin"
SIGNIN_SAVED = "Sign-in saved on the server."
UPLOAD_TIMEOUT_S = 60  # an idled pod has to start before it can answer
LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}  # plain http is safe only on this machine
PORT_ENV = "PORT"
DEFAULT_PORT = 8080
LISTEN_ALL_INTERFACES = "0.0.0.0"  # inside a container; the platform's router is the edge


class MissingApiKey(RuntimeError):
    pass


class SigninUploadFailed(RuntimeError):
    pass


class RequireBearer:
    """Rejects HTTP requests whose Authorization header is not `Bearer <api_key>`."""

    def __init__(self, app: ASGIApp, api_key: str):
        self._app = app
        self._expected = f"Bearer {api_key}".encode()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and not self._authorized(scope):
            await send({"type": "http.response.start", "status": 401,
                        "headers": [(b"content-type", b"text/plain")]})
            await send({"type": "http.response.body", "body": b"Missing or wrong API key.\n"})
            return
        await self._app(scope, receive, send)

    def _authorized(self, scope: Scope) -> bool:
        given = dict(scope["headers"]).get(b"authorization", b"")
        return hmac.compare_digest(given, self._expected)


def upload_signin(server_url: str, api_key: str, serialized_cache: str) -> str:
    """Send a token cache to the hosted server's sign-in route and return its reply.
    `server_url` can be the /mcp URL the clients use: the route is found from its host."""
    signin_url = httpx.URL(server_url).join(SIGNIN_PATH)
    if signin_url.scheme != "https" and signin_url.host not in LOOPBACK_HOSTS:
        raise SigninUploadFailed(
            f"{server_url} is not https: the upload would send the API key and your Microsoft "
            "sign-in in clear."
        )
    try:
        response = httpx.post(
            signin_url,
            content=serialized_cache,
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=UPLOAD_TIMEOUT_S,
        )
    except httpx.HTTPError as e:
        raise SigninUploadFailed(
            f"Could not reach {signin_url}: {e!r}. An idle server can take a while to wake; "
            "run `planner-mcp login` again."
        ) from e
    if response.status_code != httpx.codes.OK:
        raise SigninUploadFailed(
            f"{signin_url} refused the sign-in ({response.status_code}): {response.text.strip()}"
        )
    return response.text


async def receive_signin(request: Request) -> Response:
    """Replace the server's token cache with the uploaded one if it fits. The running server
    picks it up on its next call: TokenProvider re-reads the file once the sign-in it holds
    stops working."""
    cfg = cfgmod.load()
    uploaded = (await request.body()).decode(errors="replace")
    current = cfg.token_cache.read_text() if cfg.token_cache.exists() else None
    problem = signin_problem(uploaded, cfg, current)
    if problem:
        log.warning("Sign-in upload rejected: %s", problem)
        return PlainTextResponse(problem, status_code=HTTP_400_BAD_REQUEST)
    write_token_cache(cfg.token_cache, uploaded)
    log.info(SIGNIN_SAVED)
    return PlainTextResponse(SIGNIN_SAVED)


def serve(mcp: FastMCP) -> None:
    api_key = os.environ.get(API_KEY_ENV, "").strip()
    if not api_key:
        raise MissingApiKey(
            f"{API_KEY_ENV} is not set. `serve` exposes the board on the network and "
            "will not start without a key for callers to present."
        )
    mcp.settings.stateless_http = True
    mcp.settings.json_response = True
    # FastMCP turns on localhost-only Host checking by default. The route's hostname is
    # whatever the platform assigns; the API key is the access control here.
    mcp.settings.transport_security = TransportSecuritySettings(
        enable_dns_rebinding_protection=False
    )
    mcp.custom_route(SIGNIN_PATH, methods=["POST"])(receive_signin)
    # The custom route is part of this app, so RequireBearer guards it like /mcp.
    app = RequireBearer(mcp.streamable_http_app(), api_key)
    port = int(os.environ.get(PORT_ENV) or DEFAULT_PORT)
    uvicorn.run(app, host=LISTEN_ALL_INTERFACES, port=port, log_level="info")
