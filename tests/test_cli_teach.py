"""`tradingagents --teach` turns on the fork's teaching mode; a plain run is unchanged."""

from typer.testing import CliRunner

import cli.main as m


def test_teach_flag_reaches_run_analysis(monkeypatch):
    calls = []
    monkeypatch.setattr(m, "run_analysis", lambda **kw: calls.append(kw))
    assert CliRunner().invoke(m.app, ["--teach"]).exit_code == 0
    assert calls[0]["teach"] is True


def test_plain_run_does_not_pass_teach(monkeypatch):
    calls = []
    monkeypatch.setattr(m, "run_analysis", lambda **kw: calls.append(kw))
    assert CliRunner().invoke(m.app, []).exit_code == 0
    assert "teach" not in calls[0]
