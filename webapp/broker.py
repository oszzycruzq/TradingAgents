"""Minimal Alpaca REST client. Paper trading only: the live endpoint is never used."""

import os
from datetime import datetime

import requests

PAPER_URL = "https://paper-api.alpaca.markets"
DATA_URL = "https://data.alpaca.markets"


class BrokerError(Exception):
    pass


def configured() -> bool:
    return bool(os.environ.get("ALPACA_API_KEY") and os.environ.get("ALPACA_SECRET_KEY"))


def _headers() -> dict:
    if not configured():
        raise BrokerError("ALPACA_API_KEY and ALPACA_SECRET_KEY are not set in .env")
    if os.environ.get("ALPACA_PAPER", "true").strip().lower() != "true":
        raise BrokerError("Only paper trading is supported. Set ALPACA_PAPER=true in .env")
    return {
        "APCA-API-KEY-ID": os.environ["ALPACA_API_KEY"].strip(),
        "APCA-API-SECRET-KEY": os.environ["ALPACA_SECRET_KEY"].strip(),
    }


def _request(method: str, url: str, **kwargs):
    try:
        res = requests.request(method, url, headers=_headers(), timeout=15, **kwargs)
    except requests.RequestException as exc:
        raise BrokerError(f"Can't reach Alpaca: {exc}") from exc
    if res.status_code == 204 or not res.content:
        return None
    try:
        body = res.json()
    except ValueError:
        body = {"message": res.text[:200]}
    if not res.ok:
        msg = body.get("message") if isinstance(body, dict) else str(body)
        raise BrokerError(f"Alpaca {res.status_code}: {msg}")
    return body


def _api(method: str, path: str, **kwargs):
    return _request(method, f"{PAPER_URL}/v2{path}", **kwargs)


def account() -> dict:
    return _api("GET", "/account")


def portfolio_history() -> dict:
    """Daily account value over the past year."""
    return _api("GET", "/account/portfolio/history", params={"period": "1A", "timeframe": "1D"}) or {}


def clock() -> dict:
    return _api("GET", "/clock")


def positions() -> list[dict]:
    return _api("GET", "/positions") or []


def position(symbol: str) -> dict | None:
    try:
        return _api("GET", f"/positions/{symbol}")
    except BrokerError as exc:
        if "404" in str(exc):
            return None
        raise


def orders(status: str = "all", after: str | None = None, limit: int = 50) -> list[dict]:
    params = {"status": status, "limit": limit, "direction": "desc", "nested": "false"}
    if after:
        params["after"] = after
    return _api("GET", "/orders", params=params) or []


def submit_order(order: dict) -> dict:
    return _api("POST", "/orders", json=order)


def cancel_order(order_id: str):
    return _api("DELETE", f"/orders/{order_id}")


def cancel_all_orders():
    return _api("DELETE", "/orders")


def close_position(symbol: str):
    return _api("DELETE", f"/positions/{symbol}")


def close_all_positions():
    return _api("DELETE", "/positions", params={"cancel_orders": "true"})


def latest_trades(symbols: list[str]) -> dict[str, tuple[float, datetime]]:
    """Last trade price and time per symbol from the free IEX feed, in one request."""
    body = _request("GET", f"{DATA_URL}/v2/stocks/trades/latest", params={"symbols": ",".join(symbols), "feed": "iex"})
    return {s: (float(t["p"]), datetime.fromisoformat(t["t"]))
            for s, t in ((body or {}).get("trades") or {}).items() if t and t.get("p") and t.get("t")}


def latest_price(symbol: str) -> float | None:
    """Last trade price from the free IEX feed."""
    try:
        body = _request("GET", f"{DATA_URL}/v2/stocks/{symbol}/trades/latest", params={"feed": "iex"})
    except BrokerError as exc:
        if "404" in str(exc) or "400" in str(exc):  # unknown symbol
            return None
        raise
    price = ((body or {}).get("trade") or {}).get("p")
    return float(price) if price else None
