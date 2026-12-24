"""A price watch goes off once, on a real move through its level, and then follows the alert rules."""

import os
from datetime import UTC, datetime, timedelta
from unittest import mock

import pytest

from webapp import broker, server, trading, tradingview, watcher


class Market:
    def __init__(self):
        self.is_open = True
        self.price = 26.40
        self.age = 1
        self.error = None

    def trades(self, symbols):
        if self.error:
            raise broker.BrokerError(self.error)
        return {s: (self.price, datetime.now(UTC) - timedelta(seconds=self.age)) for s in symbols}

    def clock(self):
        now = datetime.now(UTC)
        return {"is_open": self.is_open, "timestamp": now.isoformat(),
                "next_close": (now + timedelta(hours=3)).isoformat()}


@pytest.fixture
def market(tmp_path, monkeypatch):
    m = Market()
    monkeypatch.setattr(trading, "STATE_DIR", tmp_path)
    monkeypatch.setattr(trading, "ORDER_LOG", tmp_path / "orders.jsonl")
    monkeypatch.setattr(trading, "HALT_FILE", tmp_path / "HALT")
    monkeypatch.setattr(tradingview, "ALERT_LOG", tmp_path / "alerts.jsonl")
    monkeypatch.setattr(watcher, "WATCH_LOG", tmp_path / "watches.jsonl")
    monkeypatch.setattr(watcher, "CLOCK_SEC", 0)
    for key in [k for k in os.environ if k.startswith("TA_")]:
        monkeypatch.delenv(key)
    monkeypatch.setenv("TA_TV_AUTOTRADE", "true")
    monkeypatch.setenv("TA_MAX_POSITION_USD", "200")
    m.submit = mock.Mock(side_effect=lambda o: {"id": "o1", "side": o["side"], "qty": o["qty"]})
    for name, fn in {
        "clock": m.clock, "latest_trades": m.trades, "latest_price": lambda s: None if s == "NOPE" else m.price,
        "account": lambda: {"equity": "1000", "last_equity": "1000", "buying_power": "1000", "status": "ACTIVE"},
        "position": lambda s: None, "positions": lambda: [], "orders": lambda **kw: [], "submit_order": m.submit,
    }.items():
        monkeypatch.setattr(broker, name, fn)
    return m


def run(market, w, *prices):
    """Feed prices one tick at a time; returns how many ticks set the watch off."""
    count = 0
    for p in prices:
        market.price = p
        count += len(w.tick())
    return count


def test_crossing_up_places_one_order_within_the_limit(market):
    watcher.add("pfe", "buy", 26.45)
    assert run(market, watcher.Watcher(), 26.40, 26.44, 26.46, 26.40, 26.50) == 1
    order = market.submit.call_args.args[0]
    assert (order["symbol"], order["side"], order["qty"], order["order_class"]) == ("PFE", "buy", "7", "bracket")
    assert market.submit.call_count == 1
    assert watcher.watches()[0]["result"] == "submitted"
    assert "PFE" in trading._alert_buys()  # so it is sold before the close


@pytest.mark.parametrize("direction,prices,fires", [
    ("cross", (26.50, 26.44), 1),
    ("cross", (26.40, 26.45), 1),          # touching the level counts
    ("cross", (26.50,), 0),                # already past it: no move seen
    ("cross", (26.45, 26.46), 0),          # starts on the level: which side is unknown
    ("cross", (26.45, 26.46, 26.45), 1),
    ("above", (26.50, 26.40), 0),
    ("above", (26.50, 26.40, 26.46), 1),
    ("below", (26.40, 26.50), 0),
    ("below", (26.40, 26.50, 26.45), 1),
])
def test_when_it_goes_off(market, direction, prices, fires):
    watcher.add("PFE", "buy", 26.45, direction)
    assert run(market, watcher.Watcher(), *prices) == fires


def test_ordering_off_only_logs(market, monkeypatch):
    monkeypatch.setenv("TA_TV_AUTOTRADE", "false")
    watcher.add("PFE", "buy", 26.45)
    assert run(market, watcher.Watcher(), 26.40, 26.46) == 1
    market.submit.assert_not_called()
    assert watcher.watches()[0]["result"] == "logged_only"
    assert tradingview.recent()[0]["source"] == "price_watch"


def test_an_old_price_is_ignored(market):
    watcher.add("PFE", "buy", 26.45)
    w = watcher.Watcher()
    run(market, w, 26.40)
    market.age = 3600
    assert run(market, w, 26.50) == 0


def test_an_overnight_jump_does_not_count(market):
    watcher.add("PFE", "buy", 26.45)
    w = watcher.Watcher()
    run(market, w, 26.40)
    market.is_open = False
    run(market, w, 26.60)
    market.is_open = True
    assert run(market, w, 26.60) == 0
    assert run(market, w, 26.44) == 1


def test_kill_switch_blocks_and_a_removed_watch_is_silent(market):
    trading.HALT_FILE.write_text("halted")
    watcher.add("PFE", "buy", 26.45)
    gone = watcher.add("T", "buy", 26.45)
    assert watcher.remove(gone["id"]) and not watcher.remove(gone["id"])
    assert run(market, watcher.Watcher(), 26.40, 26.46) == 1
    assert watcher.watches()[0]["result"] == "blocked"
    market.submit.assert_not_called()


def test_a_restart_never_repeats_a_watch(market):
    watcher.add("PFE", "buy", 26.45)
    assert run(market, watcher.Watcher(), 26.40, 26.46) == 1
    assert run(market, watcher.Watcher(), 26.40, 26.46) == 0


def test_a_price_outage_is_logged_once_and_recovers(market):
    watcher.add("PFE", "buy", 26.45)
    w = watcher.Watcher()
    market.error = "Alpaca 500"
    error = watcher.tick(w)
    assert watcher.tick(w, error) == error
    assert [e["event"] for e in tradingview.recent()] == ["watch_error"]
    market.error = None
    assert watcher.tick(w, error) is None


@pytest.mark.parametrize("args", [
    ("", "buy", 10), ("PFE", "short", 10), ("PFE", "buy", 0), ("PFE", "buy", float("nan")),
    ("PFE", "buy", 10, "sideways"), ("NOPE", "buy", 10), ("PFE", "buy", 201),
])
def test_bad_watches_are_refused(market, args):
    with pytest.raises(watcher.WatchError):
        watcher.add(*args)
    assert watcher.watches() == []


def test_api_reports_whether_anything_is_watching(market, monkeypatch):
    server.watches_add(server.WatchRequest(ticker="PFE", action="buy", price=26.45))
    monkeypatch.setattr(server, "_listener", lambda: {})
    assert server.watches_list()["running"] is False
    monkeypatch.setattr(server, "_listener", lambda: {"price_watch": True, "autotrade": False})
    d = server.watches_list()
    assert (d["running"], d["autotrade"], d["watches"][0]["ticker"]) == (True, False, "PFE")
    with pytest.raises(server.HTTPException) as bad:
        server.watches_add(server.WatchRequest(ticker="PFE", action="buy", price=-1))
    assert bad.value.status_code == 400
