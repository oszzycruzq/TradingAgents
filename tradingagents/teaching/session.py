"""The post-run reveal, shared by the CLI and the standalone runner."""

from .log import DEFAULT_LOG_PATH, log_prediction
from .predict import compare, desk_decision
from .render import render_comparison


def reveal(console, quick_llm, ticker, trade_date, prediction, signal, final_state, log_path=DEFAULT_LOG_PATH):
    """Compare (one quick-model call), print the comparison, and append to the prediction log."""
    decision = desk_decision(signal, final_state.get("final_trade_decision", ""))
    with console.status("Comparing your call with the desk..."):
        result = compare(quick_llm, ticker, trade_date, prediction, decision, final_state)
    render_comparison(console, ticker, trade_date, prediction, decision, result)
    entry = log_prediction(ticker, trade_date, prediction, decision, result, path=log_path)
    console.print(f"[dim]Saved to {log_path}[/dim]")
    return entry
