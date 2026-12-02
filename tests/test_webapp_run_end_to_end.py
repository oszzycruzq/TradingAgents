"""The web UI's run path drives upstream's graph end to end: scripted models, no network.

Covers webapp/runs.py against upstream 0.7's API: create_run_state, stream_run
(parallel analysts), record_decision, the saved log it reads back, and the
decision paper trading would act on.
"""

from __future__ import annotations

import pytest

from tests.test_graph_end_to_end import TRADE_DATE, ScriptedModel, _Client, offline  # noqa: F401
from tradingagents.graph import trading_graph
from webapp import runs


@pytest.mark.unit
def test_a_webapp_run_streams_saves_and_reads_back_its_decision(tmp_path, monkeypatch, offline):  # noqa: F811
    model = ScriptedModel()
    monkeypatch.setattr(trading_graph, "create_tier_client", lambda config, tier, **k: _Client(model))
    monkeypatch.setattr(runs, "RESULTS_ROOT", tmp_path / "results")
    monkeypatch.setitem(runs.DEFAULT_CONFIG, "memory_log_path", str(tmp_path / "log.md"))
    monkeypatch.setitem(runs.DEFAULT_CONFIG, "data_cache_dir", str(tmp_path / "cache"))

    run = runs.Run("NVDA", TRADE_DATE, "claude-fast", 1, list(runs.ANALYSTS))
    run._run()

    events = run.events
    assert run.finished
    assert [e for e in events if e["type"] == "error"] == []
    done = events[-1]
    # ScriptedModel's Portfolio Manager rates Overweight: a BUY lean.
    assert (done["type"], done["decision"], done["rating"]) == ("done", "BUY", "Overweight")
    assert done["tool_calls"] > 0

    states = [e for e in events if e["type"] == "state"]
    last = states[-1]
    assert all(a["status"] == "done" for stage in last["stages"] for a in stage["agents"])
    for key in ("market", "social", "news", "fundamentals", "research_manager", "trader", "final"):
        assert last["reports"][key].strip(), key
    # Analysts run in parallel, so an early state shows more than one running at once.
    first_rows = states[0]["stages"][0]["agents"]
    assert sum(a["status"] == "running" for a in first_rows) > 1

    saved = runs.load_history("NVDA", TRADE_DATE)
    assert (saved["decision"], saved["rating"]) == ("BUY", "Overweight")
    assert runs.list_history() == [{"ticker": "NVDA", "date": TRADE_DATE}]
