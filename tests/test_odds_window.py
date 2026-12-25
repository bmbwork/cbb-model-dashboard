from types import SimpleNamespace
from unittest.mock import MagicMock

import pandas as pd
import pytest

from scripts.archive_owls_best_odds import current_window, due_close_keys, finalize_missed_closes

NOW = pd.Timestamp("2026-12-14T22:00:00Z")


def archive_row(index, *, key=None, market="spread", role="observed",
                start="2026-12-14T22:15:00Z", captured="2026-12-07T22:00:00Z"):
    return dict(id=str(index), archive_event_key=key or str(index), market_type=market,
                snapshot_role=role, commence_time_utc=start, captured_at_utc=captured)


def reader(*pages):
    client = MagicMock()
    query = client.table.return_value
    for method in ("select", "order", "range", "gte", "lte", "in_"):
        getattr(query, method).return_value = query
    query.execute.side_effect = [SimpleNamespace(data=page) for page in pages]
    return client, query


def test_close_guard_pages_small_fields_by_tip_not_capture_time():
    client, query = reader([archive_row(i) for i in range(500)], [archive_row(500)])
    rows = current_window(client, NOW)
    assert [row["id"] for row in rows] == [str(i) for i in range(501)]
    assert len(due_close_keys(rows, NOW)) == 501
    client.rpc.assert_not_called()
    assert "book_quotes" not in query.select.call_args.args[0]
    query.gte.assert_called_with("commence_time_utc", "2026-12-13T22:00:00+00:00")
    query.lte.assert_called_with("commence_time_utc", "2026-12-14T22:25:00+00:00")
    query.range.assert_called_with(500, 999)
    query.in_.assert_not_called()


def test_missed_close_hydrates_only_last_pregame_observation_even_when_days_old():
    game = dict(key="game", start="2026-12-14T21:00:00Z")
    latest = archive_row(2, captured="2026-12-10T22:00:00Z", **game)
    client, query = reader([
        latest, archive_row(1, **game),
        archive_row(3, captured="2026-12-14T21:01:00Z", **game),
        archive_row(4, market="moneyline", role="close", **game),
        archive_row(5, market="moneyline", captured="2026-12-14T20:59:00Z", **game),
    ], [{**latest, "best_home_line": -5.5, "book_quotes": [{"book": "draftkings"}]}])
    rows = current_window(client, NOW)
    query.in_.assert_called_once_with("id", ["2"])
    missed = finalize_missed_closes(rows, NOW)
    assert len(missed) == 1
    assert missed[0]["captured_at_utc"] == latest["captured_at_utc"]
    assert missed[0]["best_home_line"] == -5.5
    assert missed[0]["book_quotes"] == [{"book":"draftkings"}]
    assert missed[0]["capture_trigger"] == "finalize_last_pregame"


def test_missed_close_requires_full_source_row():
    client, _ = reader([archive_row(1, start="2026-12-14T21:00:00Z")], [])
    with pytest.raises(RuntimeError, match="source rows changed"):
        current_window(client, NOW)
