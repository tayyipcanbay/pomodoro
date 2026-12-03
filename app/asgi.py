"""The whole site as one ASGI app: /mcp (+ its OAuth metadata) goes to the MCP server, everything else to Flask.

Run: uvicorn --factory app.asgi:make_app
"""

from urllib.parse import urlsplit

from a2wsgi import WSGIMiddleware
from mcp.server.transport_security import TransportSecuritySettings

from app import create_app
from app.mcp_server import build


def make_app(flask_app=None):
    flask_app = flask_app or create_app()
    public_url = flask_app.config["PUBLIC_URL"]
    host = urlsplit(public_url).netloc
    mcp = build(public_url)
    mcp_app = mcp.streamable_http_app(
        streamable_http_path="/mcp",
        stateless_http=True,          # no server-side sessions: works across instances and scale-to-zero
        json_response=True,
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=[host],
            allowed_origins=[public_url, "https://claude.ai", "https://claude.com"],
        ),
    )
    web = WSGIMiddleware(flask_app, workers=8)

    async def app(scope, receive, send):
        if scope["type"] == "lifespan":
            await mcp_app(scope, receive, send)
            return
        path = scope.get("path", "")
        if path in ("/mcp", "/mcp/") or path.startswith("/.well-known/oauth-protected-resource"):
            if path == "/mcp/":
                scope = {**scope, "path": "/mcp", "raw_path": b"/mcp"}
            elif path == "/.well-known/oauth-protected-resource":       # the root form some clients try first
                alias = "/.well-known/oauth-protected-resource/mcp"
                scope = {**scope, "path": alias, "raw_path": alias.encode()}
            await mcp_app(scope, receive, send)
        else:
            await web(scope, receive, send)

    app.flask = flask_app
    app.mcp = mcp
    return app

