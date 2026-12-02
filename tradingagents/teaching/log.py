"""Local JSON log of student predictions, for testing the teaching layer with students."""

import json
import os
from datetime import datetime
from pathlib import Path

DEFAULT_LOG_PATH = Path("teaching_logs") / "predictions.json"


def load_predictions(path=DEFAULT_LOG_PATH) -> list[dict]:
    path = Path(path)
    if not path.exists():
        return []
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def log_prediction(ticker, trade_date, prediction, decision, comparison=None, path=DEFAULT_LOG_PATH) -> dict:
    """Append one entry to the JSON log and return it. `match` is True/False, or None if the desk was unclear."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        entries = load_predictions(path)
    except (json.JSONDecodeError, OSError):
        # Never overwrite student data we can't read: set it aside and start a fresh file.
        path.replace(path.with_name(f"{path.stem}.corrupt-{datetime.now():%Y%m%d-%H%M%S}.json"))
        entries = []

    entry = {
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "ticker": ticker,
        "date": str(trade_date),
        "student_call": prediction.call,
        "student_reason": prediction.reason,
        "agent_decision": decision,
        "match": None if decision is None else prediction.call == decision,
    }
    if comparison:
        entry["report_stances"] = {r["analyst"]: r["stance"] for r in comparison.get("reports", [])}
        entry["tip"] = comparison.get("tip")
    entries.append(entry)

    tmp = path.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(entries, f, indent=2, ensure_ascii=False)
    os.replace(tmp, path)
    return entry
