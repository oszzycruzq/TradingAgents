"""Turns a saved run's BUY / SELL / HOLD into a paper order, guarded by hard risk limits.

The agents only propose. Every order passes the checks below in plain code, and the
user places it with a click. Limits come from .env (see LIMIT_DEFAULTS).
"""

import contextlib
import json
import math
import os
import threading
import time
import uuid
from datetime import date, datetime, timedelta
from pathlib import Path

from . import broker

STATE_DIR = Path("eval_results") / "paper_trading"
ORDER_LOG = STATE_DIR / "orders.jsonl"
HALT_FILE = STATE_DIR / "HALT"

# Held around "check, then order" in the listener, whose alerts, price watches and end-of-day selling
# run on different threads. It lives here because `python -m webapp.tradingview` loads that module twice.
ORDER_LOCK = threading.Lock()

LIMIT_DEFAULTS = {
    "MAX_POSITION_USD": 5000,      # most money in any one stock
    "MAX_EXPOSURE_USD": 20000,     # most money in all positions together
    "DAILY_LOSS_LIMIT_USD": 1000,  # no new buys once today's loss reaches this
    "MAX_ORDERS_PER_DAY": 10,
    "STOP_LOSS_PCT": 5,            # every buy gets a protective stop this far below
    "TAKE_PROFIT_PCT": 10,
    "MAX_DECISION_AGE_DAYS": 4,    # ignore decisions made for older trading dates
    "CLOSE_ALERTS_MIN_BEFORE": 10,  # sell alert positions this many minutes before the close (0 = hold them)
}


def limits() -> dict:
    out = {}
    for key, default in LIMIT_DEFAULTS.items():
        try:
            out[key] = float(os.environ.get(f"TA_{key}", default))
        except ValueError:
            out[key] = float(default)
    return out


def halted() -> bool:
    return HALT_FILE.exists()


def _log(entry: dict):
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    entry = {"ts": datetime.now().isoformat(timespec="seconds"), **entry}
    with ORDER_LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")


def _log_entries() -> list[dict]:
    if not ORDER_LOG.exists():
        return []
    rows = []
    for line in ORDER_LOG.read_text(encoding="utf-8").splitlines():
        with contextlib.suppress(ValueError):
            rows.append(json.loads(line))
    return rows


def _submitted_today() -> int:
    today = date.today().isoformat()
    return sum(1 for e in _log_entries() if e.get("event") == "submitted" and e["ts"].startswith(today))


def _already_traded(ticker: str, trade_date: str) -> bool:
    """Whether an order already went in for this saved run. TradingView alert orders don't count."""
    return any(e.get("event") == "submitted" and e.get("ticker") == ticker and e.get("trade_date") == trade_date
               and not e.get("alert_id") for e in _log_entries())


def _alert_handled(alert_id: str) -> bool:
    return any(e.get("event") == "submitted" and e.get("alert_id") == alert_id for e in _log_entries())


def _minutes_to_close(clock: dict) -> float | None:
    """Minutes until the market closes by Alpaca's own clock, so short days are handled."""
    try:
        left = datetime.fromisoformat(clock["next_close"]) - datetime.fromisoformat(clock["timestamp"])
    except (KeyError, TypeError, ValueError):
        return None
    return left.total_seconds() / 60


def _f(value) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


# 5-tier ratings that lean a way without being a clear Buy or Sell. Never traded.
LEAN_RATINGS = ("Overweight", "Underweight")


def plan(ticker: str, trade_date: str, decision: str | None, rating: str | None = None,
         alert_id: str | None = None) -> dict:
    """Work out the order for a decision and run every risk check. Places nothing.

    With ``alert_id`` the decision comes from a TradingView alert (see tradingview.py): each alert
    may trade once, and only while the market is open, instead of once per saved run.
    """
    lim = limits()
    checks = []

    def check(name, ok, detail):
        checks.append({"name": name, "ok": bool(ok), "detail": detail})
        return ok

    result = {"ticker": ticker, "trade_date": trade_date, "decision": decision, "rating": rating,
              "action": "none", "qty": 0, "price": None, "est_value": 0.0,
              "stop_price": None, "take_profit": None, "checks": checks, "allowed": False}

    if rating in LEAN_RATINGS:
        check("Decision is a clear Buy or Sell", False, f"The portfolio manager rated it {rating}")
        result["reason"] = (f"The agents rated {ticker} {rating}: a lean, not a clear Buy or Sell, "
                            "so no order will be placed.")
        return result

    if decision not in ("BUY", "SELL", "HOLD"):
        check("Decision is clear", False, "Couldn't read a single BUY, SELL or HOLD from the portfolio manager")
        result["decision"] = "UNCLEAR"
        result["reason"] = "The agents' final text doesn't state one clear decision, so no order will be placed."
        return result

    if decision == "HOLD":
        result["reason"] = "The agents said HOLD, so there is nothing to trade."
        return result

    check("Kill switch off", not halted(), "Trading is halted" if halted() else "Not halted")

    if alert_id is None:
        age = (date.today() - date.fromisoformat(trade_date)).days
        check("Decision is recent", age <= lim["MAX_DECISION_AGE_DAYS"],
              f"Made for {trade_date} ({age} day{'s' if age != 1 else ''} ago, limit {lim['MAX_DECISION_AGE_DAYS']:.0f})")
        check("Not already traded", not _already_traded(ticker, trade_date),
              f"An order for {ticker} on {trade_date} was already placed" if _already_traded(ticker, trade_date)
              else "No earlier order for this run")
    else:
        done = _alert_handled(alert_id)
        check("Alert not already traded", not done,
              f"Alert {alert_id} already placed an order" if done else f"Alert {alert_id} is new")
        clock = broker.clock()
        is_open = bool(clock.get("is_open"))
        check("Market open", is_open, "Open" if is_open else "Closed: alert orders only go in during market hours")
        window = lim["CLOSE_ALERTS_MIN_BEFORE"]
        if decision == "BUY" and is_open and window > 0:
            left = _minutes_to_close(clock)
            check("Time left today", left is not None and left > window,
                  "Can't read the closing time" if left is None
                  else f"{left:.0f} min to the close (alert positions are sold {window:.0f} min before)")

    acct = broker.account()
    check("Account can trade", not (acct.get("trading_blocked") or acct.get("account_blocked")),
          f"Status {acct.get('status')}")

    day_pl = _f(acct.get("equity")) - _f(acct.get("last_equity"))
    check("Daily loss limit", day_pl > -lim["DAILY_LOSS_LIMIT_USD"],
          f"Today's P&L ${day_pl:,.2f} (stop at -${lim['DAILY_LOSS_LIMIT_USD']:,.0f})")

    sent = _submitted_today()
    check("Orders per day", sent < lim["MAX_ORDERS_PER_DAY"], f"{sent} of {lim['MAX_ORDERS_PER_DAY']:.0f} used today")

    held = broker.position(ticker)
    held_qty = _f(held.get("qty")) if held else 0.0

    price = broker.latest_price(ticker)
    if not check("Live price available", price and price > 0, f"${price:,.2f}" if price else "No price from Alpaca"):
        result["reason"] = "Blocked by: " + ", ".join(c["name"] for c in checks if not c["ok"])
        return result
    result["price"] = price

    if decision == "SELL":
        if not check("Have shares to sell", held_qty > 0,
                     f"Holding {held_qty:g} shares" if held_qty > 0 else "No position (short selling is off)"):
            result["reason"] = f"SELL, but you don't hold {ticker}. Short selling is turned off."
            return result
        result.update(action="sell", qty=held_qty, est_value=round(held_qty * price, 2))
    else:  # BUY
        if not check("Not already holding", held_qty <= 0, f"Holding {held_qty:g} shares" if held_qty else "No position"):
            result["reason"] = f"You already hold {ticker}."
            return result
        exposure = sum(abs(_f(p.get("market_value"))) for p in broker.positions())
        room = min(lim["MAX_POSITION_USD"], lim["MAX_EXPOSURE_USD"] - exposure, _f(acct.get("buying_power")))
        check("Total exposure", exposure < lim["MAX_EXPOSURE_USD"],
              f"${exposure:,.0f} invested of ${lim['MAX_EXPOSURE_USD']:,.0f} max")
        qty = max(0, math.floor(room / price))
        if not check("Position size", qty >= 1,
                     f"{qty} shares ≈ ${qty * price:,.0f} (max ${lim['MAX_POSITION_USD']:,.0f} per stock)"):
            result["reason"] = "Not enough room under the limits to buy one share."
            return result
        result.update(action="buy", qty=qty, est_value=round(qty * price, 2),
                      stop_price=round(price * (1 - lim["STOP_LOSS_PCT"] / 100), 2),
                      take_profit=round(price * (1 + lim["TAKE_PROFIT_PCT"] / 100), 2))

    result["allowed"] = all(c["ok"] for c in checks)
    if not result["allowed"]:
        result["reason"] = "Blocked by: " + ", ".join(c["name"] for c in checks if not c["ok"])
    return result


def execute(ticker: str, trade_date: str, decision: str, rating: str | None = None,
            alert_id: str | None = None) -> dict:
    """Re-run the checks right before sending, then place the paper order."""
    p = plan(ticker, trade_date, decision, rating, alert_id=alert_id)
    tag = {"alert_id": alert_id} if alert_id else {}
    if not p["allowed"]:
        _log({"event": "blocked", "ticker": ticker, "trade_date": trade_date, "decision": decision,
              "reason": p.get("reason"), **tag})
        raise broker.BrokerError(p.get("reason") or "Blocked by risk checks")

    order = {
        "symbol": ticker,
        "qty": str(p["qty"]),
        "side": p["action"],
        "type": "market",
        # The stop and take-profit copy this from the buy. As day orders they would expire at the
        # close and leave shares held overnight with no stop.
        "time_in_force": "gtc" if p["action"] == "buy" else "day",
        "client_order_id": f"{'tv' if alert_id else 'ta'}-{ticker}-{trade_date}-{uuid.uuid4().hex[:8]}",
    }
    if p["action"] == "buy":
        order.update(order_class="bracket",
                     stop_loss={"stop_price": f"{p['stop_price']:.2f}"},
                     take_profit={"limit_price": f"{p['take_profit']:.2f}"})
    else:
        # Cancel the old stop / take-profit legs first, or they'd hold the shares.
        for o in broker.orders(status="open"):
            if o.get("symbol") == ticker:
                broker.cancel_order(o["id"])
        time.sleep(0.5)

    placed = broker.submit_order(order)
    _log({"event": "submitted", "ticker": ticker, "trade_date": trade_date, "decision": decision,
          "side": p["action"], "qty": p["qty"], "price": p["price"], "stop_price": p["stop_price"],
          "take_profit": p["take_profit"], "order_id": placed.get("id"), "client_order_id": order["client_order_id"],
          **tag})
    return {"order": _order_view(placed), "plan": p}


def _alert_buys() -> dict[str, dict]:
    """Per ticker, the alert buy whose shares may still be held: nothing has sold or cleared it since."""
    latest = {}
    for e in _log_entries():
        if e.get("event") in ("submitted", "alert_position_gone") and e.get("ticker"):
            latest[e["ticker"]] = e
    return {t: e for t, e in latest.items()
            if e["event"] == "submitted" and e.get("side") == "buy" and e.get("alert_id")}


def close_alert_positions() -> list[dict]:
    """Sell what TradingView alerts bought once the close is near. Safe to call over and over.

    Positions from saved runs are left alone. One that outlived its day, because the listener
    wasn't running at the close, is sold as soon as the market is open again. This only ever
    reduces risk, so it works with autotrade off and doesn't count towards the daily order limit.
    """
    window = limits()["CLOSE_ALERTS_MIN_BEFORE"]
    buys = _alert_buys()
    if window <= 0 or not buys:
        return []
    clock = broker.clock()
    if not clock.get("is_open"):
        return []
    left = _minutes_to_close(clock)
    if left is None:
        raise broker.BrokerError("Can't read the closing time from Alpaca")

    today = date.today().isoformat()
    # Positions before orders: a buy that fills in between still shows its stop and take-profit.
    held = {p.get("symbol"): _f(p.get("qty")) for p in broker.positions()}
    open_orders = broker.orders(status="open", limit=500)
    sold, errors = [], []
    for ticker, buy in buys.items():
        mine = [o for o in open_orders if o.get("symbol") == ticker]
        if held.get(ticker, 0) <= 0:
            if not mine:  # stopped out, took profit, or never filled
                _log({"event": "alert_position_gone", "ticker": ticker, "alert_id": buy["alert_id"]})
            continue
        overdue = str(buy.get("trade_date")) < today
        if left > window and not overdue:
            continue
        if any(o.get("side") == "sell" and o.get("type") == "market" for o in mine):
            continue  # already being sold
        try:
            for o in mine:  # the stop and take-profit hold the shares until they're cancelled
                broker.cancel_order(o["id"])
            if mine:
                time.sleep(0.5)
            order = broker.close_position(ticker) or {}
        except broker.BrokerError as exc:
            errors.append(f"{ticker}: {exc}")  # tried again on the next call
            continue
        row = {"ticker": ticker, "qty": held[ticker], "order_id": order.get("id"), "alert_id": buy["alert_id"],
               "reason": "held past its day" if overdue else f"{left:.0f} min before the close"}
        _log({"event": "day_close", **row})
        sold.append(row)
    if errors:
        raise broker.BrokerError("Couldn't sell before the close: " + "; ".join(errors))
    return sold


def kill_switch() -> dict:
    """Halt trading, cancel every open order and close every position."""
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    HALT_FILE.write_text(datetime.now().isoformat(timespec="seconds"), encoding="utf-8")
    errors = []
    for step in (broker.cancel_all_orders, broker.close_all_positions):
        try:
            step()
        except broker.BrokerError as exc:
            errors.append(str(exc))
    _log({"event": "kill_switch", "errors": errors})
    return {"halted": True, "errors": errors}


def resume() -> dict:
    HALT_FILE.unlink(missing_ok=True)
    _log({"event": "resume"})
    return {"halted": False}


def _order_view(o: dict) -> dict:
    return {
        "id": o.get("id"), "symbol": o.get("symbol"), "side": o.get("side"), "qty": o.get("qty"),
        "type": o.get("type"), "status": o.get("status"), "order_class": o.get("order_class"),
        "filled_qty": o.get("filled_qty"), "filled_avg_price": o.get("filled_avg_price"),
        "stop_price": o.get("stop_price"), "limit_price": o.get("limit_price"),
        "submitted_at": o.get("submitted_at"),
    }


def summary() -> dict:
    acct = broker.account()
    equity, last = _f(acct.get("equity")), _f(acct.get("last_equity"))
    after = (date.today() - timedelta(days=7)).isoformat() + "T00:00:00Z"
    try:
        market_open = bool(broker.clock().get("is_open"))
    except broker.BrokerError:
        market_open = None
    return {
        "account": {
            "equity": equity, "cash": _f(acct.get("cash")), "buying_power": _f(acct.get("buying_power")),
            "day_pl": round(equity - last, 2), "day_pl_pct": round((equity - last) / last * 100, 2) if last else 0.0,
            "status": acct.get("status"),
        },
        "positions": [{
            "symbol": p.get("symbol"), "qty": _f(p.get("qty")), "avg_entry": _f(p.get("avg_entry_price")),
            "price": _f(p.get("current_price")), "market_value": _f(p.get("market_value")),
            "unrealized_pl": _f(p.get("unrealized_pl")), "unrealized_pl_pct": _f(p.get("unrealized_plpc")) * 100,
            "day_pl": _f(p.get("unrealized_intraday_pl")),
        } for p in broker.positions()],
        "orders": [_order_view(o) for o in broker.orders(after=after, limit=15)],
        "limits": limits(),
        "halted": halted(),
        "market_open": market_open,
        "orders_today": _submitted_today(),
    }
