from __future__ import annotations

import stat_factory_archives as publication_archive

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
from typing import Any

import numpy as np
import pandas as pd

from .data import BoardReport, dataframe_records
from .performance import slate_grade_metrics


class StorageConfigurationError(RuntimeError):
    pass


class StorageOperationError(RuntimeError):
    pass


@dataclass(frozen=True)
class StoreConfig:
    url: str
    publishable_key: str
    secret_key: str | None = None


# Generic market snapshots and owner-only raw betting archives have different
# schemas. Keep the raw diagnostics in the restricted owner archive; do not send
# those attributes in cbb_market_snapshots writes.
MARKET_SNAPSHOT_PRIVATE_FIELDS = frozenset({
    "ticket_leader", "money_leader", "sharp_side", "sharp_gap_pts",
    "sharp_strength", "sharp_signal", "sharp_read",
    "sharp_rule_version", "capture_trigger",
})


def sha256_frame(frame: pd.DataFrame) -> str:
    payload = frame.to_csv(index=False, lineterminator="\n").encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def is_private_supabase_key(value: str) -> bool:
    """Accept only modern server secret keys or legacy service_role JWTs."""
    key = str(value or "").strip()
    if key.startswith("sb_secret_") and len(key) > len("sb_secret_"):
        return True
    try:
        import base64
        import json
        parts = key.split(".")
        if len(parts) != 3:
            return False
        payload = json.loads(base64.urlsafe_b64decode(parts[1] + "==="))
        return isinstance(payload, dict) and payload.get("role") == "service_role"
    except (ValueError, TypeError, KeyError, UnicodeError):
        return False



class SupabaseSlateStore:
    TABLE = "cbb_slates"
    MARKET_TABLE = "cbb_market_snapshots"
    CONTEXT_TABLE = "cbb_game_context"
    OWNER_SPLITS_TABLE = "cbb_owner_betting_splits"
    BEST_ODDS_ARCHIVE_TABLE = "cbb_owls_best_odds_archive"
    BEST_ODDS_CARD_VIEW = "cbb_owls_best_odds_card_state"
    CARD_SPLIT_COLUMNS = (
        "slate_date", "game_id", "provider", "provider_game_id",
        "market_type", "snapshot_time_utc", "source_label", "sportsbook_scope",
        "home_ticket_pct", "away_ticket_pct", "home_money_pct", "away_money_pct",
        "over_ticket_pct", "under_ticket_pct", "over_money_pct", "under_money_pct",
    )

    def __init__(self, config: StoreConfig, *, private_reader: bool = False):
        self.config = config
        try:
            from supabase import create_client
        except Exception as exc:
            raise StorageConfigurationError("The `supabase` Python package is not installed.") from exc
        # Streamlit is server-rendered and parent-entitlement-gated. Its premium
        # reader MUST use a private child-project credential. Preserve the old
        # constructor default for offline tests/tools, never for paid app.py.
        if private_reader:
            key = str(config.secret_key or "").strip()
            if not is_private_supabase_key(key):
                raise StorageConfigurationError("CBB subscriber reader requires server-only Supabase credentials.")
        else:
            key = config.publishable_key
        self._create_client = create_client
        self._public = create_client(config.url, key)
        self._admin = None

    def list_catalog(self):
        return publication_archive.catalog(self._public, "cbb_slates")

    def list_revisions(self, slate_date: str):
        return publication_archive.revisions(self._public, "cbb_slate_revisions", slate_date)

    def get_revision(self, slate_date: str, revision: int):
        return publication_archive.revision(self._public, "cbb_slate_revisions", slate_date, revision)

    def _admin_client(self):
        if not self.config.secret_key:
            raise StorageConfigurationError("Supabase secret/server key is not configured.")
        if self._admin is None:
            self._admin = self._create_client(self.config.url, self.config.secret_key)
        return self._admin

    @staticmethod
    def _data(response: Any) -> Any:
        data = getattr(response, "data", None)
        return data if data is not None else []

    def _paged_rows(self, make_query, limit: int) -> list[dict[str, Any]]:
        # PostgREST caps individual responses (normally at 1,000), even when
        # limit(20000) is requested. Read bounded pages with a stable ordering.
        result=[]
        while len(result)<limit:
            take=min(500,limit-len(result))
            batch=[dict(row) for row in self._data(make_query().range(len(result),len(result)+take-1).execute())]
            result.extend(batch)
            if len(batch)<take:break
        return result

    def check_access(self, admin: bool = False) -> None:
        client = self._admin_client() if admin else self._public
        try:
            client.table(self.TABLE).select("slate_date").limit(1).execute()
        except Exception as exc:
            raise StorageOperationError(f"Supabase table `{self.TABLE}` is not ready or not accessible: {type(exc).__name__}") from exc

    def check_market_access(self, admin: bool = False) -> None:
        client = self._admin_client() if admin else self._public
        for table in [self.MARKET_TABLE, self.CONTEXT_TABLE]:
            try:
                client.table(table).select("slate_date").limit(1).execute()
            except Exception as exc:
                raise StorageOperationError(f"Supabase market table `{table}` is not ready or not accessible: {type(exc).__name__}") from exc

    def check_owner_splits_access(self) -> None:
        client = self._admin_client()
        try:
            client.table(self.OWNER_SPLITS_TABLE).select("slate_date,sharp_side,sharp_signal,capture_trigger").limit(1).execute()
        except Exception as exc:
            raise StorageOperationError(f"Supabase owner-only splits table `{self.OWNER_SPLITS_TABLE}` is not ready: {type(exc).__name__}") from exc

    def list_owner_split_snapshots(self, slate_date: str | None = None, limit: int = 5000) -> list[dict[str, Any]]:
        client = self._admin_client()
        try:
            query = client.table(self.OWNER_SPLITS_TABLE).select("*")
            if slate_date:
                query = query.eq("slate_date", slate_date)
            resp = query.order("snapshot_time_utc", desc=False).limit(int(limit)).execute()
            return [dict(x) for x in self._data(resp)]
        except Exception as exc:
            raise StorageOperationError(f"Could not read owner-only betting splits: {type(exc).__name__}") from exc

    def list_card_split_projection(self, slate_date: str, limit: int = 5000) -> list[dict[str, Any]]:
        """Return only the betting-split fields intentionally rendered on public cards.

        The raw Owl split table remains service-role-only.  Streamlit performs this
        narrow server-side projection with the secret key, strips line/sharp fields,
        and forces every projected row to the observational role so it can never
        become an ATS decision/open/close source.
        """
        client = self._admin_client()
        columns = ",".join(self.CARD_SPLIT_COLUMNS)
        try:
            def query():
                return (client.table(self.OWNER_SPLITS_TABLE).select(columns)
                        .eq("slate_date",str(slate_date)).order("snapshot_time_utc",desc=True).order("id"))
            records=self._paged_rows(query,int(limit))
            safe_rows: list[dict[str, Any]] = []
            for item in records:
                row = dict(item)
                row["snapshot_role"] = "observed"
                safe_rows.append(row)
            return safe_rows
        except Exception as exc:
            raise StorageOperationError(f"Could not read card-safe betting splits: {type(exc).__name__}") from exc

    def card_market_context(self, slate_date: str) -> tuple[list[dict], list[dict]]:
        """Read first/latest pregame prices per book plus the last splits for every game.

        The full archive can exceed 5,000 rows well before tip on a Saturday.
        Project server-side before caching, never returning private split fields.
        """
        payload = self._admin_client().rpc("mobile_research_source_v14", {
            "p_selection": slate_date, "p_operation": "board",
        }).execute().data
        if (not isinstance(payload, dict) or payload.get("selection") != slate_date
                or not isinstance(payload.get("pairedMarkets"), list)
                or not isinstance(payload.get("splits"), list)):
            raise StorageOperationError("Compact market context unavailable for selected slate.")
        prices = [dict(row, slate_date=slate_date) for row in payload["pairedMarkets"]]
        splits = [
            {**{col: row.get(col) for col in self.CARD_SPLIT_COLUMNS},
             "slate_date": slate_date, "snapshot_role": "observed"}
            for row in payload["splits"] if row.get("slate_date", slate_date) == slate_date
        ]
        return prices, splits

    def latest_owner_split_capture_time(self, slate_date: str) -> str | None:
        client = self._admin_client()
        try:
            resp = (
                client.table(self.OWNER_SPLITS_TABLE)
                .select("updated_at")
                .eq("slate_date", slate_date)
                .order("updated_at", desc=True)
                .limit(1)
                .execute()
            )
            rows = self._data(resp)
            if not rows:
                return None
            return str(rows[0].get("updated_at") or "") or None
        except Exception as exc:
            raise StorageOperationError(f"Could not read latest owner-only split capture time: {type(exc).__name__}") from exc

    def publish_owner_split_records(self, records: list[dict[str, Any]]) -> int:
        if not records:
            return 0
        client = self._admin_client()
        now = datetime.now(timezone.utc).isoformat()
        payload = []
        for record in records:
            row = dict(record)
            # Let Postgres set created_at on first insert so the original capture
            # time remains immutable when a duplicate provider snapshot is upserted.
            row.pop("created_at", None)
            row["updated_at"] = now
            payload.append(row)
        try:
            resp = client.table(self.OWNER_SPLITS_TABLE).upsert(payload, on_conflict="raw_snapshot_hash").execute()
            data = self._data(resp)
            return len(data) if data else len(payload)
        except Exception as exc:
            raise StorageOperationError(f"Owner-only betting split publish failed: {type(exc).__name__}") from exc

    def publish_public_betting_notes(self, records: list[dict[str, Any]], actor: str = "") -> int:
        if not records:
            return 0
        client = self._admin_client()
        count = 0
        now = datetime.now(timezone.utc).isoformat()
        for record in records:
            slate_date = str(record.get("slate_date") or "")
            game_id = str(record.get("game_id") or "")
            if not slate_date or not game_id:
                continue
            fields = {
                "betting_public_side": record.get("betting_public_side"),
                "betting_money_side": record.get("betting_money_side"),
                "betting_signal": record.get("betting_signal"),
                "betting_label": record.get("betting_label"),
                "betting_note": record.get("betting_note"),
                "betting_source": record.get("betting_source"),
                "betting_books": record.get("betting_books"),
                "betting_updated_at": record.get("betting_updated_at") or now,
                "betting_sharp_side": record.get("betting_sharp_side"),
                "betting_sharp_signal": record.get("betting_sharp_signal"),
                "betting_sharp_confidence": record.get("betting_sharp_confidence"),
                "betting_sharp_note": record.get("betting_sharp_note"),
                "betting_sharp_books": record.get("betting_sharp_books"),
                "published_by": actor or None,
                "updated_at": now,
            }
            try:
                existing = client.table(self.CONTEXT_TABLE).select("id").eq("slate_date", slate_date).eq("game_id", game_id).limit(1).execute()
                if self._data(existing):
                    client.table(self.CONTEXT_TABLE).update(fields).eq("slate_date", slate_date).eq("game_id", game_id).execute()
                else:
                    client.table(self.CONTEXT_TABLE).insert({"slate_date": slate_date, "game_id": game_id, "provider": "owlsinsight", "context_source": "Owls Insight derived commentary", **fields}).execute()
                count += 1
            except Exception as exc:
                raise StorageOperationError(f"Public betting-note publish failed for {game_id}: {type(exc).__name__}") from exc
        return count

    def check_best_odds_archive_access(self, admin: bool = False) -> None:
        client = self._admin_client() if admin else self._public
        try:
            client.table(self.BEST_ODDS_CARD_VIEW).select("archive_event_key,market_type,captured_at_utc").limit(1).execute()
        except Exception as exc:
            raise StorageOperationError(f"Supabase best-odds archive `{self.BEST_ODDS_ARCHIVE_TABLE}` is not ready or not accessible: {type(exc).__name__}") from exc
    def list_best_odds_archive(self, start_utc: str | None = None, end_utc: str | None = None, limit: int = 20000) -> list[dict[str, Any]]:
        try:
            def query():
                q=self._public.table(self.BEST_ODDS_CARD_VIEW).select("*")
                if start_utc:q=q.gte("commence_time_utc",start_utc)
                if end_utc:q=q.lte("commence_time_utc",end_utc)
                return q.order("captured_at_utc",desc=False).order("id").order("snapshot_role")
            return self._paged_rows(query,int(limit))
        except Exception as exc:
            raise StorageOperationError(f"Could not read automated best-odds archive: {type(exc).__name__}") from exc

    def list_market_snapshots(self, slate_date: str | None = None, limit: int = 5000) -> list[dict[str, Any]]:
        try:
            def query():
                q=self._public.table(self.MARKET_TABLE).select("*")
                if slate_date:q=q.eq("slate_date",slate_date)
                return q.order("snapshot_time_utc",desc=False).order("id")
            return self._paged_rows(query,int(limit))
        except Exception as exc:
            raise StorageOperationError(f"Could not read market snapshots: {type(exc).__name__}") from exc

    def list_game_context(self, slate_date: str | None = None, limit: int = 5000) -> list[dict[str, Any]]:
        try:
            query = self._public.table(self.CONTEXT_TABLE).select("*")
            if slate_date:
                query = query.eq("slate_date", slate_date)
            resp = query.order("slate_date", desc=True).limit(int(limit)).execute()
            return [dict(x) for x in self._data(resp)]
        except Exception as exc:
            raise StorageOperationError(f"Could not read game context: {type(exc).__name__}") from exc

    def list_college_history(self, season: int) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """Read completed season evidence once per board, using private access."""
        client = self._admin_client()
        def query():
            return (client.table("college_game_history").select("*")
                    .eq("sport", "cbb").eq("season", int(season))
                    .order("start_time").order("event_id"))
        games = self._paged_rows(query, 20000)
        if len(games) == 20000:
            raise StorageOperationError("College history exceeds its safe read bound; refusing a partial season record.")
        coverage = self._data(client.table("college_history_refresh_runs")
                              .select("sport,season,complete,complete_from,complete_through,completed_at,source,covered_teams")
                              .eq("sport", "cbb").eq("season", int(season)).eq("complete", True)
                              .order("completed_at", desc=True).limit(1).execute())
        return games, coverage

    def publish_market_records(self, records: list[dict[str, Any]]) -> int:
        if not records:
            return 0
        client = self._admin_client()
        now = datetime.now(timezone.utc).isoformat()
        payload = []
        for record in records:
            row = {k: v for k, v in record.items() if k not in MARKET_SNAPSHOT_PRIVATE_FIELDS}
            row.setdefault("created_at", now)
            row["updated_at"] = now
            payload.append(row)
        try:
            resp = client.table(self.MARKET_TABLE).upsert(payload, on_conflict="raw_snapshot_hash").execute()
            data = self._data(resp)
            return len(data) if data else len(payload)
        except Exception as exc:
            raise StorageOperationError(f"Market snapshot publish failed: {type(exc).__name__}") from exc

    def publish_context_records(self, records: list[dict[str, Any]]) -> int:
        if not records:
            return 0
        client = self._admin_client()
        now = datetime.now(timezone.utc).isoformat()
        payload = []
        betting_fields = {
            "betting_public_side", "betting_money_side", "betting_signal", "betting_label",
            "betting_note", "betting_source", "betting_books", "betting_updated_at",
        }
        for record in records:
            row = dict(record)
            # Manual/context imports historically did not contain betting fields.
            # Omit blank derived fields so a later context update cannot erase the
            # owner-published Owls qualitative commentary.
            for key in betting_fields:
                if row.get(key) in (None, ""):
                    row.pop(key, None)
            row["updated_at"] = now
            payload.append(row)
        try:
            resp = client.table(self.CONTEXT_TABLE).upsert(payload, on_conflict="slate_date,game_id").execute()
            data = self._data(resp)
            return len(data) if data else len(payload)
        except Exception as exc:
            raise StorageOperationError(f"Game-context publish failed: {type(exc).__name__}") from exc

    @staticmethod
    def _publish_sort_key(record: dict[str, Any]) -> tuple[int, str, int]:
        """Sort published boards by upload/publish time, not game date.

        `published_at` is refreshed whenever a decision board is published in
        Admin Studio. Grading updates do not change it, so grading an older
        slate cannot unexpectedly become the default public board.
        """
        stamp = pd.to_datetime(record.get("published_at"), utc=True, errors="coerce")
        stamp_ns = -1 if pd.isna(stamp) else int(stamp.value)
        slate_date = str(record.get("slate_date") or "")
        try:
            revision = int(record.get("revision") or 0)
        except (TypeError, ValueError):
            revision = 0
        return stamp_ns, slate_date, revision

    @classmethod
    def sort_records_by_publish_recency(cls, records: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return sorted(
            (dict(record) for record in records),
            key=cls._publish_sort_key,
            reverse=True,
        )

    def latest(self) -> dict[str, Any] | None:
        records = self.list_records(limit=1)
        return records[0] if records else None

    def list_records(self, limit: int = 80) -> list[dict[str, Any]]:
        try:
            resp = (
                self._public.table(self.TABLE)
                .select("*")
                .order("published_at", desc=True)
                .order("slate_date", desc=True)
                .limit(int(limit))
                .execute()
            )
            return self.sort_records_by_publish_recency([dict(x) for x in self._data(resp)])
        except Exception as exc:
            raise StorageOperationError(f"Could not read published CBB history: {type(exc).__name__}") from exc

    def get(self, slate_date: str, admin: bool = False) -> dict[str, Any] | None:
        client = self._admin_client() if admin else self._public
        try:
            resp = client.table(self.TABLE).select("*").eq("slate_date", slate_date).limit(1).execute()
            data = self._data(resp)
            return dict(data[0]) if data else None
        except Exception as exc:
            raise StorageOperationError(f"Could not read slate {slate_date}: {type(exc).__name__}") from exc

    @staticmethod
    def board_frame(record: dict[str, Any]) -> pd.DataFrame:
        return pd.DataFrame(record.get("board_json") or [])

    @staticmethod
    def grading_frame(record: dict[str, Any]) -> pd.DataFrame:
        return pd.DataFrame(record.get("grading_json") or [])

    def publish_board(self, frame: pd.DataFrame, report: BoardReport, filename: str, actor: str) -> dict[str, Any]:
        client = self._admin_client()
        digest = sha256_frame(frame)
        existing = self.get(report.slate_date, admin=True)
        now = datetime.now(timezone.utc).isoformat()
        revision = 1
        preserve_grading = False
        if existing:
            same = str(existing.get("board_sha256") or "") == digest
            revision = int(existing.get("revision") or 1) if same else int(existing.get("revision") or 1) + 1
            preserve_grading = same
        payload = {
            "slate_date": report.slate_date,
            "model_version": report.model_version,
            "revision": revision,
            "board_filename": filename,
            "board_sha256": digest,
            "board_rows": int(len(frame)),
            "board_json": dataframe_records(frame),
            "published_at": now,
            "published_by": actor,
            "updated_at": now,
            "schema_version": "cbb_web_v1_1",
        }
        if existing and preserve_grading:
            for key in ["grading_filename", "grading_sha256", "grading_json", "metrics_json", "graded_at", "graded_by"]:
                payload[key] = existing.get(key)
        else:
            payload.update({
                "grading_filename": None, "grading_sha256": None, "grading_json": None,
                "metrics_json": None, "graded_at": None, "graded_by": None,
            })
        try:
            resp = client.table(self.TABLE).upsert(payload, on_conflict="slate_date").execute()
            data = self._data(resp)
            return dict(data[0]) if data else payload
        except Exception as exc:
            raise StorageOperationError(f"Board publish failed: {type(exc).__name__}") from exc

    def publish_grading(self, frame: pd.DataFrame, report: BoardReport, filename: str, actor: str) -> dict[str, Any]:
        client = self._admin_client()
        existing = self.get(report.slate_date, admin=True)
        if not existing:
            raise StorageOperationError(f"Publish the {report.slate_date} decision board before publishing grading.")
        board_ids = set(pd.DataFrame(existing.get("board_json") or []).get("Game ID", pd.Series(dtype=object)).astype(str))
        grade_ids = set(frame.get("Game ID", pd.Series(dtype=object)).astype(str))
        if board_ids and grade_ids != board_ids:
            missing = len(board_ids - grade_ids)
            extra = len(grade_ids - board_ids)
            raise StorageOperationError(f"Graded board Game IDs do not exactly match the published board (missing={missing}, extra={extra}).")
        digest = sha256_frame(frame)
        now = datetime.now(timezone.utc).isoformat()
        metrics = slate_grade_metrics(frame)
        clean_metrics = {}
        for key, value in metrics.items():
            if isinstance(value, (np.floating, float)) and not np.isfinite(value):
                clean_metrics[key] = None
            elif isinstance(value, np.integer):
                clean_metrics[key] = int(value)
            elif isinstance(value, np.floating):
                clean_metrics[key] = float(value)
            else:
                clean_metrics[key] = value
        payload = {
            "grading_filename": filename,
            "grading_sha256": digest,
            "grading_json": dataframe_records(frame),
            "metrics_json": clean_metrics,
            "graded_at": now,
            "graded_by": actor,
            "updated_at": now,
        }
        try:
            resp = client.table(self.TABLE).update(payload).eq("slate_date", report.slate_date).eq("board_sha256", existing["board_sha256"]).execute()
            data = self._data(resp)
            if not data:
                raise StorageOperationError("Board changed during grading; retry against the current revision")
            return dict(data[0])
        except Exception as exc:
            raise StorageOperationError(f"Grading publish failed: {type(exc).__name__}") from exc
