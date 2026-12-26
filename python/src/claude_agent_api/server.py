import os
import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from urllib.parse import urlsplit

from fastapi import FastAPI
from starlette._utils import get_route_path
from starlette.datastructures import Headers
from starlette.middleware.cors import CORSMiddleware
from starlette.responses import Response
from starlette.types import ASGIApp, Receive, Scope, Send
from strawberry.fastapi import GraphQLRouter

from .client import ClaudeAgentClient
from .config import get_claude_cli_path
from .schema import StreamError, schema


class AgentTransportHandler(GraphQLRouter.graphql_transport_ws_handler_class):
    async def _send_result_stream(self, operation, result_source):
        # Strawberry represents source exceptions as execution results.
        # graphql-transport-ws uses a terminal error frame for these.
        async def results():
            async for result in result_source:
                if result.errors and isinstance(result.errors[0], StreamError):
                    await operation.send_initial_errors(result.errors)
                    return
                yield result

        await super()._send_result_stream(operation, results())


def is_allowed_origin(headers: Headers, allowed: set[str]) -> bool:
    origins = headers.getlist("origin")
    if not origins:
        return True
    origin = origins[0]
    if len(origins) != 1 or not re.fullmatch(
        r"https?://[^/?#@,\\\s]+", origin, re.IGNORECASE
    ):
        return False
    try:
        url = urlsplit(origin)
        if not url.hostname:
            return False
        _ = url.port  # Validate the port.
    except ValueError:
        return False
    forwarded = headers.get("x-forwarded-host", "").split(",")[0].strip()
    return origin in allowed or url.netloc.lower() in (
        headers.get("host", "").lower(),
        forwarded.lower(),
    )


class OriginMiddleware:
    def __init__(self, app: ASGIApp, allowed: set[str]):
        self.app = app
        self.allowed = allowed
        self.graphql = CORSMiddleware(
            app,
            allow_origins=list(allowed),
            allow_methods=["GET", "POST"],
            allow_headers=["*"],
        )

    async def __call__(self, scope: Scope, receive: Receive, send: Send):
        extensions = scope.get("extensions", {})
        if (
            scope["type"] not in ("http", "websocket")
            or get_route_path(scope).rstrip("/") != "/graphql"
        ):
            await self.app(scope, receive, send)
        elif is_allowed_origin(Headers(scope=scope), self.allowed):
            await self.graphql(scope, receive, send)
        elif (
            scope["type"] == "websocket" and "websocket.http.response" not in extensions
        ):
            # Closing before acceptance denies the handshake with HTTP 403.
            await send({"type": "websocket.close", "code": 1008})
        else:
            await Response(status_code=403)(scope, receive, send)


def create_app(
    client: ClaudeAgentClient | None = None, *, allowed_origins: list[str] | None = None
) -> FastAPI:
    agent = (
        client
        if client is not None
        else ClaudeAgentClient(cli_path=get_claude_cli_path())
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        try:
            yield
        finally:
            await agent.close()

    async def context() -> dict[str, ClaudeAgentClient]:
        return {"agent": agent}

    app = FastAPI(title="Claude Agent API - Python Proxy", lifespan=lifespan)
    if allowed_origins is None:
        allowed_origins = os.getenv("CLAUDE_AGENT_API_ALLOWED_ORIGINS", "").split(",")
    allowed = {origin.strip() for origin in allowed_origins} - {"", "*"}
    app.add_middleware(OriginMiddleware, allowed=allowed)

    class AgentRouter(GraphQLRouter):
        graphql_transport_ws_handler_class = AgentTransportHandler

        def is_websocket_origin_allowed(self, request, origin: str) -> bool:
            return is_allowed_origin(request.headers, allowed)

    app.include_router(AgentRouter(schema, context_getter=context), prefix="/graphql")

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    return app


app = create_app()


def main() -> None:
    import uvicorn

    uvicorn.run(app, host=os.getenv("CLAUDE_AGENT_API_HOST") or "127.0.0.1", port=4001)


if __name__ == "__main__":
    main()
