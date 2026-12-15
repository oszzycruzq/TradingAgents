"""TradingView alerts become paper orders only with the right secret, autotrade on, and every risk check passing."""

import json
import os
import tempfile
import unittest
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from unittest import mock

from webapp import broker, trading, tradingview

SECRET = "test-secret-123"


class FakeBroker:
    """Stands in for Alpaca: an open market, $100k paper account, NVDA at $127.50."""

    def __init__(self):
        self.is_open = True
        self.held = {}
        self.submitted = []

    def install(self, test):
        for name, fn in {
            "clock": lambda: {"is_open": self.is_open},
            "account": lambda: {"equity": "100000", "last_equity": "100000", "buying_power": "100000",
                                "status": "ACTIVE"},
            "position": lambda s: {"qty": str(self.held[s])} if self.held.get(s) else None,
            "positions": lambda: [],
            "latest_price": lambda s: 127.5,
            "orders": lambda **kw: [],
            "cancel_order": lambda oid: None,
            "submit_order": self.submit,
        }.items():
            patcher = mock.patch.object(broker, name, side_effect=fn)
            patcher.start()
            test.addCleanup(patcher.stop)

    def submit(self, order):
        self.submitted.append(order)
        return {"id": f"order-{len(self.submitted)}", "symbol": order["symbol"], "side": order["side"],
                "qty": order["qty"], "status": "accepted"}


class AlertTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        state = Path(tmp.name)
        for target, name, value in [
            (trading, "STATE_DIR", state), (trading, "ORDER_LOG", state / "orders.jsonl"),
            (trading, "HALT_FILE", state / "HALT"), (tradingview, "ALERT_LOG", state / "alerts.jsonl"),
        ]:
            patcher = mock.patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        env = mock.patch.dict(os.environ)  # restores the whole environment afterwards
        env.start()
        self.addCleanup(env.stop)
        for key in [k for k in os.environ if k.startswith("TA_")]:
            del os.environ[key]  # default risk limits, whatever the developer's .env says
        os.environ.update({"TA_TV_WEBHOOK_SECRET": SECRET, "TA_TV_AUTOTRADE": "true"})
        self.broker = FakeBroker()
        self.broker.install(self)

    def send(self, **fields):
        body = {"secret": SECRET, "ticker": "NVDA", "action": "buy", **fields}
        return tradingview.handle(json.dumps(body).encode())

    # --- who may send alerts

    def test_off_until_a_secret_is_set(self):
        with mock.patch.dict(os.environ, {"TA_TV_WEBHOOK_SECRET": ""}):
            code, body = self.send()
        self.assertEqual(code, 503)
        self.assertEqual(self.broker.submitted, [])

    def test_wrong_secret_is_refused_before_anything_else(self):
        code, _ = self.send(secret="guess")
        self.assertEqual(code, 401)
        broker.clock.assert_not_called()
        self.assertEqual(self.broker.submitted, [])

    def test_message_must_be_a_json_object(self):
        self.assertEqual(tradingview.handle(b"buy NVDA")[0], 400)
        self.assertEqual(tradingview.handle(b"[1, 2]")[0], 400)

    def test_unknown_action_or_ticker_is_invalid(self):
        self.assertEqual(self.send(action="short")[0], 400)
        self.assertEqual(self.send(ticker="")[0], 400)
        self.assertEqual(self.broker.submitted, [])

    # --- placing orders

    def test_logs_only_while_autotrade_is_off(self):
        with mock.patch.dict(os.environ, {"TA_TV_AUTOTRADE": "false"}):
            code, body = self.send()
        self.assertEqual((code, body["result"]), (200, "logged_only"))
        self.assertTrue(body["allowed"])
        self.assertEqual(self.broker.submitted, [])

    def test_buy_places_a_bracket_paper_order(self):
        code, body = self.send(ticker="NASDAQ:NVDA", id="entry-1")
        self.assertEqual((code, body["result"]), (200, "submitted"))
        order = self.broker.submitted[0]
        self.assertEqual((order["symbol"], order["side"], order["order_class"]), ("NVDA", "buy", "bracket"))
        self.assertEqual(order["qty"], "39")  # $5,000 limit per stock / $127.50
        self.assertTrue(order["client_order_id"].startswith("tv-NVDA-"))
        self.assertEqual(json.loads(tradingview.ALERT_LOG.read_text().splitlines()[-1])["event"], "submitted")

    def test_each_alert_trades_once(self):
        self.assertEqual(self.send(id="entry-1")[1]["result"], "submitted")
        self.broker.held["NVDA"] = 0  # even with no position, a repeat must not buy again
        code, body = self.send(id="entry-1")
        self.assertEqual(body["result"], "blocked")
        self.assertIn("Alert not already traded", body["reason"])
        self.assertEqual(len(self.broker.submitted), 1)

    def test_sell_closes_a_long_and_is_not_blocked_by_the_buy_the_same_day(self):
        self.send(id="entry-1")
        self.broker.held["NVDA"] = 39
        code, body = self.send(action="sell", id="exit-1")
        self.assertEqual(body["result"], "submitted")
        sell = self.broker.submitted[1]
        self.assertEqual((sell["side"], float(sell["qty"])), ("sell", 39))

    def test_alert_orders_do_not_block_a_saved_run_order(self):
        self.send(id="entry-1")
        self.assertFalse(trading._already_traded("NVDA", date.today().isoformat()))

    # --- risk checks

    def test_sell_without_a_position_never_shorts(self):
        code, body = self.send(action="sell")
        self.assertEqual(body["result"], "blocked")
        self.assertEqual(self.broker.submitted, [])

    def test_market_closed_blocks(self):
        self.broker.is_open = False
        self.assertEqual(self.send()[1]["result"], "blocked")
        self.assertEqual(self.broker.submitted, [])

    def test_kill_switch_blocks(self):
        trading.HALT_FILE.parent.mkdir(parents=True, exist_ok=True)
        trading.HALT_FILE.write_text("halted")
        body = self.send()[1]
        self.assertEqual(body["result"], "blocked")
        self.assertIn("Kill switch off", body["reason"])

    def test_stale_alert_is_ignored(self):
        old = (datetime.now(UTC) - timedelta(minutes=10)).strftime("%Y-%m-%dT%H:%M:%SZ")
        code, body = self.send(time=old)
        self.assertEqual(body["result"], "stale")
        broker.clock.assert_not_called()

    def test_fresh_alert_with_tradingview_time_goes_through(self):
        now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.assertEqual(self.send(time=now)[1]["result"], "submitted")


class ListenerTest(unittest.TestCase):
    def test_listener_only_serves_alerts_and_health(self):
        import _socket
        import socket

        from fastapi.testclient import TestClient

        # On Windows the test client's event loop connects a socket pair over loopback;
        # allow that one address, the suite's guard still refuses everything else.
        def loopback_only(sock, address):
            if address[0] != "127.0.0.1":
                raise OSError(f"test tried to reach the network: {address}")
            return _socket.socket.connect(sock, address)

        guard = mock.patch.object(socket.socket, "connect", loopback_only)
        guard.start()
        self.addCleanup(guard.stop)
        client = TestClient(tradingview.create_app())
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        with mock.patch.dict(os.environ, {"TA_TV_WEBHOOK_SECRET": SECRET}), \
                mock.patch.object(tradingview, "ALERT_LOG", Path(tmp.name) / "alerts.jsonl"):
            self.assertEqual(client.get("/health").json()["enabled"], True)
            self.assertEqual(client.post("/tradingview", content=b'{"secret": "nope"}').status_code, 401)
        for path in ("/", "/api/paper", "/api/paper/kill", "/docs"):
            self.assertEqual(client.get(path).status_code, 404, path)


if __name__ == "__main__":
    unittest.main()
