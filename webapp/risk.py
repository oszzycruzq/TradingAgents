"""Risk numbers for the whole paper account: drawdown, volatility, correlation and stop-loss risk.

Read-only: it looks at the account and never places or changes an order. The stop figures come from
the stops that are really open at Alpaca, not from the STOP_LOSS_PCT setting, because a stop can
expire or be cancelled while the shares are still held.
"""

from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from . import broker, patterns, trading
from .trading import _f

DAYS = 252         # one trading year of daily moves
MIN_DAYS = 60      # fewer shared days than this says too little
DONE = {"filled", "canceled", "expired", "rejected", "replaced", "done_for_day"}


def drawdown(history: dict, equity_now: float) -> dict | None:
    """How far the account is below its highest daily value, and the worst such fall."""
    days = [(datetime.fromtimestamp(t, ZoneInfo("America/New_York")).date().isoformat(), float(v))
            for t, v in zip(history.get("timestamp") or [], history.get("equity") or [], strict=False)
            if v and v > 0]  # zero before the account was funded
    if equity_now > 0:
        days.append((date.today().isoformat(), equity_now))
    if not days:
        return None
    peak_day, peak = days[0]
    worst = {"pct": 0.0, "usd": 0.0, "from": None, "to": None}
    for day, value in days:
        if value > peak:
            peak_day, peak = day, value
        fall = (value / peak - 1) * 100
        if fall < worst["pct"]:
            worst = {"pct": round(fall, 2), "usd": round(value - peak, 2), "from": peak_day, "to": day}
    return {"now_pct": round((days[-1][1] / peak - 1) * 100, 2), "now_usd": round(days[-1][1] - peak, 2),
            "peak": round(peak, 2), "peak_date": peak_day, "since": days[0][0], "worst": worst}


def stop_risk(positions: list[dict], orders: list[dict]) -> dict:
    """What would be lost, from today's prices, if every open stop filled at its stop price."""
    rows = []
    for p in positions:
        qty, price = _f(p.get("qty")), _f(p.get("current_price"))
        side = "sell" if qty > 0 else "buy"
        stops = [o for o in orders if o.get("symbol") == p.get("symbol") and o.get("side") == side
                 and o.get("status") not in DONE and _f(o.get("stop_price")) > 0]
        # The stop nearest the price goes off first.
        stops.sort(key=lambda o: abs(price - _f(o["stop_price"])))
        left, loss, used = abs(qty), 0.0, []
        for o in stops:
            n = min(left, _f(o.get("qty")) - _f(o.get("filled_qty")))
            if n <= 0:
                continue
            loss += max(0.0, (price - _f(o["stop_price"])) * (1 if qty > 0 else -1)) * n
            left -= n
            used.append(o)
        rows.append({"symbol": p.get("symbol"), "qty": qty, "price": price,
                     "stops": sorted({_f(o["stop_price"]) for o in used}),
                     "loss": round(loss, 2) if used else None,
                     "unprotected_qty": round(left, 6), "unprotected_value": round(left * price, 2),
                     "expires_today": any(o.get("time_in_force") == "day" for o in used)})
    return {"rows": rows, "total": round(sum(r["loss"] or 0 for r in rows), 2),
            "unprotected_value": round(sum(r["unprotected_value"] for r in rows), 2)}


def moves(values: dict[str, float], closes: dict[str, pd.Series]) -> dict | None:
    """Volatility and correlation of today's holdings, from the past year of daily moves.

    ``values`` is each holding's market value, negative for a short. Only days on which every
    holding traded are used, so the same days are compared.
    """
    names = [s for s in values if s in closes]
    if not names:
        return None
    changes = pd.DataFrame({s: closes[s] for s in names}).dropna().pct_change().dropna().tail(DAYS)
    if len(changes) < MIN_DAYS:
        return None
    held = np.array([values[s] for s in names])
    daily = changes.to_numpy() @ held  # dollars gained or lost by today's holdings on each past day
    gross = float(np.abs(held).sum())
    normal = float(daily.std(ddof=1))
    share = np.atleast_2d(np.cov(changes.to_numpy(), rowvar=False)) @ held * held
    total = float(share.sum())
    corr = changes.corr()
    pairs = [(a, b, float(corr.loc[a, b])) for i, a in enumerate(names) for b in names[i + 1:]
             if np.isfinite(corr.loc[a, b])]
    top = max(pairs, key=lambda x: x[2], default=None)
    return {
        "days": len(changes), "symbols": names,
        "normal_day_usd": round(normal, 2), "yearly_pct": round(normal / gross * np.sqrt(252) * 100, 1),
        "bad_day_usd": round(max(0.0, -float(np.quantile(daily, 0.05))), 2),
        "worst_day_usd": round(max(0.0, -float(daily.min())), 2),
        "holdings": [{"symbol": s, "yearly_pct": round(float(changes[s].std(ddof=1)) * np.sqrt(252) * 100, 1),
                      "weight_pct": round(abs(v) / gross * 100, 1),
                      "risk_pct": round(float(r) / total * 100, 1) if total > 0 else None}
                     for s, v, r in zip(names, held, share, strict=True)],
        "correlation": [[round(float(v), 2) if np.isfinite(v) else None for v in row] for row in corr.to_numpy()],
        "average_correlation": round(float(np.mean([c for *_, c in pairs])), 2) if pairs else None,
        "closest_pair": {"a": top[0], "b": top[1], "value": round(top[2], 2)} if top else None,
    }


def _closes(symbol: str) -> pd.Series | None:
    try:
        # Alpaca writes share classes as BRK.B, Yahoo as BRK-B.
        df = patterns.daily_bars(symbol.replace(".", "-"), date.today().isoformat())
    except patterns.PricesUnavailable:
        return None
    return None if df.empty else df.set_index("Date")["Close"]


def _live_orders() -> list[dict]:
    """Open orders, including the stop half of a bracket, which Alpaca can leave out as "held"."""
    found = {o.get("id"): o for status in ("open", "all") for o in broker.orders(status=status, limit=500)}
    return [o for o in found.values() if o.get("status") not in DONE]


def report() -> dict:
    acct, positions = broker.account(), broker.positions()
    try:
        fall = drawdown(broker.portfolio_history(), _f(acct.get("equity")))
    except broker.BrokerError:
        fall = None
    stocks = [p["symbol"] for p in positions if p.get("asset_class", "us_equity") == "us_equity"]
    with ThreadPoolExecutor(max_workers=4) as pool:
        closes = {s: c for s, c in zip(stocks, pool.map(_closes, stocks), strict=True) if c is not None}
    # A stock with a short history would shrink the shared days for all the others, so leave it out.
    closes = {s: c for s, c in closes.items() if len(c) > MIN_DAYS}
    values = {p["symbol"]: _f(p.get("market_value")) for p in positions}
    return {
        "equity": _f(acct.get("equity")), "invested": round(sum(abs(v) for v in values.values()), 2),
        "positions": len(positions), "drawdown": fall,
        "stops": stop_risk(positions, _live_orders() if positions else []),
        "moves": moves(values, closes), "left_out": [s for s in values if s not in closes],
        "daily_loss_limit": trading.limits()["DAILY_LOSS_LIMIT_USD"],
    }
