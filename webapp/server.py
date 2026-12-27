"""TradingAgents web UI server. Start with: python -m webapp"""

import asyncio
import json
import re
from datetime import date
from pathlib import Path

import requests
from fastapi import FastAPI, HTTPException
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from tradingagents.default_config import DEFAULT_CONFIG

from . import broker, lock, market, patterns, push, risk, scorecard, trading, tradingview, watcher
from .runs import (
    ANALYSTS,
    PRESETS,
    RunManager,
    _error_message,
    available_presets,
    list_history,
    load_history,
)

STATIC = Path(__file__).parent / "static"
TICKER_RE = re.compile(r"^[A-Z0-9.\-^=]{1,15}$")

app = FastAPI(title="TradingAgents")
app.add_middleware(lock.Lock)
app.mount("/static", StaticFiles(directory=STATIC), name="static")
runs = RunManager()


def _check(ticker: str, trade_date: str) -> tuple[str, str]:
    ticker = ticker.strip().upper()
    if not TICKER_RE.match(ticker):
        raise HTTPException(400, "Invalid ticker")
    try:
        parsed = date.fromisoformat(trade_date)
    except ValueError:
        raise HTTPException(400, "Date must be YYYY-MM-DD") from None
    if parsed > date.today():
        raise HTTPException(400, "Date can't be in the future")
    return ticker, trade_date


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


@app.get("/login")
def login_page():
    return FileResponse(STATIC / "login.html")


@app.get("/manifest.webmanifest")
def manifest():
    return FileResponse(STATIC / "manifest.webmanifest", media_type="application/manifest+json")


@app.get("/sw.js")
def service_worker():
    return FileResponse(STATIC / "sw.js", media_type="text/javascript")


@app.get("/api/config")
def config():
    return {"presets": available_presets(), "analysts": ANALYSTS, "pin": lock.status() == "on"}


@app.get("/api/quote")
async def quote(ticker: str, date: str):
    ticker, date = _check(ticker, date)
    data = await run_in_threadpool(market.get_quote, ticker, date)
    if not data:
        raise HTTPException(404, f"No price data for {ticker}")
    return data


@app.get("/api/indicators")
async def indicators(ticker: str, date: str):
    ticker, date = _check(ticker, date)
    return {"rows": await run_in_threadpool(market.get_indicators, ticker, date)}


@app.get("/api/news")
async def news(ticker: str, date: str, look_back: int = 7):
    ticker, date = _check(ticker, date)
    try:
        report = await run_in_threadpool(market.get_news_sentiment, ticker, date, max(1, min(look_back, 30)))
    except OSError as exc:
        raise HTTPException(503, str(exc)) from exc
    return report or {"articles": []}


class RunRequest(BaseModel):
    ticker: str
    date: str
    preset: str = "claude"
    debate_rounds: int = Field(1, ge=1, le=3)
    analysts: list[str] = Field(default_factory=lambda: list(ANALYSTS))


@app.post("/api/runs")
def start_run(req: RunRequest):
    ticker, trade_date = _check(req.ticker, req.date)
    if req.preset not in PRESETS:
        raise HTTPException(400, "Unknown model preset")
    preset = next(p for p in available_presets() if p["id"] == req.preset)
    if not preset["available"]:
        raise HTTPException(400, f"{preset['env']} is not set in .env")
    analysts = [a for a in ANALYSTS if a in req.analysts]
    if not analysts:
        raise HTTPException(400, "Pick at least one analyst")
    run = runs.start(ticker=ticker, trade_date=trade_date, preset=req.preset,
                     debate_rounds=req.debate_rounds, analysts=analysts)
    return {"id": run.id}


@app.get("/api/runs/{run_id}/events")
async def run_events(run_id: str):
    run = runs.get(run_id)
    if not run:
        raise HTTPException(404, "Run not found")

    async def stream():
        index = 0
        while True:
            events = run.events_since(index)
            for event in events:
                yield f"data: {json.dumps(event)}\n\n"
            index += len(events)
            if run.finished and not run.events_since(index):
                break
            if not events:
                yield ": keep-alive\n\n"
            await asyncio.sleep(0.5)

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache"})


@app.get("/api/history")
def history():
    return {"items": list_history()}


@app.get("/api/history/{ticker}/{trade_date}")
def history_item(ticker: str, trade_date: str):
    data = load_history(ticker, trade_date)
    if not data:
        raise HTTPException(404, "Saved run not found")
    return data


# ---------- strategies ----------

STRATEGY_ID_RE = re.compile(r"^[a-f0-9]{10}$")


class StrategyRequest(BaseModel):
    name: str = ""
    category: str = ""
    timeframe: str = ""
    summary: str = ""
    entry: list[str] = Field(default_factory=list)
    exit: list[str] = Field(default_factory=list)
    risk: list[str] = Field(default_factory=list)
    notes: str = ""


@app.get("/api/strategies")
def strategies_list():
    from tradingagents.teaching.strategies import (
        CATEGORIES,
        builtin_strategies,
        load_user_strategies,
    )
    try:
        mine = load_user_strategies()
    except (ValueError, OSError):
        mine, error = [], "Your saved strategies file couldn't be read. It will be set aside when you save a new one."
    else:
        error = None
    return {"builtin": builtin_strategies(), "mine": mine, "categories": CATEGORIES, "error": error}


def _strategy_save(req: StrategyRequest, strategy_id: str | None):
    from tradingagents.teaching.strategies import save_user_strategy
    try:
        return save_user_strategy(req.model_dump(), strategy_id)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except KeyError:
        raise HTTPException(404, "Strategy not found") from None


@app.post("/api/strategies")
def strategies_create(req: StrategyRequest):
    return _strategy_save(req, None)


@app.put("/api/strategies/{strategy_id}")
def strategies_update(strategy_id: str, req: StrategyRequest):
    if not STRATEGY_ID_RE.match(strategy_id):
        raise HTTPException(404, "Strategy not found")
    return _strategy_save(req, strategy_id)


@app.delete("/api/strategies/{strategy_id}")
def strategies_delete(strategy_id: str):
    from tradingagents.teaching.strategies import delete_user_strategy
    if not STRATEGY_ID_RE.match(strategy_id) or not delete_user_strategy(strategy_id):
        raise HTTPException(404, "Strategy not found")
    return {"deleted": strategy_id}


# ---------- patterns ----------

@app.get("/api/patterns")
def patterns_library():
    from tradingagents.teaching.patterns import pattern_library
    return pattern_library()


@app.get("/api/patterns/scan")
async def patterns_scan(ticker: str, date: str):
    ticker, date = _check(ticker, date)
    try:
        data = await run_in_threadpool(patterns.scan, ticker, date)
    except patterns.PricesUnavailable as exc:
        raise HTTPException(503, str(exc)) from exc
    if not data:
        raise HTTPException(404, f"Not enough price history for {ticker}. Check the ticker, or pick a later date.")
    return data


# ---------- scorecard ----------

@app.get("/api/scorecard")
async def scorecard_view():
    return await run_in_threadpool(scorecard.build)


# ---------- tutor chat ----------

class ChatMessage(BaseModel):
    role: str
    content: str = Field(max_length=20000)


class TutorRequest(BaseModel):
    preset: str = "claude"
    messages: list[ChatMessage] = Field(min_length=1, max_length=60)
    # What the student is looking at; sent by the page, used only as prompt context.
    context: dict = Field(default_factory=dict)


def _tutor_llm(preset_id: str):
    from tradingagents.llm_clients import create_tier_client

    p = PRESETS[preset_id]
    config = {
        **DEFAULT_CONFIG,
        "llm_provider": p["provider"], "backend_url": p["backend_url"],
        "deep_think_llm": p["deep"], "quick_think_llm": p["quick"],
        # Answers are short; the cap keeps a chat reply from running long.
        "max_tokens": 2000, "quick_think_provider": None, "quick_think_backend_url": None,
    }
    return create_tier_client(config, "quick").get_llm()


@app.post("/api/tutor")
def tutor(req: TutorRequest):
    from tradingagents.teaching.tutor import build_messages, stream_answer

    if req.preset not in PRESETS:
        raise HTTPException(400, "Unknown model preset")
    preset = next(p for p in available_presets() if p["id"] == req.preset)
    if not preset["available"]:
        raise HTTPException(400, f"{preset['env']} is not set in .env")
    history = [m.model_dump() for m in req.messages]
    try:
        build_messages(req.context, history)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    llm = _tutor_llm(req.preset)

    def answer():
        try:
            yield from stream_answer(llm, req.context, history)
        except Exception as exc:
            yield f"\n\n[The tutor hit an error: {_error_message(exc)}]"

    return StreamingResponse(answer(), media_type="text/plain; charset=utf-8",
                             headers={"Cache-Control": "no-cache"})


# ---------- paper trading ----------

def _broker_call(fn, *args):
    try:
        return fn(*args)
    except broker.BrokerError as exc:
        raise HTTPException(503, str(exc)) from exc


class TradeRequest(BaseModel):
    ticker: str
    date: str


def _saved_decision(req: TradeRequest) -> tuple[str, str, str | None, str | None]:
    """The decision and rating always come from the saved run on disk, never from the browser."""
    ticker, trade_date = _check(req.ticker, req.date)
    data = load_history(ticker, trade_date)
    if not data:
        raise HTTPException(404, "Run the analysis first: no saved run for this ticker and date")
    return ticker, trade_date, data["decision"], data.get("rating")


@app.get("/api/paper")
async def paper_summary():
    if not broker.configured():
        return {"configured": False}
    return {"configured": True, **await run_in_threadpool(_broker_call, trading.summary)}


@app.get("/api/paper/risk")
async def paper_risk():
    if not broker.configured():
        return {"configured": False}
    return {"configured": True, **await run_in_threadpool(_broker_call, risk.report)}


@app.post("/api/paper/plan")
async def paper_plan(req: TradeRequest):
    return await run_in_threadpool(_broker_call, trading.plan, *_saved_decision(req))


@app.post("/api/paper/execute")
async def paper_execute(req: TradeRequest):
    return await run_in_threadpool(_broker_call, trading.execute, *_saved_decision(req))


@app.post("/api/paper/kill")
async def paper_kill():
    return await run_in_threadpool(_broker_call, trading.kill_switch)


@app.post("/api/paper/resume")
def paper_resume():
    return trading.resume()


@app.get("/api/tradingview")
def tradingview_alerts():
    """Status and recent alerts. Alerts arrive at the separate listener: python -m webapp.tradingview"""
    return {**tradingview.status(), "alerts": tradingview.recent()}


class WatchRequest(BaseModel):
    ticker: str = Field(max_length=20)
    action: str = Field(max_length=10)
    price: float
    direction: str = Field("cross", max_length=10)


def _listener() -> dict:
    """What the running listener says about itself: it does the watching, with its own settings."""
    try:
        res = requests.get("http://127.0.0.1:8001/health", timeout=2)
        return res.json() if res.ok else {}
    except (requests.RequestException, ValueError):
        return {}


@app.get("/api/watches")
def watches_list():
    live = _listener()
    return {"running": bool(live.get("price_watch")), "autotrade": bool(live.get("autotrade")),
            "notifies": bool(live.get("notifies")), "watches": watcher.watches()[:20]}


@app.post("/api/watches")
def watches_add(req: WatchRequest):
    try:
        return _broker_call(watcher.add, req.ticker, req.action, req.price, req.direction)
    except watcher.WatchError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.delete("/api/watches/{watch_id}")
def watches_remove(watch_id: str):
    if not watcher.remove(watch_id):
        raise HTTPException(404, "That watch is already gone")
    return {"removed": watch_id}


class PushDevice(BaseModel):
    endpoint: str = Field(max_length=2000)


class PushKeys(BaseModel):
    p256dh: str = Field(max_length=200)
    auth: str = Field(max_length=100)


class PushSubscription(PushDevice):
    keys: PushKeys


@app.get("/api/push")
def push_key():
    return {"key": push.public_key()}


@app.post("/api/push")
def push_on(req: PushSubscription):
    try:
        push.add(req.endpoint, req.keys.p256dh, req.keys.auth)
    except push.PushError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"on": True}


@app.post("/api/push/off")
def push_off(req: PushDevice):
    push.remove(req.endpoint)
    return {"on": False}


@app.post("/api/push/test")
def push_test(req: PushDevice):
    if error := push.test(req.endpoint):
        raise HTTPException(502, error)
    return {"sent": True}
