"""TradingView alerts -> Alpaca paper orders, behind the same risk checks as the Paper Account panel.

TradingView sends an alert's message to a public web address (a "webhook"). This module runs a
listener of its own: ``python -m webapp.tradingview`` (port 8001 by default). Point your tunnel
at that port only. The main web UI has no login, so its Kill Switch and order buttons must never
be reachable from the internet.

Settings in .env:
  TA_TV_WEBHOOK_SECRET  Required. Every alert must carry it as "secret"; without it alerts are off.
  TA_TV_AUTOTRADE       "true" places paper orders. Anything else checks and logs alerts only.
  TA_TV_MAX_AGE_SEC     Alerts whose "time" is older than this are ignored (default 120).
  TA_CLOSE_ALERTS_MIN_BEFORE  Shares bought by an alert are sold this many minutes before the market
                        closes (default 10, 0 turns it off). The listener must be running to do it.

Alert message to paste into TradingView (it fills in the {{...}} placeholders):
  {"secret": "<your secret>", "ticker": "{{ticker}}", "action": "{{strategy.order.action}}",
   "time": "{{timenow}}", "id": "{{strategy.order.id}}-{{timenow}}"}
For a plain (non-strategy) alert, write "buy" or "sell" for action. "sell" closes a long
position; short selling stays off. Orders are paper-only: broker.py never calls Alpaca's live API.
"""

import argparse
import contextlib
import hashlib
import hmac
import json
import os
import re
import sys
import threading
from datetime import UTC, date, datetime
from pathlib import Path

from . import broker, trading

ALERT_LOG = trading.STATE_DIR / "tradingview_alerts.jsonl"
SYMBOL_RE = re.compile(r"^[A-Z0-9.\-]{1,10}$")
ACTIONS = {"buy": "BUY", "long": "BUY", "sell": "SELL", "exit": "SELL", "close": "SELL", "flat": "SELL"}
MAX_BODY = 4096
CLOSE_CHECK_SEC = 20


def secret() -> str:
    return os.environ.get("TA_TV_WEBHOOK_SECRET", "").strip()


def autotrade() -> bool:
    return os.environ.get("TA_TV_AUTOTRADE", "").strip().lower() == "true"


def max_age() -> float:
    try:
        return float(os.environ.get("TA_TV_MAX_AGE_SEC", 120))
    except ValueError:
        return 120.0


def status() -> dict:
    return {"enabled": bool(secret()), "autotrade": autotrade(), "max_age_sec": max_age(),
            "close_min_before": trading.limits()["CLOSE_ALERTS_MIN_BEFORE"]}


def _log(entry: dict):
    ALERT_LOG.parent.mkdir(parents=True, exist_ok=True)
    entry = {"ts": datetime.now().isoformat(timespec="seconds"), **entry}
    with ALERT_LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")


def recent(limit: int = 20) -> list[dict]:
    if not ALERT_LOG.exists():
        return []
    rows = []
    for line in ALERT_LOG.read_text(encoding="utf-8").splitlines()[-limit:]:
        with contextlib.suppress(ValueError):
            rows.append(json.loads(line))
    return rows[::-1]


def _symbol(raw) -> str | None:
    # TradingView's {{ticker}} is "NVDA"; "NASDAQ:NVDA" also works.
    sym = str(raw or "").strip().upper().split(":")[-1]
    return sym if SYMBOL_RE.match(sym) else None


def _parse_time(raw) -> datetime | None:
    try:
        dt = datetime.fromisoformat(str(raw).strip())
    except ValueError:
        return None
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt


def act(ticker: str, decision: str, alert_id: str) -> tuple[str, dict]:
    """Run the risk checks and, when TA_TV_AUTOTRADE is on and they all pass, place the order."""
    today = date.today().isoformat()
    # One at a time, so two copies of an alert can't both pass the "not already traded" check.
    with trading.ORDER_LOCK:
        try:
            plan = trading.plan(ticker, today, decision, alert_id=alert_id)
            if not autotrade():
                return "logged_only", {"allowed": plan["allowed"], "reason": plan.get("reason"),
                                       "qty": plan["qty"], "price": plan["price"],
                                       "note": "TA_TV_AUTOTRADE is off, so no order was placed"}
            if not plan["allowed"]:
                return "blocked", {"reason": plan.get("reason")}
            order = trading.execute(ticker, today, decision, alert_id=alert_id)["order"]
        except broker.BrokerError as exc:
            return "error", {"reason": str(exc)}
    return "submitted", {"order_id": order.get("id"), "side": order.get("side"), "qty": order.get("qty")}


def handle(raw: bytes) -> tuple[int, dict]:
    """Check one alert and, when TA_TV_AUTOTRADE is on and every risk check passes, place it.

    Returns (HTTP status, body). Every alert that gets past the secret is logged.
    """
    if not secret():
        return 503, {"error": "TradingView alerts are off: set TA_TV_WEBHOOK_SECRET in .env"}
    if len(raw) > MAX_BODY:
        return 413, {"error": "Alert too large"}
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return 400, {"error": "The alert message must be JSON"}
    if not isinstance(payload, dict):
        return 400, {"error": "The alert message must be a JSON object"}
    if not hmac.compare_digest(str(payload.get("secret", "")).encode(), secret().encode()):
        _log({"event": "rejected", "reason": "Wrong or missing secret"})
        return 401, {"error": "Wrong or missing secret"}

    ticker = _symbol(payload.get("ticker"))
    decision = ACTIONS.get(str(payload.get("action", "")).strip().lower())
    sent_at = payload.get("time")
    entry = {"ticker": ticker or str(payload.get("ticker"))[:20], "action": str(payload.get("action"))[:20],
             "decision": decision, "time": sent_at}

    def done(code: int, event: str, **extra) -> tuple[int, dict]:
        _log({"event": event, **entry, **extra})
        return code, {"result": event, **entry, **extra}

    if not ticker:
        return done(400, "invalid", reason="Missing or unreadable ticker")
    if not decision:
        return done(400, "invalid", reason='action must be "buy" or "sell"')

    if sent_at is not None:
        when = _parse_time(sent_at)
        if when is None:
            return done(400, "invalid", reason="time isn't a date and time TradingView sends ({{timenow}})")
        age = (datetime.now(UTC) - when).total_seconds()
        if age > max_age() or age < -60:
            return done(200, "stale", reason=f"Alert is {age:.0f}s old (limit {max_age():.0f}s)")

    alert_id = str(payload.get("id") or "").strip()[:80] or hashlib.sha256(
        f"{ticker}|{decision}|{sent_at or datetime.now(UTC).strftime('%Y-%m-%dT%H:%M')}".encode()).hexdigest()[:16]
    entry["alert_id"] = alert_id
    event, extra = act(ticker, decision, alert_id)
    return done(200, event, **extra)


def close_tick(last_error: str | None = None) -> str | None:
    """Sell alert positions if the close is near. Returns the error, logged once while it repeats."""
    try:
        with trading.ORDER_LOCK:
            sold = trading.close_alert_positions()
    except Exception as exc:  # whatever went wrong, keep trying until the close
        error = str(exc) or type(exc).__name__
        if error != last_error:
            _log({"event": "day_close_error", "reason": error})
            print(f"  could not sell before the close, retrying: {error}", flush=True)
        return error
    for row in sold:
        _log({"event": "day_close", **row})
        print(f"  sold {row['qty']:g} {row['ticker']} ({row['reason']})", flush=True)
    return None


def _close_loop(stop: threading.Event):
    error = None
    while not stop.wait(CLOSE_CHECK_SEC):
        error = close_tick(error)


# ---------- the listener: the only thing a tunnel should reach ----------

def create_app(price_watch: bool = False):
    from fastapi import FastAPI, Request
    from fastapi.concurrency import run_in_threadpool
    from fastapi.responses import JSONResponse

    app = FastAPI(title="TradingAgents TradingView listener", docs_url=None, redoc_url=None, openapi_url=None)

    @app.post("/tradingview")
    async def receive(request: Request):
        raw = await request.body()
        code, body = await run_in_threadpool(handle, raw)
        return JSONResponse(body, status_code=code)

    @app.get("/health")
    def health():
        return {"ok": True, "price_watch": price_watch, "notifies": price_watch, **status()}

    return app


def main():
    parser = argparse.ArgumentParser(description="Receive TradingView alerts and turn them into paper orders")
    parser.add_argument("--port", type=int, default=8001)
    args = parser.parse_args()

    root = Path(__file__).resolve().parent.parent
    os.chdir(root)  # the order and alert logs live under eval_results/, like the web UI's
    sys.path.insert(0, str(root))
    from dotenv import load_dotenv
    load_dotenv(root / ".env")

    import uvicorn

    s = status()
    print(f"TradingView listener on http://127.0.0.1:{args.port}/tradingview")
    print("  alerts:", "ON" if s["enabled"] else "OFF (set TA_TV_WEBHOOK_SECRET in .env)")
    print("  orders:", "placed on the Alpaca paper account" if s["autotrade"]
          else "not placed, alerts are only checked and logged (TA_TV_AUTOTRADE=true to place)")
    print("  same-day selling:", f"{s['close_min_before']:g} min before the close, while this is running"
          if s["close_min_before"] > 0 else "OFF, alert positions are held overnight")
    stop = threading.Event()
    threading.Thread(target=_close_loop, args=(stop,), daemon=True).start()
    from . import watcher
    print("  price watches:", ", ".join(f"{w['action']} {w['ticker']} at {w['price']:g}" for w in watcher.active())
          or "none yet, add them in the web UI")
    from . import push
    print("  phone notifications:", f"{len(push.devices())} device(s)")
    threading.Thread(target=watcher.loop, args=(stop,), daemon=True).start()
    try:
        uvicorn.run(create_app(price_watch=True), host="127.0.0.1", port=args.port, log_level="warning")
    finally:
        stop.set()


if __name__ == "__main__":
    main()
