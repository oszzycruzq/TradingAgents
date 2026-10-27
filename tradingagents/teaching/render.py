"""Rich terminal output for the teaching layer: highlighted reports, term lists, and the reveal."""

from rich import box
from rich.console import Group
from rich.markdown import Markdown
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from .glossary import GLOSSARY, detect_terms, highlight

REPORT_TITLES = {
    "market_report": "Market Analyst",
    "sentiment_report": "Social Sentiment Analyst",
    "news_report": "News Analyst",
    "fundamentals_report": "Fundamentals Analyst",
}
CALL_STYLE = {"BUY": "bold green", "HOLD": "bold yellow", "SELL": "bold red"}
STANCE_STYLE = {"SUPPORTS": "bold green", "CONTRADICTS": "bold red", "UNCLEAR": "dim"}


def terms_panel(term_keys, seen: set) -> Panel | None:
    """'Terms in this report': definitions for terms not yet explained this run. Updates `seen`."""
    new = [k for k in term_keys if k not in seen]
    repeat = [k for k in term_keys if k in seen]
    seen.update(new)
    if not new and not repeat:
        return None
    parts = []
    if new:
        table = Table(box=None, show_header=False, padding=(0, 1, 1, 0), expand=True)
        table.add_column(style="bold cyan", ratio=1, no_wrap=False)
        table.add_column(ratio=4)
        for key in new:
            term = GLOSSARY[key]
            table.add_row(term.name, Text.assemble(term.definition, "\n", ("Why it matters: ", "italic"), (term.why, "dim")))
        parts.append(table)
    if repeat:
        names = ", ".join(GLOSSARY[k].name for k in repeat)
        parts.append(Text(f"Also mentions (explained above): {names}", style="dim"))
    return Panel(Group(*parts), title="Terms in this report", title_align="left", border_style="cyan", padding=(0, 1))


def render_reports(console, final_state: dict, seen: set | None = None, include_decision=False) -> set:
    """Print each analyst report with glossary terms in bold, and its terms underneath."""
    seen = set() if seen is None else seen
    console.print(Panel("[bold]I. Analyst Team Reports[/bold]  [dim](bold words are explained under each report)[/dim]", border_style="cyan"))
    titles = dict(REPORT_TITLES)
    if include_decision:
        titles["final_trade_decision"] = "Portfolio Manager Decision"
    for key, title in titles.items():
        text = final_state.get(key)
        if not text:
            continue
        console.print(Panel(Markdown(highlight(text)), title=title, border_style="blue", padding=(1, 2)))
        panel = terms_panel(detect_terms(text), seen)
        if panel:
            console.print(panel)
    return seen


def _call(call):
    return Text(call or "UNCLEAR", style=CALL_STYLE.get(call, "dim"))


def render_comparison(console, ticker, trade_date, prediction, decision, result: dict):
    """The 'Your call vs. the desk' reveal."""
    calls = Table(box=box.SIMPLE_HEAD, expand=True)
    calls.add_column("", style="bold", width=10)
    calls.add_column("You", ratio=1)
    calls.add_column("The desk (agents)", ratio=1)
    calls.add_row("Call", _call(prediction.call), _call(decision))
    calls.add_row("Why", Text(prediction.reason), "See the Portfolio Manager decision above.")

    match = result.get("match")
    if match is True:
        verdict = Text("MATCH: you made the same call as the desk.", style="bold green")
    elif match is False:
        verdict = Text("NO MATCH: you and the desk made different calls.", style="bold red")
    else:
        verdict = Text("The desk's final decision was unclear, so there's nothing to match.", style="yellow")

    stances = Table(box=box.SIMPLE_HEAD, expand=True, title="Does each report back up your reasoning?", title_justify="left")
    stances.add_column("Report", style="bold", width=13)
    stances.add_column("Your reason", width=12)
    stances.add_column("Key point from the report", ratio=1)
    for row in result.get("reports", []):
        stances.add_row(row["analyst"].capitalize(), Text(row["stance"], style=STANCE_STYLE.get(row["stance"], "dim")), Text(row["key_point"]))

    parts = [calls, verdict, Text(""), stances]
    if result.get("error"):
        parts.append(Text(f"(The comparison call failed: {result['error']})", style="yellow"))
    parts.append(Panel(Text(result.get("tip", "")), title="What to look at next time", title_align="left", border_style="magenta"))
    console.print(Panel(Group(*parts), title=f"Your call vs. the desk: {ticker} on {trade_date}", border_style="bold magenta", padding=(1, 2)))
