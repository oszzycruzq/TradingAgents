"""TradingView alerts become paper orders only with the right secret, autotrade on, and every risk check passing."""

import json
import os
import tempfile
import unittest
from datetime import UTC, date, datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from webapp import broker, trading, tradingview

SECRET = "test-secret-123"


class FakeBroker:
    """Stands in for Alpaca: an open market, $100k paper account, NVDA at $127.50."""

    def __init__(self):
        self.is_open = True
        self.minutes_left = 120
        self.held = {}
        self.open_orders = []
        self.submitted = []
        self.cancelled = []
        self.closed = []
        self.close_error = None

    def install(self, test):
        for name, fn in {
            "clock": self.clock,
            "account": lambda: {"equity": "100000", "last_equity": "100000", "buying_power": "100000",
                                "status": "ACTIVE"},
            "position": lambda s: {"qty": str(self.held[s])} if self.held.get(s) else None,
            "positions": lambda: [{"symbol": s, "qty": str(q), "market_value": str(q * 127.5)}
                                  for s, q in self.held.items() if q],
            "latest_price": lambda s: 127.5,
            "orders": lambda **kw: list(self.open_orders),
            "cancel_order": self.cancelled.append,
            "close_position": self.close,
            "submit_order": self.submit,
        }.items():
            patcher = mock.patch.object(broker, name, side_effect=fn)
            patcher.start()
            test.addCleanup(patcher.stop)

    def clock(self):
        # Alpaca's own format: nanoseconds, and New York time.
        close = datetime(2026, 12, 24, 13, 0, tzinfo=timezone(timedelta(hours=-5)))
        now = close - timedelta(minutes=self.minutes_left)
        return {"is_open": self.is_open, "timestamp": now.strftime("%Y-%m-%dT%H:%M:%S.123456789-05:00"),
                "next_close": close.isoformat()}

    def close(self, symbol):
        if self.close_error:
            raise broker.BrokerError(self.close_error)
        self.closed.append(symbol)
        return {"id": f"close-{symbol}"}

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
        sleep = mock.patch.object(trading.time, "sleep")
        sleep.start()
        self.addCleanup(sleep.stop)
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
        self.assertEqual(order["time_in_force"], "gtc")  # the stop must outlive the day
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
        self.assertEqual((sell["side"], float(sell["qty"]), sell["time_in_force"]), ("sell", 39, "day"))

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


    # --- a small budget, and out by the end of the day

    def test_a_200_dollar_limit_sizes_the_order(self):
        os.environ.update({"TA_MAX_POSITION_USD": "200", "TA_MAX_EXPOSURE_USD": "200"})
        self.send(id="entry-1")
        self.assertEqual(self.broker.submitted[0]["qty"], "1")  # $200 / $127.50
        self.broker.held["NVDA"] = 1
        self.assertEqual(self.send(ticker="AAPL", id="entry-2")[1]["result"], "blocked")  # $72.50 left

    def test_no_new_buys_once_it_is_too_late_to_sell(self):
        self.broker.minutes_left = 9
        body = self.send()[1]
        self.assertEqual(body["result"], "blocked")
        self.assertIn("Time left today", body["reason"])

    def test_sell_alerts_still_work_late_in_the_day(self):
        self.broker.minutes_left = 5
        self.broker.held["NVDA"] = 39
        self.assertEqual(self.send(action="sell")[1]["result"], "submitted")

    def bought(self):
        self.send(id="entry-1")
        self.broker.held["NVDA"] = 39
        self.broker.open_orders = [
            {"id": "stop", "symbol": "NVDA", "side": "sell", "type": "stop"},
            {"id": "profit", "symbol": "NVDA", "side": "sell", "type": "limit"},
            {"id": "other", "symbol": "MSFT", "side": "sell", "type": "stop"},
        ]

    def test_alert_position_is_held_until_the_window_then_sold(self):
        self.bought()
        self.broker.minutes_left = 30
        self.assertIsNone(tradingview.close_tick())
        self.assertEqual((self.broker.closed, self.broker.cancelled), ([], []))
        self.broker.minutes_left = 8
        self.assertIsNone(tradingview.close_tick())
        self.assertEqual(self.broker.closed, ["NVDA"])
        self.assertEqual(self.broker.cancelled, ["stop", "profit"])  # never another stock's orders
        self.assertEqual(tradingview.recent()[0]["event"], "day_close")

    def test_selling_works_with_autotrade_off(self):
        self.bought()
        os.environ["TA_TV_AUTOTRADE"] = "false"
        self.broker.minutes_left = 8
        tradingview.close_tick()
        self.assertEqual(self.broker.closed, ["NVDA"])

    def test_a_sale_in_progress_is_not_repeated(self):
        self.bought()
        self.broker.minutes_left = 8
        self.broker.open_orders = [{"id": "close-NVDA", "symbol": "NVDA", "side": "sell", "type": "market"}]
        tradingview.close_tick()
        self.assertEqual((self.broker.closed, self.broker.cancelled), ([], []))

    def test_a_failed_sale_is_logged_once_and_retried(self):
        self.bought()
        self.broker.minutes_left = 8
        self.broker.close_error = "Alpaca 403: insufficient qty"
        error = tradingview.close_tick()
        self.assertEqual(tradingview.close_tick(error), error)
        self.assertEqual([e["event"] for e in tradingview.recent()].count("day_close_error"), 1)
        self.broker.close_error = None
        self.assertIsNone(tradingview.close_tick(error))
        self.assertEqual(self.broker.closed, ["NVDA"])

    def test_positions_from_elsewhere_are_never_sold(self):
        self.broker.held["NVDA"] = 39
        trading._log({"event": "submitted", "ticker": "NVDA", "side": "buy", "trade_date": "2026-01-02"})
        self.broker.minutes_left = 5
        self.assertIsNone(tradingview.close_tick())
        self.assertEqual(self.broker.closed, [])

    def test_a_stopped_out_stock_bought_again_elsewhere_is_left_alone(self):
        self.bought()
        self.broker.held, self.broker.open_orders = {}, []
        tradingview.close_tick()
        self.broker.held["NVDA"] = 5
        self.broker.minutes_left = 5
        tradingview.close_tick()
        self.assertEqual(self.broker.closed, [])

    def test_an_unfilled_buy_is_still_tracked(self):
        self.send(id="entry-1")
        self.broker.open_orders = [{"id": "order-1", "symbol": "NVDA", "side": "buy", "type": "market"}]
        tradingview.close_tick()
        self.assertIn("NVDA", trading._alert_buys())

    def test_a_missed_close_is_sold_when_the_market_is_next_open(self):
        trading._log({"event": "submitted", "ticker": "NVDA", "side": "buy", "alert_id": "old",
                      "trade_date": "2026-01-02"})
        self.broker.held["NVDA"] = 39
        self.broker.is_open = False
        tradingview.close_tick()
        self.assertEqual(self.broker.closed, [])
        self.broker.is_open = True
        tradingview.close_tick()
        self.assertEqual(self.broker.closed, ["NVDA"])

    def test_zero_turns_same_day_selling_off(self):
        self.bought()
        os.environ["TA_CLOSE_ALERTS_MIN_BEFORE"] = "0"
        self.broker.minutes_left = 5
        tradingview.close_tick()
        self.assertEqual(self.broker.closed, [])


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
