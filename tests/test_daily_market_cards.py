from types import SimpleNamespace

import pandas as pd
import pytest

from cbb_dashboard.board_filters import spread_move_for_pick
from cbb_dashboard.board_record_summary import daily_ml_record
from cbb_dashboard.intelligence import best_odds_html
from cbb_dashboard.market import snapshots_frame, summarize_game_market
from cbb_dashboard.owlsinsight_odds_provider import OwlsInsightOddsProvider, OwlsInsightOddsConfig
from cbb_dashboard.owlsinsight_provider import OwlsInsightSplitsProvider, OwlsInsightConfig
from cbb_dashboard.spread_display import result_banner
from cbb_dashboard.storage import SupabaseSlateStore


def test_daily_record_before_top_25_excludes_missing_grades():
    board = pd.DataFrame({
        "_grade_eligible": [True]*28 + [False],
        "_ml_correct": [True]*25 + [False, False, None, True],
        "_primary_eligible": [True]*24 + [False, True, True, True, False],
    })
    assert daily_ml_record(board) == "Daily model ML 25-2 · 27/29 graded · Primary evaluation 24-2"
    assert not daily_ml_record(board.tail(1))


def test_different_books_cannot_generate_a_spread_move():
    row = pd.Series({"Model Pick": "A", "Home Team": "A", "Away Team": "B",
                     "_best_open_spread_home_book_title": "FanDuel", "_best_open_spread_home_line": -2,
                     "_best_current_spread_home_book_title": "DraftKings", "_best_current_spread_home_line": -5})
    assert pd.isna(spread_move_for_pick(row))
    assert "Market movement not available" in best_odds_html(row)


def test_ml_loss_stays_a_loss_even_when_team_covers():
    row = {"Home Team": "UConn", "Away Team": "Illinois", "Model Pick": "Illinois",
           "Taken Home Spread": -10, "_grade_eligible": True, "_final_home": 71, "_final_away": 62}
    html = result_banner(row)
    assert 'class="result-mark">L<' in html and "MODEL ML L · Illinois" in html
    assert "FINAL · Illinois 62 · UConn 71" in html and "SPREAD <strong>W" in html
    assert not result_banner(dict(row, **{"Model Pick": "Unknown"}))


@pytest.mark.parametrize("away,home,event_away,event_home", [
    ("Cal State Bakersfield", "Loyola Marymount", "Bakersfield", "LMU"),
    ("UNC Greensboro", "East Tennessee State", "UNC Greensboro", "ETSU"),
    ("Tarleton State", "Florida Gulf Coast", "Tarleton St", "FGCU"),
])
def test_both_market_feeds_match_aliases_with_same_sides(away, home, event_away, event_home):
    start = "2026-12-19T20:00:00Z"
    board = pd.DataFrame([{"Away Team": away, "Home Team": home, "Start Time UTC": start}])
    event = {"event_id": "123", "away_team": event_away, "home_team": event_home, "commence_time": start}
    for provider in (OwlsInsightOddsProvider(OwlsInsightOddsConfig("test")), OwlsInsightSplitsProvider(OwlsInsightConfig("test"))):
        hit, = provider.map_board_games(board, [event])
        assert hit["match_score"] == 1 and not hit["swapped"]


def test_projected_prices_keep_valid_same_book_history_and_private_fields_out():
    day = "2026-12-19"
    base = {"game_id": "1", "provider": "owls_insight_odds", "market_type": "spread",
            "source_label": "Owls Insight · DraftKings", "snapshot_role": "observed"}
    prices = [
        dict(base, source_label="Owls Insight · FanDuel", snapshot_time_utc=day+"T14:00:00Z", home_line=-9),
        dict(base, snapshot_time_utc=day+"T15:00:00.123Z", home_line=-3),
        dict(base, snapshot_time_utc=day+"T16:00:00Z", home_line=-5),
        dict(base, snapshot_time_utc=day+"T17:00:00Z", home_line=-7),
    ]
    split = dict(base, snapshot_role="decision", home_line=-4, sharp_gap_pts=12,
                 home_money_pct=44, away_money_pct=56, snapshot_time_utc=day+"T16:30:00Z")
    payload = {"selection": day, "pairedMarkets": prices, "splits": [split]}
    store = object.__new__(SupabaseSlateStore)
    store._admin_client = lambda: SimpleNamespace(rpc=lambda *a: SimpleNamespace(execute=lambda: SimpleNamespace(data=payload)))
    quotes, splits = store.card_market_context(day)
    assert splits[0]["snapshot_role"] == "observed" and "sharp_gap_pts" not in splits[0] and "home_line" not in splits[0]
    board = pd.Series({"Game ID": "1", "Start Time UTC": day+"T17:00:00Z", "Home Team":"A", "Away Team":"B", "Model Pick":"B"})
    state = summarize_game_market(board, snapshots_frame(quotes + splits))
    assert state.opening_home_spread == -3 and state.current_home_spread == -5
    assert state.home_money_pct == 44
    card = pd.Series({**board, "_market_source_label":state.source_label, "_market_first_spread_utc":state.first_spread_utc,
                      "_market_latest_snapshot_utc":state.latest_snapshot_utc,"_market_current_home_spread":state.current_home_spread,
                      "_market_opening_home_spread":state.opening_home_spread})
    assert spread_move_for_pick(card) == 2
    assert "First tracked +3.0 · Current +5.0 · Owls Insight · DraftKings" in best_odds_html(card)
    card["_market_first_spread_utc"] = state.latest_snapshot_utc
    assert pd.isna(spread_move_for_pick(card))


def test_newer_tickets_only_book_does_not_displace_handle_pair(board_df):
    from cbb_dashboard.data import normalize_board
    from cbb_dashboard.market import attach_market_to_board
    board, _ = normalize_board(board_df.head(1))
    base = {"slate_date":"2026-01-10","game_id":"101","provider":"owls","market_type":"spread"}
    split_rows = [
        dict(base, source_label="DraftKings", home_money_pct=70, away_money_pct=30, home_ticket_pct=42,
             away_ticket_pct=58, snapshot_time_utc="2026-01-10T12:00:00Z"),
        dict(base, source_label="BetMGM", home_ticket_pct=10, away_ticket_pct=90, snapshot_time_utc="2026-01-10T13:00:00Z"),
    ]
    card = attach_market_to_board(board, snapshots_frame(split_rows)).iloc[0]
    assert card["_market_spread_split_source_label"] == "DraftKings"
    assert card["_market_home_money_pct"] == 70 and card["_market_away_ticket_pct"] == 58
