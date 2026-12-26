"""Price watches: "buy PFE when it crosses 26.45", without needing a TradingView plan.

The web UI adds and removes watches; the listener (python -m webapp.tradingview) checks prices on
Alpaca's free IEX feed every few seconds while the market is open. A watch that goes off is treated
exactly like a TradingView alert: same risk checks, same dollar limits, same selling before the
close, and nothing is ordered unless TA_TV_AUTOTRADE=true. Each watch goes off once.

A watch goes off when the price moves from one side of its level to the level or past it, as seen
since the listener started or the market opened. A jump over the level overnight doesn't count.
"""

import contextlib
import json
import math
import threading
import time
import uuid
from datetime import UTC, datetime

from . import broker, push, trading, tradingview

WATCH_LOG = trading.STATE_DIR / "price_watches.jsonl"
DIRECTIONS = ("cross", "above", "below")
POLL_SEC = 5
CLOCK_SEC = 20
MAX_TRADE_AGE_SEC = 120  # an older last trade says nothing about the price now
MAX_ACTIVE = 20


class WatchError(ValueError):
    pass


def _log(entry: dict):
    WATCH_LOG.parent.mkdir(parents=True, exist_ok=True)
    entry = {"ts": datetime.now().isoformat(timespec="seconds"), **entry}
    with WATCH_LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")


def watches() -> list[dict]:
    """Every watch that hasn't been removed, newest first. The file only ever grows by whole lines,
    so the web UI and the listener can both write to it."""
    rows = {}
    if WATCH_LOG.exists():
        for line in WATCH_LOG.read_text(encoding="utf-8").splitlines():
            with contextlib.suppress(ValueError, KeyError):
                e = json.loads(line)
                if e["event"] == "add":
                    rows[e["id"]] = {k: e[k] for k in ("id", "ticker", "action", "price", "direction")}
                    rows[e["id"]].update(added=e["ts"], status="active")
                elif e["event"] == "remove":
                    rows.pop(e["id"], None)
                elif e["event"] == "fired" and e["id"] in rows:
                    rows[e["id"]].update(status="fired", fired=e["ts"], fired_price=e["price"],
                                         result=e["result"], reason=e.get("reason"))
    return list(rows.values())[::-1]


def active() -> list[dict]:
    return [w for w in watches() if w["status"] == "active"]


def add(ticker: str, action: str, price: float, direction: str = "cross") -> dict:
    symbol = tradingview._symbol(ticker)
    action = action.strip().lower()
    if not symbol:
        raise WatchError("Enter a stock ticker, like PFE")
    if action not in ("buy", "sell"):
        raise WatchError("Action must be buy or sell")
    if direction not in DIRECTIONS:
        raise WatchError("Direction must be cross, above or below")
    if not math.isfinite(price) or price <= 0:
        raise WatchError("Enter a price above 0")
    if len(active()) >= MAX_ACTIVE:
        raise WatchError(f"At most {MAX_ACTIVE} active watches. Remove one first.")
    if broker.latest_price(symbol) is None:  # one bad ticker would break the price request for all
        raise WatchError(f"Alpaca has no price for {symbol}")
    limit = trading.limits()["MAX_POSITION_USD"]
    if action == "buy" and price > limit:
        raise WatchError(f"One share at ${price:,.2f} is over your ${limit:,.0f} per-stock limit")
    watch = {"id": uuid.uuid4().hex[:10], "ticker": symbol, "action": action, "price": round(price, 4),
             "direction": direction}
    _log({"event": "add", **watch})
    return watch


def remove(watch_id: str) -> bool:
    if not any(w["id"] == watch_id for w in watches()):
        return False
    _log({"event": "remove", "id": watch_id})
    return True


def _side(price: float, level: float) -> int:
    return (price > level) - (price < level)


class Watcher:
    """Remembers which side of its level each stock was last on."""

    def __init__(self):
        self.sides: dict[str, int] = {}
        self._clock: dict = {}
        self._clock_at = -math.inf

    def _market_open(self) -> bool:
        if time.monotonic() - self._clock_at >= CLOCK_SEC:
            self._clock = broker.clock()
            self._clock_at = time.monotonic()
        return bool(self._clock.get("is_open"))

    def tick(self) -> list[dict]:
        """Check every active watch once. Returns the ones that went off."""
        todo = active()
        if not todo:
            self.sides.clear()
            return []
        if not self._market_open():
            self.sides.clear()  # start fresh at the next open
            return []
        trades = broker.latest_trades(sorted({w["ticker"] for w in todo}))
        fired = []
        for w in todo:
            price, at = trades.get(w["ticker"], (None, None))
            if not price or not at or (datetime.now(UTC) - at).total_seconds() > MAX_TRADE_AGE_SEC:
                continue
            before, now = self.sides.get(w["id"], 0), _side(price, w["price"])
            if now:
                self.sides[w["id"]] = now
            wanted = {"above": (-1,), "below": (1,)}.get(w["direction"], (-1, 1))
            if before and now != before and before in wanted:
                fired.append(self._fire(w, price))
        return fired

    def _fire(self, w: dict, price: float) -> dict:
        # Marked as fired before anything is sent: a crash here may miss an order, never repeat one.
        _log({"event": "fired", "id": w["id"], "price": price, "result": "sending"})
        alert_id = f"watch-{w['id']}"
        try:
            result, extra = tradingview.act(w["ticker"], w["action"].upper(), alert_id)
        except Exception as exc:
            result, extra = "error", {"reason": str(exc) or type(exc).__name__}
        row = {"ticker": w["ticker"], "action": w["action"], "level": w["price"], "seen_price": price,
               "alert_id": alert_id, "source": "price_watch", **extra}
        tradingview._log({"event": result, **row})
        _log({"event": "fired", "id": w["id"], "price": price, "result": result, "reason": extra.get("reason")})
        push.watch_fired({"result": result, **row})
        return {"result": result, **row}


def tick(watcher: Watcher, last_error: str | None = None) -> str | None:
    """One round that never raises. Returns the error, logged once while it repeats."""
    try:
        fired = watcher.tick()
    except Exception as exc:
        error = str(exc) or type(exc).__name__
        if error != last_error:
            tradingview._log({"event": "watch_error", "reason": error})
            print(f"  can't check prices, retrying: {error}", flush=True)
        return error
    for f in fired:
        why = f" ({f['reason']})" if f.get("reason") else ""
        print(f"  watch went off: {f['action']} {f['ticker']} at {f['seen_price']} -> {f['result']}{why}", flush=True)
    return None


def loop(stop: threading.Event):
    watcher, error = Watcher(), None
    while not stop.wait(POLL_SEC):
        error = tick(watcher, error)
