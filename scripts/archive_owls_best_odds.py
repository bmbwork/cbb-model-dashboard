#!/usr/bin/env python3
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from typing import Any

import pandas as pd

from cbb_dashboard.best_odds_archive import archive_event_key, extract_best_odds_records
from cbb_dashboard.recovery import PipelineRun, AlreadyRunning, verified_upsert, retry_transport
from cbb_dashboard.owlsinsight_odds_provider import (
    DEFAULT_BOOKS,
    OwlsInsightOddsConfig,
    OwlsInsightOddsProvider,
)

TABLE = "cbb_owls_best_odds_archive"
CARD_VIEW = "cbb_owls_best_odds_card_state"
CLOSE_WINDOW_MINUTES = int(os.getenv("CBB_CLOSE_WINDOW_MINUTES", "25"))
LOOKAHEAD_DAYS = int(os.getenv("CBB_ARCHIVE_LOOKAHEAD_DAYS", "45"))


def required_env(name: str, *alternates: str) -> str:
    for key in (name, *alternates):
        value = str(os.getenv(key, "") or "").strip()
        if value:
            return value
    raise RuntimeError(f"Required environment variable is missing: {name}")


def rows(response: Any) -> list[dict[str, Any]]:
    data = getattr(response, "data", None)
    return [dict(x) for x in (data or [])]


def now_utc() -> pd.Timestamp:
    return pd.Timestamp(datetime.now(timezone.utc))


def current_window(client: Any, now: pd.Timestamp) -> list[dict[str, Any]]:
    # The old view ranked the entire archive before applying the time filter.
    # The RPC narrows event keys before ranking, retaining original opens.
    params = {"window_time": now.isoformat(), "days_ahead": LOOKAHEAD_DAYS}
    result = []
    page_size = 250
    while True:
        def page():
            return (client.rpc("cbb_odds_window_v114", params)
                    .order("captured_at_utc").order("id").order("snapshot_role")
                    .range(len(result), len(result) + page_size - 1).execute())
        batch = rows(retry_transport(page))
        result.extend(batch)
        if len(batch) < page_size:
            return result
        if len(result) >= 50000:
            raise RuntimeError("CBB odds window exceeded safe paging bound")


def event_state(existing: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    state: dict[str, dict[str, Any]] = {}
    for row in existing:
        key = str(row.get("archive_event_key") or "")
        if not key:
            continue
        item = state.setdefault(key, {"roles": set(), "market_roles": {}, "rows": []})
        role = str(row.get("snapshot_role") or "").lower()
        market = str(row.get("market_type") or "").lower()
        item["roles"].add(role)
        if market:
            item["market_roles"].setdefault(market, set()).add(role)
        item["rows"].append(row)
    return state


def due_close_keys(existing: list[dict[str, Any]], now: pd.Timestamp) -> set[str]:
    state = event_state(existing)
    due: set[str] = set()
    for key, item in state.items():
        market_roles = item.get("market_roles", {})
        tracked_markets = {m for m in ("spread", "moneyline") if m in market_roles}
        if tracked_markets and all("close" in market_roles.get(m, set()) for m in tracked_markets):
            continue
        first = item["rows"][0]
        start = pd.to_datetime(first.get("commence_time_utc"), utc=True, errors="coerce")
        if pd.isna(start):
            continue
        mins = (start - now).total_seconds() / 60.0
        if 0 <= mins <= CLOSE_WINDOW_MINUTES:
            due.add(key)
    return due


def finalize_missed_closes(existing: list[dict[str, Any]], now: pd.Timestamp) -> list[dict[str, Any]]:
    """If a scheduler run was missed, preserve the last known pregame quote as tracked close."""
    state = event_state(existing)
    inserts: list[dict[str, Any]] = []
    for key, item in state.items():
        event_rows = item["rows"]
        market_roles = item.get("market_roles", {})
        start = pd.to_datetime(event_rows[0].get("commence_time_utc"), utc=True, errors="coerce")
        if pd.isna(start) or start > now:
            continue
        for market in ("spread", "moneyline"):
            if "close" in market_roles.get(market, set()):
                continue
            candidates = [
                r for r in event_rows
                if str(r.get("market_type") or "").lower() == market
                and str(r.get("snapshot_role") or "").lower() != "close"
            ]
            if not candidates:
                continue
            candidates.sort(key=lambda r: pd.to_datetime(r.get("captured_at_utc"), utc=True, errors="coerce"))
            row = dict(candidates[-1])
            for key_to_drop in ("id", "created_at"):
                row.pop(key_to_drop, None)
            row["snapshot_role"] = "close"
            row["capture_trigger"] = "finalize_last_pregame"
            payload = {
                "archive_event_key": row.get("archive_event_key"),
                "market_type": row.get("market_type"),
                "captured_at_utc": row.get("captured_at_utc"),
                "snapshot_role": "close",
                "best_home_line": row.get("best_home_line"),
                "best_home_price": row.get("best_home_price"),
                "best_home_book_key": row.get("best_home_book_key"),
                "best_away_line": row.get("best_away_line"),
                "best_away_price": row.get("best_away_price"),
                "best_away_book_key": row.get("best_away_book_key"),
            }
            row["raw_snapshot_hash"] = hashlib.sha256(
                json.dumps(payload, sort_keys=True, default=str).encode("utf-8")
            ).hexdigest()
            inserts.append(row)
    return inserts


def upsert(client: Any, records: list[dict[str, Any]]) -> int:
    return verified_upsert(client,TABLE,records)


def provider_event_key(event: dict[str, Any]) -> str:
    return archive_event_key(event.get("home_team"), event.get("away_team"), event.get("commence_time"))




def persist_published_board_market_snapshots(
    client: Any,
    provider: OwlsInsightOddsProvider,
    events: list[dict[str, Any]],
    now: pd.Timestamp,
    provider_timestamp: str,
) -> dict[str, int]:
    """Store paired, future-only Owls observations for the Streamlit market terminal.

    Mobile reads the independent best-odds archive. Reuse the SAME provider
    response for both destinations, rather than making a second paid API call.
    Never infer a true opener, decision or closing snapshot from a poll.
    """
    from cbb_dashboard.data import normalize_board
    from cbb_dashboard.market import market_records
    from cbb_dashboard.storage import MARKET_SNAPSHOT_PRIVATE_FIELDS

    today = now.tz_convert("America/Chicago").date()
    end = today + timedelta(days=14)
    response = (
        client.table("cbb_slates")
        .select("slate_date,board_json")
        .gte("slate_date", today.isoformat())
        .lte("slate_date", end.isoformat())
        .order("slate_date")
        .limit(15)
        .execute()
    )
    board_games = 0
    matched_games = 0
    snapshot_records: list[dict[str, Any]] = []

    for published in rows(response):
        source = pd.DataFrame(published.get("board_json") or [])
        if source.empty:
            continue
        board, _ = normalize_board(source)
        starts = pd.to_datetime(board.get("Start Time UTC"), utc=True, errors="coerce")
        eligible = board.loc[starts.notna() & (starts > now + pd.Timedelta(minutes=5))].copy()
        board_games += len(eligible)
        if eligible.empty:
            continue

        mapped = provider.map_board_games(eligible, events)
        matched_games += len(mapped)
        for match in mapped:
            game_start = pd.to_datetime(
                match["board_row"].get("Start Time UTC"), utc=True, errors="coerce"
            )
            if pd.isna(game_start) or game_start <= now + pd.Timedelta(minutes=5):
                continue
            parsed, _ = provider.parse_event(
                match["event"],
                match["board_row"],
                swapped=bool(match["swapped"]),
                snapshot_role="observed",
                response_timestamp=provider_timestamp,
            )
            if parsed.empty:
                continue
            quote_times = pd.to_datetime(
                parsed["Snapshot Time UTC"], utc=True, errors="coerce"
            )
            # A provider update timestamp must predate tipoff and cannot lie in
            # the future relative to actual collection time.
            valid = (
                quote_times.notna()
                & (quote_times < game_start)
                & (quote_times <= now + pd.Timedelta(minutes=2))
            )
            if valid.any():
                raw_rows = market_records(parsed.loc[valid].copy(), "cbb-scheduled-owls-observed")
                snapshot_records.extend(
                    {k: v for k, v in record.items() if k not in MARKET_SNAPSHOT_PRIVATE_FIELDS}
                    for record in raw_rows
                )

    # Existing Supabase market publisher may exceed transport frame limits on
    # large slates. Keep individual batches small and idempotent by raw hash.
    stored = verified_upsert(client,"cbb_market_snapshots",snapshot_records)
    return {
        "future_board_games": board_games,
        "matched_board_games": matched_games,
        "snapshot_rows": len(snapshot_records),
        "rows_written": stored,
    }

def main() -> int:
    parser = argparse.ArgumentParser(description="Archive best available Owls NCAAB ML/spread prices.")
    parser.add_argument("--mode", choices=("hourly", "close"), default="hourly")
    args = parser.parse_args()

    api_key = required_env("OWLS_INSIGHT_API_KEY")
    supabase_url = required_env("SUPABASE_URL")
    supabase_key = required_env("SUPABASE_SECRET_KEY", "SUPABASE_SERVICE_ROLE_KEY")
    books = str(os.getenv("OWLS_INSIGHT_ODDS_BOOKS", DEFAULT_BOOKS) or DEFAULT_BOOKS)

    from supabase import create_client

    client = create_client(supabase_url, supabase_key)
    with PipelineRun(client,"odds") as execution:
        now = now_utc()
        existing = current_window(client, now)

        missed = finalize_missed_closes(existing, now)
        missed_count = upsert(client, missed)
        if missed_count:
            print(f"Finalized {missed_count} missed close row(s) using the last stored pregame snapshot.")
            existing = current_window(client, now)

        wanted_keys: set[str] | None = None
        if args.mode == "close":
            wanted_keys = due_close_keys(existing, now)
            if not wanted_keys:
                print("No games need a near-tip close capture. Owls API call skipped.")
                return 0

        provider = OwlsInsightOddsProvider(OwlsInsightOddsConfig(api_key=api_key, books=books))
        payload = provider.current_odds()
        meta = payload.get("meta", {}) if isinstance(payload, dict) and isinstance(payload.get("meta"), dict) else {}
        freshness = meta.get("freshness") if isinstance(meta.get("freshness"), dict) else {}
        if freshness.get("stale") is True:
            raise RuntimeError("Owls odds feed reports stale data; current market sync blocked.")
        events = provider._coalesce_events(payload)
        state = event_state(existing)
        response_timestamp = meta.get("timestamp")

        inserts: list[dict[str, Any]] = []
        event_count = 0
        for event in events:
            start = pd.to_datetime(event.get("commence_time"), utc=True, errors="coerce")
            if pd.isna(start) or start <= now or start > now + pd.Timedelta(days=LOOKAHEAD_DAYS):
                continue
            key = provider_event_key(event)
            if wanted_keys is not None and key not in wanted_keys:
                continue
            market_roles = state.get(key, {}).get("market_roles", {})
            initial_role = "observed"  # First tracked != verified sportsbook opening line.
            event_rows = extract_best_odds_records(
                event,
                captured_at=now,
                response_timestamp=response_timestamp,
                snapshot_role=initial_role,
                capture_trigger="scheduled_hourly" if args.mode == "hourly" else "scheduled_close_guard",
            )
            if event_rows:
                event_count += 1
                inserts.extend(event_rows)
            mins_to_tip = (start - now).total_seconds() / 60.0
            should_close = 0 <= mins_to_tip <= CLOSE_WINDOW_MINUTES
            if should_close:
                close_rows = extract_best_odds_records(
                    event,
                    captured_at=now,
                    response_timestamp=response_timestamp,
                    snapshot_role="close",
                    capture_trigger="scheduled_close_guard",
                )
                inserts.extend(
                    row for row in close_rows
                    if "close" not in market_roles.get(str(row.get("market_type") or "").lower(), set())
                )

        written = upsert(client, inserts)
        paired = persist_published_board_market_snapshots(
            client, provider, events, now, str(response_timestamp or "")
        )
        print(
            "Paired market capture: "
            f"future_board_games={paired['future_board_games']} "
            f"matched={paired['matched_board_games']} "
            f"snapshots={paired['snapshot_rows']} "
            f"written={paired['rows_written']}."
        )
        if paired["future_board_games"] and not paired["snapshot_rows"]:
            raise RuntimeError(
                "Upcoming published CBB board has no paired Owls quotes; "
                "check provider coverage, event mapping, authorization and rate limits."
            )
        if paired["future_board_games"] and not written:
            raise RuntimeError(
                "Upcoming CBB board has zero Owls archive rows; mobile sportsbook cards "
                "will be empty even when Streamlit market snapshots exist."
            )
        print(
            f"Owls best-odds archive complete: mode={args.mode} provider_events={len(events)} "
            f"eligible_events={event_count} rows_written={written}."
        )
        freshness = meta.get("freshness") if isinstance(meta.get("freshness"), dict) else {}
        if freshness:
            print(f"Owls freshness: ageSeconds={freshness.get('ageSeconds')} stale={freshness.get('stale')}")
        if provider.last_rate_headers:
            print(
                "Owls rate limits: "
                f"minute={provider.last_rate_headers.get('remaining_minute') or 'n/a'} "
                f"month={provider.last_rate_headers.get('remaining_month') or 'n/a'}"
            )
        execution.rows = written + paired["rows_written"]
        execution.details = {"archive_rows":written,**paired}
        return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except AlreadyRunning:
        print(json.dumps({"status":"already_running","stage":"odds"}))
