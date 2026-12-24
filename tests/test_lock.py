"""Tests for the web UI's PIN lock. Run: python -m unittest discover tests -v"""

import json
import os
import unittest
from unittest import mock

from webapp import lock, server

PIN = "482915"
LOCAL = {"host": "127.0.0.1:8000"}
PHONE = {"host": "pc.example.ts.net", "x-forwarded-for": "100.64.0.2", "x-forwarded-proto": "https"}


def finish(coro):
    """Run a coroutine that never really waits, without an event loop."""
    try:
        coro.send(None)
    except StopIteration:
        return
    raise AssertionError("the lock waited for something")


async def private_app(_scope, _receive, send):
    await send({"type": "http.response.start", "status": 200, "headers": [(b"content-type", b"text/plain")]})
    await send({"type": "http.response.body", "body": b"private"})


class LockTest(unittest.TestCase):
    def setUp(self):
        self.time = 1000.0
        self.lock = lock.Lock(private_app, now=lambda: self.time)

    def call(self, path="/", method="GET", headers=LOCAL, body=None, pin=PIN, cookie=""):
        sent = []

        async def receive():
            return {"type": "http.request", "body": json.dumps(body).encode() if body is not None else b""}

        async def send(message):
            sent.append(message)

        headers = {**headers, **({"cookie": f"{lock.COOKIE}={cookie}"} if cookie else {})}
        scope = {"type": "http", "path": path, "method": method,
                 "headers": [(k.encode(), v.encode()) for k, v in headers.items()]}
        with mock.patch.dict(os.environ, {"TA_WEB_PIN": pin}):
            finish(self.lock(scope, receive, send))
        return sent[0]["status"], dict(sent[0]["headers"]), sent[1]["body"]

    def login(self, tried=PIN, headers=PHONE):
        status, head, _ = self.call("/api/login", "POST", headers, {"pin": tried})
        cookie = head.get(b"set-cookie", b"").decode()
        return status, cookie, cookie.split(";")[0].partition("=")[2]

    def test_without_a_pin_only_this_computer_gets_in(self):
        self.assertEqual(self.call(pin="")[2], b"private")
        self.assertEqual(self.call(pin="", headers={"host": "localhost:8000"})[0], 200)
        self.assertEqual(self.call(pin="", headers=PHONE)[0], 403)
        self.assertEqual(self.call(pin="", headers={**LOCAL, "x-forwarded-for": "1.2.3.4"})[0], 403)
        self.assertEqual(self.call(pin="", headers={"host": "evil.example"})[0], 403)

    def test_an_unusable_pin_locks_everyone_out(self):
        for bad in ("1234", "abcdef", "1" * 13):
            self.assertEqual(self.call(pin=bad)[0], 503, bad)

    def test_pin_is_needed_everywhere(self):
        for headers in (LOCAL, PHONE):
            status, head, body = self.call(headers=headers)
            self.assertEqual((status, head[b"location"]), (303, b"/login"))
            self.assertNotIn(b"private", body)
            self.assertEqual(self.call("/api/paper", headers=headers)[0], 401)
            self.assertEqual(self.call("/api/paper/execute", "POST", headers, {})[0], 401)
            self.assertEqual(self.call("/static/app.js", headers=headers)[0], 303)
        self.assertEqual(self.call("/login")[0], 200)
        self.assertEqual(self.call("/static/icons/icon-192.png")[0], 200)

    def test_right_pin_opens_it_until_the_session_ends(self):
        status, cookie, token = self.login()
        self.assertEqual(status, 200)
        for part in ("HttpOnly", "SameSite=Strict", "Secure"):
            self.assertIn(part, cookie)
        self.assertEqual(self.call("/api/paper", cookie=token)[2], b"private")
        self.assertEqual(self.call("/api/paper", cookie=token + "x")[0], 401)
        self.time += lock.SESSION_SECONDS + 1
        self.assertEqual(self.call("/api/paper", cookie=token)[0], 401)

    def test_plain_http_cookie_works_on_this_computer(self):
        self.assertNotIn("Secure", self.login(headers=LOCAL)[1])

    def test_lock_button_ends_the_session(self):
        token = self.login()[2]
        self.assertEqual(self.call("/api/logout", "POST", cookie=token)[0], 200)
        self.assertEqual(self.call("/api/paper", cookie=token)[0], 401)

    def test_wrong_pins_start_a_growing_wait(self):
        for _ in range(lock.FREE_TRIES - 1):
            self.assertEqual(self.login("000000")[0], 401)
        self.assertEqual(self.login("000000")[0], 429)
        self.assertEqual(self.login()[0], 429)  # even the right PIN waits
        self.time += lock.FIRST_WAIT + 1
        self.assertEqual(self.login("000000")[0], 429)
        self.time += lock.FIRST_WAIT + 1  # the second wait is twice as long
        self.assertEqual(self.login()[0], 429)
        self.time += lock.FIRST_WAIT
        self.assertEqual(self.login()[0], 200)
        self.assertEqual(self.login("000000")[0], 401)  # a right PIN clears the count

    def test_wait_stops_growing_and_open_sessions_survive_it(self):
        token = self.login()[2]
        for _ in range(40):
            self.login("000000")
            self.time = max(self.time, self.lock.wait_until) + 1
        self.login("000000")
        self.assertLessEqual(self.lock.wait_until - self.time, lock.LONGEST_WAIT)
        self.assertEqual(self.call(cookie=token)[0], 200)

    def test_bad_login_messages(self):
        for body in ({}, [], "x", None):
            self.assertEqual(self.call("/api/login", "POST", LOCAL, body)[0], 400)
        self.assertEqual(self.call("/api/login", "POST", LOCAL, {"pin": "1" * 2000})[0], 413)

    def test_other_sites_cannot_press_buttons(self):
        token = self.login()[2]
        for origin, status in (("https://evil.example", 403), ("null", 403), ("https://pc.example.ts.net", 200)):
            headers = {**PHONE, "origin": origin}
            self.assertEqual(self.call("/api/paper/kill", "POST", headers, cookie=token)[0], status, origin)
        self.assertEqual(self.call("/api/paper/kill", "POST", {**LOCAL, "origin": "https://evil.example"}, pin="")[0], 403)

    def test_the_web_app_uses_the_lock(self):
        self.assertIn(lock.Lock, [m.cls for m in server.app.user_middleware])


if __name__ == "__main__":
    unittest.main()
