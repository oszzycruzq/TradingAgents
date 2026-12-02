"""Run one analysis in teaching mode without the interactive CLI menus.

    python -m tradingagents.teaching AAPL 2026-10-20
    python -m tradingagents.teaching AAPL 2026-10-20 --call BUY --reason "iPhone sales look strong"
"""

import argparse
import datetime

from dotenv import load_dotenv
from rich.console import Console

from tradingagents.default_config import DEFAULT_CONFIG

from .log import DEFAULT_LOG_PATH
from .predict import Prediction, ask_prediction, parse_call
from .render import render_reports
from .session import reveal

PRESETS = {
    "claude-fast": ("anthropic", "https://api.anthropic.com/", "claude-sonnet-5-5", "claude-haiku-5-5"),
    "claude": ("anthropic", "https://api.anthropic.com/", "claude-opus-5-5", "claude-sonnet-5-5"),
    "openai": ("openai", "https://api.openai.com/v1", "o4-mini", "gpt-4o-mini"),
}


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m tradingagents.teaching", description=__doc__.splitlines()[0])
    parser.add_argument("ticker")
    parser.add_argument("date", nargs="?", default=datetime.date.today().isoformat(), help="YYYY-MM-DD (default: today)")
    parser.add_argument("--preset", choices=PRESETS, default="claude-fast", help="models to use (default: claude-fast, the cheapest)")
    parser.add_argument("--rounds", type=int, default=1, help="debate rounds and risk rounds (default: 1)")
    parser.add_argument("--analysts", default="market,social,news,fundamentals")
    parser.add_argument("--call", help="BUY, HOLD or SELL; skips the question")
    parser.add_argument("--reason", help="one sentence; skips the question")
    parser.add_argument("--log", default=str(DEFAULT_LOG_PATH), help=f"prediction log (default: {DEFAULT_LOG_PATH})")
    args = parser.parse_args(argv)

    load_dotenv()
    console = Console()
    ticker = args.ticker.upper()

    if args.call and args.reason:
        call = parse_call(args.call)
        if not call:
            parser.error("--call must be BUY, HOLD or SELL")
        prediction = Prediction(call, args.reason.strip())
    else:
        prediction = ask_prediction(ticker, input_fn=console.input, print_fn=console.print)
    console.print(f"Locked in: [bold]{prediction.call}[/bold], because {prediction.reason}\n")

    provider, url, deep, quick = PRESETS[args.preset]
    config = DEFAULT_CONFIG.copy()
    config.update({
        "llm_provider": provider, "backend_url": url, "deep_think_llm": deep, "quick_think_llm": quick,
        "max_debate_rounds": args.rounds, "max_risk_discuss_rounds": args.rounds, "teaching_mode": True,
    })

    from tradingagents.graph.trading_graph import TradingAgentsGraph  # slow import, after the questions

    graph = TradingAgentsGraph([a.strip() for a in args.analysts.split(",")], config=config)
    with console.status(f"The agents are analyzing {ticker} on {args.date} (about 5 minutes)..."):
        final_state, signal = graph.propagate(ticker, args.date)

    render_reports(console, final_state, include_decision=True)
    console.print()
    reveal(console, graph.quick_thinking_llm, ticker, args.date, prediction, signal, final_state, log_path=args.log)


if __name__ == "__main__":
    main()
