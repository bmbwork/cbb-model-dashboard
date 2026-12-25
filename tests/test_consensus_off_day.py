from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock

import pandas as pd
import pytest

from cbb_dashboard import public_consensus as consensus

NOW = datetime(2026, 12, 25, 15, tzinfo=timezone.utc)
EMPTY = """<title>NCAAB Consensus Picks and Money Splits - December 25th, 2026</title>
<div class="module-body blank-slate"><h3>There are no games scheduled today. More soon.</h3></div>"""


def board(day):
    return pd.DataFrame([{"Game ID": "1", "Away Team": "Duke", "Home Team": "Florida",
                          "slate_date": day, "Start Time UTC": day+"T19:00:00Z"}])


def collect(monkeypatch, day, html):
    monkeypatch.setattr(consensus, "_active_board", lambda *_: board(day))
    monkeypatch.setattr(consensus, "fetch_consensus_html", lambda: html)
    client = MagicMock()
    query = client.table.return_value
    for method in ("insert", "select", "eq", "order", "range"):
        getattr(query, method).return_value = query
    query.execute.return_value = SimpleNamespace(data=[
        {"game_id": "1", "market_type": "moneyline", "side": "moneyline_" + side}
        for side in ("away", "home")
    ])
    return consensus.collect_public_consensus(client, now=NOW)


def test_dated_off_day_with_only_future_games_is_idle(monkeypatch):
    result = collect(monkeypatch, "2026-12-27", EMPTY)
    assert result["stored_rows"] == result["requested_games"] == 0
    assert result["diagnostics"]["reason"] == "source_confirmed_no_games_today"


@pytest.mark.parametrize("day,html", [
    ("2026-12-25", EMPTY),
    ("2026-12-27", EMPTY.replace("25th", "24th")),
    ("2026-12-27", EMPTY.replace("NCAAB", "NBA")),
    ("2026-12-27", EMPTY.replace("no games scheduled today", "loading problems")),
    ("2026-12-27", "<h3>There are no games scheduled today.</h3>"),
])
def test_unexpected_absence_still_fails(monkeypatch, day, html):
    with pytest.raises(RuntimeError, match="no validated split"):
        collect(monkeypatch, day, html)


def test_single_scheduled_match_can_publish_valid_pair(monkeypatch):
    html = """<div><img alt="Duke"><img alt="Florida">
      <p>% of Bets 48% 52% % of Money 60% 40%</p></div>"""
    result = collect(monkeypatch, "2026-12-25", html)
    assert result["matched_events"] == 1
    assert result["stored_rows"] == 2
