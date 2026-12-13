from html import escape
from pathlib import Path
from secrets import compare_digest, token_urlsafe

from fastapi import FastAPI, Request
from starlette.responses import HTMLResponse, PlainTextResponse, RedirectResponse, Response

from .client import COOKIE, Broker, Problem

ROOT = Path(__file__).parent
ASSETS = {k: (ROOT / k).read_bytes() for k in ("mark.svg", "design.css", "theme.js")}
LOGIN = (ROOT / "login.html").read_text(encoding="utf8")


async def fields(request: Request) -> dict[str, str]:
    size = request.headers.get("content-length", "")
    if (
        not size.isdigit()
        or len(size) > 4
        or int(size) > 4096
        or request.headers.get("content-type") != "application/x-www-form-urlencoded"
    ):
        return {}
    return {k: str(v) for k, v in (await request.form()).items()}


def match(a: str, b: str) -> bool:
    return bool(a and a.isascii() and b.isascii() and compare_digest(a, b))


def install(server: FastAPI, broker: Broker) -> None:
    @server.get("/mark.svg")
    async def mark() -> Response:
        return Response(ASSETS["mark.svg"], media_type="image/svg+xml")

    @server.get("/design.css")
    async def css() -> Response:
        return Response(ASSETS["design.css"], media_type="text/css")

    @server.get("/theme.js")
    async def script() -> Response:
        return Response(ASSETS["theme.js"], media_type="text/javascript")

    def prompt(error: str = "") -> Response:
        nonce = token_urlsafe(24)
        alert = f'<p class="alert" role="alert">{escape(error)}</p>' if error else ""
        r = HTMLResponse(LOGIN.replace("NONCE", broker.sign(nonce)).replace("ERROR", alert))
        r.set_cookie(
            "challenge", nonce, max_age=900, httponly=True, samesite="strict", path="/login"
        )
        return r

    @server.get("/login")
    async def form(request: Request) -> Response:
        if broker.current(request.cookies.get(COOKIE, "")):
            return RedirectResponse("/", 303)
        return prompt(
            "Your session ended. Sign in to continue." if "expired" in request.query_params else ""
        )

    @server.post("/login")
    async def login(request: Request) -> Response:
        data = await fields(request)
        challenge = request.cookies.get("challenge", "")
        if not challenge or not match(broker.sign(challenge), data.get("nonce", "")):
            return prompt("This form expired. Please try again.")
        try:
            key, ttl = await broker.login(data.get("email", "").strip(), data.get("password", ""))
        except Problem as error:
            return prompt(
                "Check your email and password."
                if error.status in {401, 403, 422}
                else error.message
            )
        broker.sessions.pop(request.cookies.get(COOKIE, ""), None)
        r = RedirectResponse("/", 303)
        r.delete_cookie("challenge", path="/login")
        r.set_cookie(COOKIE, key, max_age=ttl, httponly=True, samesite="strict")
        return r

    @server.post("/logout")
    async def logout(request: Request) -> Response:
        key = request.cookies.get(COOKIE, "")
        current = broker.current(key)
        if current and not match(current.csrf, (await fields(request)).get("nonce", "")):
            return PlainTextResponse("Expired form", 403)
        broker.sessions.pop(key, None)
        response = HTMLResponse(
            "<script>localStorage.setItem('session-change',Date.now());location.replace('/login')</script>"
        )
        response.delete_cookie(COOKIE)
        return response
