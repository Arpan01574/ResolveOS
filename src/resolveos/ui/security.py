"""Single-process, loopback-only boundary. Only the websocket transport is enabled."""

import json
import re

from nicegui import Client
from starlette.requests import HTTPConnection
from starlette.responses import PlainTextResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from .client import COOKIE, Broker


def allowed_frame(value: str, cid: str) -> bool:
    if value in ("2", "3", "1", "41") or re.fullmatch(r"40(\{\})?", value):
        return True
    match = re.fullmatch(r"42[0-9]*(\[.*\])", value, re.S)
    if match:
        try:
            event, payload = json.loads(match[1])
            return (
                event in ("handshake", "event", "ack", "javascript_response")
                and isinstance(payload, dict)
                and payload.get("client_id") == cid
            )
        except (ValueError, TypeError, RecursionError):
            pass
    return False


class Boundary:
    def __init__(self, app: ASGIApp, broker: Broker, port: int) -> None:
        self.app = app
        self.broker = broker
        self.host = f"127.0.0.1:{port}"

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in {"http", "websocket"}:
            return await self.app(scope, receive, send)
        conn = HTTPConnection(scope)
        origin = conn.headers.get("origin")
        valid = conn.headers.get("host") == self.host and (
            origin == "http://" + self.host or (not origin and scope.get("method") == "GET")
        )
        if scope["type"] == "websocket":
            key = conn.cookies.get(COOKIE, "")
            cid = conn.query_params.get("client_id", "")
            client = Client.instances.get(cid)
            if not (
                valid
                and client
                and client.request
                and self.broker.current(key)
                and client.request.cookies.get(COOKIE) == key
                and conn.query_params.get("transport") == "websocket"
                and len(conn.query_params.getlist("client_id")) == 1
            ):
                return await send({"type": "websocket.close", "code": 1008})

            async def guarded() -> Message:
                frame = await receive()
                if frame["type"] == "websocket.receive" and not (
                    allowed_frame(frame.get("text") or "", cid) and self.broker.current(key)
                ):
                    await send({"type": "websocket.close", "code": 1008})
                    return {"type": "websocket.disconnect", "code": 1008}
                return frame

            return await self.app(scope, guarded, send)
        if (
            not valid
            or scope["path"].rstrip("/").endswith("/socket.io")
            or scope["method"] not in {"GET", "POST"}
            or (scope["method"] == "POST" and scope["path"] not in {"/login", "/logout"})
        ):
            return await PlainTextResponse("Forbidden", 403)(scope, receive, send)

        async def headers(msg: Message) -> None:
            if msg["type"] == "http.response.start":
                msg["headers"].extend(
                    [
                        (b"x-content-type-options", b"nosniff"),
                        (b"referrer-policy", b"same-origin"),
                        (
                            b"content-security-policy",
                            b"default-src 'self'; script-src 'self' 'unsafe-inline' 'unsafe-eval'; connect-src 'self' ws://"
                            + self.host.encode()
                            + b"; style-src 'self' 'unsafe-inline'; img-src 'self' data:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'",
                        ),
                    ]
                )
                if not scope["path"].startswith("/_nicegui/"):
                    msg["headers"].append((b"cache-control", b"no-store"))
            await send(msg)

        await self.app(scope, receive, headers)
