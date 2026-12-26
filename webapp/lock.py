"""PIN lock for the web UI, so it can be opened from a phone.

The app can place paper orders and spend API credits, so:
- With TA_WEB_PIN set, every page and API call needs the PIN, on this computer too.
- Without it, only this computer can use the app. Anything that came through a proxy or tunnel is refused.

Sessions are kept in memory: restarting the app signs every device out.
"""

import hmac
import json
import os
import re
import secrets
import threading
import time
from http.cookies import CookieError, SimpleCookie
from urllib.parse import urlsplit

COOKIE = "ta_session"
SESSION_SECONDS = 30 * 24 * 3600
FREE_TRIES = 5          # wrong PINs before the wait starts
FIRST_WAIT = 60         # seconds, doubled by each further wrong PIN
LONGEST_WAIT = 3600
MAX_BODY = 1000

PIN_RE = re.compile(r"^[0-9]{6,12}$")
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
PROXY_HEADERS = {"forwarded", "x-forwarded-for", "x-forwarded-host", "x-forwarded-proto", "x-real-ip",
                 "cf-connecting-ip", "tailscale-user-login"}
# What a signed-out phone needs to draw the PIN page and its icon, and to show notifications. Nothing here is private.
PUBLIC = {"/login", "/manifest.webmanifest", "/sw.js"}
PUBLIC_PREFIX = "/static/icons/"


def pin() -> str:
    return os.environ.get("TA_WEB_PIN", "").strip()


def status() -> str:
    """'off' (this computer only), 'on', or 'bad' when the PIN is set but unusable."""
    return "off" if not pin() else "on" if PIN_RE.match(pin()) else "bad"


def _host(value: str) -> str:
    try:
        return (urlsplit(f"//{value}").hostname or "").lower()
    except ValueError:
        return ""


class Lock:
    """ASGI middleware. Written without BaseHTTPMiddleware so live run updates still stream."""

    def __init__(self, app, now=time.time):
        self.app, self.now = app, now
        self.sessions: dict[str, float] = {}
        self.wrong, self.wait_until = 0, 0.0
        self.guard = threading.Lock()

    async def __call__(self, scope, receive, send):
        if scope["type"] == "lifespan":
            return await self.app(scope, receive, send)
        if scope["type"] != "http":  # the app has no websockets
            return await send({"type": "websocket.close", "code": 1008})

        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]}
        path, method = scope["path"], scope["method"]
        mode = status()

        if mode == "bad":
            return await _reply(send, 503, "TA_WEB_PIN in .env must be 6 to 12 digits. Fix it and restart the app.")
        if mode == "off" and (_host(headers.get("host", "")) not in LOCAL_HOSTS or PROXY_HEADERS & headers.keys()):
            return await _reply(send, 403, "Set TA_WEB_PIN in .env and restart the app to use it from another device.")
        # A page on another site must not be able to press buttons here.
        if method not in ("GET", "HEAD", "OPTIONS") and "origin" in headers \
                and urlsplit(headers["origin"]).netloc.lower() != headers.get("host", "").lower():
            return await _reply(send, 403, "Request came from another site")

        if mode == "on":
            if path == "/api/login" and method == "POST":
                return await self._login(receive, send, headers)
            token = _cookie(headers)
            if path == "/api/logout" and method == "POST":
                with self.guard:
                    self.sessions.pop(token, None)
                return await _reply(send, 200, "Locked", cookie=_set_cookie("", 0, headers))
            if not self._signed_in(token) and not (path in PUBLIC or path.startswith(PUBLIC_PREFIX)):
                if path.startswith("/api/"):
                    return await _reply(send, 401, "Enter your PIN")
                return await _reply(send, 303, "Enter your PIN", extra=[(b"location", b"/login")])

        async def fresh(message):
            """Make phones check for a newer page instead of reusing an old saved one."""
            if message["type"] == "http.response.start" and not any(
                    k.lower() == b"cache-control" for k, _ in message.get("headers", [])):
                message = {**message, "headers": [*message.get("headers", []), (b"cache-control", b"no-cache")]}
            await send(message)

        await self.app(scope, receive, fresh)

    def _signed_in(self, token: str) -> bool:
        with self.guard:
            now = self.now()
            for old in [t for t, ends in self.sessions.items() if ends <= now]:
                del self.sessions[old]
            return token in self.sessions

    async def _login(self, receive, send, headers):
        body = b""
        while True:
            message = await receive()
            body += message.get("body", b"")
            if len(body) > MAX_BODY:
                return await _reply(send, 413, "Too long")
            if message["type"] == "http.disconnect" or not message.get("more_body"):
                break
        try:
            tried = json.loads(body)["pin"]
        except (ValueError, KeyError, TypeError):
            return await _reply(send, 400, "Send a PIN")

        with self.guard:
            now = self.now()
            wait = self.wait_until - now
            token = ""
            if wait <= 0:
                if hmac.compare_digest(str(tried).encode(), pin().encode()):
                    self.wrong, self.wait_until = 0, 0.0
                    token = secrets.token_urlsafe(32)
                    self.sessions[token] = now + SESSION_SECONDS
                else:
                    self.wrong += 1
                    if self.wrong >= FREE_TRIES:
                        wait = min(LONGEST_WAIT, FIRST_WAIT * 2 ** min(self.wrong - FREE_TRIES, 10))
                        self.wait_until = now + wait
        if token:
            return await _reply(send, 200, "Unlocked", cookie=_set_cookie(token, SESSION_SECONDS, headers))
        if wait > 0:
            minutes = max(1, round(wait / 60))
            return await _reply(send, 429, f"Too many wrong PINs. Try again in {minutes} minute{'s' if minutes > 1 else ''}.")
        return await _reply(send, 401, "Wrong PIN")


def _cookie(headers: dict) -> str:
    try:
        found = SimpleCookie(headers.get("cookie", "")).get(COOKIE)
    except CookieError:
        return ""
    return found.value if found else ""


def _set_cookie(token: str, age: int, headers: dict) -> bytes:
    secure = "; Secure" if headers.get("x-forwarded-proto") == "https" else ""
    return f"{COOKIE}={token}; Max-Age={age}; Path=/; HttpOnly; SameSite=Strict{secure}".encode()


async def _reply(send, code: int, detail: str, cookie: bytes = b"", extra=()):
    body = json.dumps({"detail": detail}).encode()
    headers = [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode()),
               (b"cache-control", b"no-store"), *extra]
    if cookie:
        headers.append((b"set-cookie", cookie))
    await send({"type": "http.response.start", "status": code, "headers": headers})
    await send({"type": "http.response.body", "body": body})
