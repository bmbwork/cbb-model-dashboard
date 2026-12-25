from __future__ import annotations

import hashlib
import importlib
import sys
import threading
from pathlib import Path


def _refresh_game_board_runtime():
    """Load matching ordering, filters and CSS before binding retained exports."""
    import stat_factory_board_order as board_order

    lock = board_order.__dict__.setdefault("_sf_game_board_reload_lock", threading.RLock())
    with lock:
        root = Path(__file__).resolve().parent
        digest = hashlib.sha256()
        for name in ("stat_factory_board_order.py", "cbb_dashboard/board_filters.py", "cbb_dashboard/ui.py"):
            digest.update(name.encode())
            digest.update((root / name).read_bytes())
        revision = digest.hexdigest()
        filters = sys.modules.get("cbb_dashboard.board_filters")
        if (getattr(board_order, "_sf_game_board_source_hash", None) != revision
                or not callable(getattr(board_order, "sort_numeric_cards", None))
                or not hasattr(filters, "SORT_HELP")):
            importlib.invalidate_caches()
            # The ordering module must refresh before importing the package:
            # package initialization itself imports the board filter exports.
            board_order = importlib.reload(board_order)
            for name in ("cbb_dashboard.board_filters", "cbb_dashboard.ui"):
                module = sys.modules.get(name)
                if module is None:
                    importlib.import_module(name)
                else:
                    importlib.reload(module)
            from cbb_dashboard import ui
            from cbb_dashboard.conference_filter_runtime import install_conference_filter_runtime
            from cbb_dashboard.premium_ui_patch import PREMIUM_CSS
            from cbb_dashboard.board_summary_runtime import SUMMARY_CSS

            # Reloading the base modules must preserve the existing runtime
            # conference filter and the premium/summary component styles.
            install_conference_filter_runtime()
            for css in (PREMIUM_CSS, SUMMARY_CSS):
                if css not in ui.GLOBAL_CSS:
                    ui.GLOBAL_CSS += css
            board_order._sf_game_board_source_hash = revision
    return board_order


_game_board_runtime = _refresh_game_board_runtime()

from stat_factory_board_order import next_slate_date
from zoneinfo import ZoneInfo

from datetime import datetime
from typing import Any

import numpy as np
import pandas as pd
import streamlit as st

from cbb_dashboard.best_odds_archive import attach_best_odds_to_board
from cbb_dashboard.board_filters import (
    MARKET_FILTERS,
    MOVE_FILTERS,
    RANK_FILTERS,
    SORT_OPTIONS, SORT_HELP,
    enrich_filter_fields,
    filter_board,
)
from cbb_dashboard.charts import (
    calibration_chart,
    confidence_chart,
    performance_trend,
    team_comparison_chart,
)
from cbb_dashboard.data import (
    DataValidationError,
    attach_grading,
    board_table,
    normalize_board,
    normalize_graded_board,
    read_csv,
)
from cbb_dashboard.intelligence import (
    betting_crowd_read,
    compact_html,
    evidence_html,
    game_card_grid_html,
    game_card_html,
    market_context_html,
    market_pulse_html,
    matchup_battle_html,
    team_profile_pair_html,
)
from cbb_dashboard.market import (
    MarketDataError,
    attach_market_to_board,
    context_flags,
    context_frame,
    context_records,
    market_features,
    market_records,
    market_research_frame,
    normalize_context_import,
    normalize_market_import,
    snapshots_frame,
)

# Streamlit Cloud can sync source into an already-imported Python worker.
# Import market from disk and rebind the complete public market API together;
# stale exception classes must not differ from new functions after a rerun.
import importlib as _sf_market_importlib
import cbb_dashboard.market as _sf_cbb_market
_sf_cbb_market = _sf_market_importlib.reload(_sf_cbb_market)
for _sf_name in (
    "MarketDataError", "attach_market_to_board", "context_flags",
    "context_frame", "context_records", "market_features", "market_records",
    "market_research_frame", "normalize_context_import",
    "normalize_market_import", "snapshots_frame",
):
    globals()[_sf_name] = getattr(_sf_cbb_market, _sf_name)

from cbb_dashboard.owlsinsight_odds_provider import OwlsInsightOddsConfig, OwlsInsightOddsProvider
from cbb_dashboard.owlsinsight_provider import OwlsInsightConfig, OwlsInsightSplitsProvider, annotate_sharp_money_signals, derive_public_betting_notes
from cbb_dashboard.public_consensus import attach_aggregated_consensus
from cbb_dashboard.performance import (
    aggregate_metrics,
    confidence_buckets,
    history_frame,
    top_k_summary,
)
from cbb_dashboard.security import audit_actor, evaluate_admin_identity
from cbb_dashboard.storage import (
    StoreConfig,
    StorageConfigurationError,
    StorageOperationError,
    SupabaseSlateStore,
)
from cbb_dashboard.ui import GLOBAL_CSS, esc, fmt_num, fmt_pct, fmt_spread
from stat_factory_analyst_picks import render_stat_factory_analyst_picks

# Import-compatibility guard for rolling Streamlit deploys. v1.4.3 introduced
# market_interpretation_text in cbb_dashboard.intelligence. If Streamlit briefly
# starts the new app.py against a stale cached intelligence module, the whole app
# should still boot rather than crash at import time. The installer also ships
# the matching intelligence.py, so this fallback is only a safety net.
try:
    from cbb_dashboard.intelligence import market_interpretation_text
except ImportError:
    def market_interpretation_text(row: pd.Series) -> str:
        return "Market split interpretation will appear after the deployment finishes loading the updated intelligence module."

PROJECT_ROOT = Path(__file__).resolve().parent
BRAND = "CBB MODEL"
APP_VERSION = "1.6.4"

st.set_page_config(
    page_title="CBB Model | Betting Intelligence",
    page_icon="🏀",
    layout="wide",
    initial_sidebar_state="expanded",
)
from cbb_dashboard.spread_display import install_spread_display
from cbb_dashboard.board_record_summary import daily_ml_record
from cbb_dashboard.board_summary_runtime import install_board_summary_runtime
from cbb_dashboard import intelligence as _cbb_intelligence
install_spread_display()
install_board_summary_runtime()
# app.py imports the grid before runtime installation; rebind the local symbol on
# every Streamlit rerun so source-sync workers cannot retain the old renderer.
game_card_grid_html = _cbb_intelligence.game_card_grid_html
st.markdown(GLOBAL_CSS, unsafe_allow_html=True)
st.markdown(r"""
<style>
.ap-tag{display:inline-flex!important;align-items:center!important;padding:.24rem .48rem!important;margin-right:.38rem!important;border-radius:999px!important;border:1px solid rgba(251,191,36,.68)!important;background:linear-gradient(135deg,rgba(251,191,36,.24),rgba(249,115,22,.08))!important;color:#ffe5a0!important;font-size:.72rem!important;font-weight:950!important;letter-spacing:.045em!important;box-shadow:0 0 16px rgba(251,191,36,.10)!important}
.game-card:has(.ap-tag){border-color:rgba(251,191,36,.25)!important;box-shadow:0 14px 34px rgba(0,0,0,.22),0 0 22px rgba(251,191,36,.035)!important}
.game-card:has(.ap-tag) .game-head.polished{border-top:1px solid rgba(251,191,36,.12)!important}
</style>
""", unsafe_allow_html=True)


def secret(name: str, default: Any = None) -> Any:
    try:
        return st.secrets[name]
    except Exception:
        return default


def optional_secret(name: str) -> str:
    value = str(secret(name, "") or "").strip()
    if not value or value.upper().startswith("REPLACE_ME") or value.upper().startswith("YOUR_"):
        return ""
    return value


def auth_is_configured() -> bool:
    try:
        return "auth" in st.secrets
    except Exception:
        return False


def current_user_dict() -> dict[str, Any]:
    try:
        user = st.user
        if hasattr(user, "to_dict"):
            return dict(user.to_dict())
        return dict(user)
    except Exception:
        return {}


def make_store() -> tuple[SupabaseSlateStore | None, str | None]:
    url = str(secret("SUPABASE_URL", "") or "").strip()
    publishable = str(
        secret("SUPABASE_PUBLISHABLE_KEY", "")
        or secret("SUPABASE_ANON_KEY", "")
        or ""
    ).strip()
    server_key = str(
        secret("SUPABASE_SECRET_KEY", "")
        or secret("SUPABASE_SERVICE_ROLE_KEY", "")
        or ""
    ).strip() or None
    if not url or not publishable:
        return None, "Persistent storage is not configured."
    try:
        return SupabaseSlateStore(StoreConfig(url, publishable, server_key), private_reader=True), None
    except Exception as exc:
        return None, f"Persistent storage could not initialize: {type(exc).__name__}"


def metric_card(label: str, value: str, foot: str = "", tooltip: str = "") -> None:
    help_html = f'<span class="help-dot" data-tooltip="{esc(tooltip)}" aria-label="{esc(tooltip)}" tabindex="0">?</span>' if tooltip else ""
    title_attr = f' title="{esc(tooltip)}"' if tooltip else ""
    st.markdown(
        compact_html(f"""
        <div class="metric-shell"{title_attr}>
          <div class="metric-label">{esc(label)}{help_html}</div>
          <div class="metric-value">{esc(value)}</div>
          <div class="metric-foot">{esc(foot)}</div>
        </div>
        """),
        unsafe_allow_html=True,
    )

def _numeric_board_series(board: pd.DataFrame, column: str, default: float = np.nan) -> pd.Series:
    """Return a numeric Series even when an optional column is absent.

    Historical published slates do not contain Champion-only fields.  Returning
    a Series instead of the scalar produced by ``DataFrame.get`` keeps the UI
    backward-compatible with those archived boards.
    """
    if column in board.columns:
        return pd.to_numeric(board[column], errors="coerce")
    return pd.Series(default, index=board.index, dtype=float)


def status_strip(report, board: pd.DataFrame) -> None:
    d1_pct = (report.d1_games / report.rows) if report.rows else 0.0
    verified = float(board["_availability_verified"].mean()) if len(board) and "_availability_verified" in board.columns else 0.0
    quality = _numeric_board_series(board, "Data Quality").mean()
    graded_mask = board.get("_grade_eligible", pd.Series(False, index=board.index)).fillna(False).astype(bool)
    finals = int(graded_mask.sum())
    spread_known = int(board.loc[graded_mask, "_spread_correct"].notna().sum()) if finals and "_spread_correct" in board.columns else 0
    is_champion = str(report.model_version).upper() == "1.1.4"
    engine_value = "Production model" if is_champion else "Historical model"
    slate_value = f"Final {finals}/{len(board)}" if finals else "Pregame"
    slate_detail = f"{spread_known} game(s) have a saved spread" if finals else "Published before games started"
    html = f"""
    <div class="status-strip">
      <div class="status-item"><div class="status-top"><span class="status-dot fresh"></span>Model</div><div class="status-value">{esc(engine_value)}</div><div class="status-detail">Version {esc(report.model_version)}</div></div>
      <div class="status-item" title="Games where both teams are Division I."><div class="status-top"><span class="status-dot info"></span>Division I games</div><div class="status-value">{report.d1_games}/{report.rows} games</div><div class="status-detail">{d1_pct:.0%} of this slate</div></div>
      <div class="status-item" title="How much of the slate has verified pregame player availability information."><div class="status-top"><span class="status-dot {'fresh' if verified >= .99 else 'warn'}"></span>Player status</div><div class="status-value">{verified:.0%} verified</div><div class="status-detail">Pregame availability coverage</div></div>
      <div class="status-item" title="A 0-100 score for how complete and reliable the model inputs are. Higher is better."><div class="status-top"><span class="status-dot {'fresh' if pd.notna(quality) and quality >= 65 else 'warn'}"></span>Data confidence</div><div class="status-value">{fmt_num(quality,0)}/100</div><div class="status-detail">Average input quality</div></div>
      <div class="status-item"><div class="status-top"><span class="status-dot {'fresh' if finals else 'info'}"></span>Game results</div><div class="status-value">{esc(slate_value)}</div><div class="status-detail">{esc(slate_detail)}</div></div>
    </div>
    """
    st.markdown(compact_html(html), unsafe_allow_html=True)
    if is_champion:
        st.caption("Scores use the unadjusted simulation. Win probabilities are under review. "
                   "The team that wins more simulations can have a lower average score. "
                   "Model spreads are shown from the pick’s perspective.")

def published_time(record: dict[str, Any] | None) -> str:
    raw = (record or {}).get("published_at")
    if not raw:
        return ""
    try:
        return pd.to_datetime(raw, utc=True).strftime("%b %d, %Y %H:%M UTC")
    except Exception:
        return str(raw)


def render_header(report, record: dict[str, Any] | None, compact: bool = False) -> None:
    rev = (record or {}).get("revision") or 1
    stamp = published_time(record)
    publication = f"Published revision {rev}" + (f" • {stamp}" if stamp else "")
    role = "Production Champion" if str(report.model_version).upper() == "1.1.4" else "Historical"
    if not compact:
        st.markdown('<div class="cbb-kicker">COLLEGE BASKETBALL INTELLIGENCE</div>', unsafe_allow_html=True)
        st.markdown(
            f'<div class="cbb-title">{BRAND} <span style="color:#fbbf24">//</span> BETTING INTELLIGENCE</div>',
            unsafe_allow_html=True,
        )
    st.markdown(
        f'<div class="cbb-subtitle">{esc(report.slate_date)} &nbsp;•&nbsp; {esc(role)} V{esc(report.model_version)} &nbsp;•&nbsp; {esc(publication)}</div>',
        unsafe_allow_html=True,
    )

def render_empty_state(store_error: str | None) -> None:
    st.markdown('<div class="cbb-kicker">COLLEGE BASKETBALL INTELLIGENCE</div>', unsafe_allow_html=True)
    st.markdown('<div class="cbb-title">CBB MODEL <span style="color:#fbbf24">//</span> CHAMPION TERMINAL</div>', unsafe_allow_html=True)
    st.markdown('<div class="cbb-subtitle">Public read-only analytics interface • No slate is currently published.</div>', unsafe_allow_html=True)
    if store_error:
        st.info("Publishing storage has not been configured for this deployment yet. Public upload controls remain disabled.")
    else:
        st.info("No compatible CBB decision board is available yet. Sign in as the authorized owner to publish the first slate.")
    st.markdown(
        '<div class="firewall-note"><strong>Model firewall:</strong> the website reads published model output. It does not rerun, rescore, or modify the independent CBB prediction engine.</div>',
        unsafe_allow_html=True,
    )

def render_home(records: list[dict[str, Any]], store_error: str | None = None) -> None:
    latest = str(records[0].get("slate_date") or "") if records else "No published slate"
    st.markdown('<div class="cbb-kicker">STAT FACTORY · COLLEGE BASKETBALL</div>', unsafe_allow_html=True)
    st.markdown('<div class="cbb-title">CBB MODEL <span style="color:#fbbf24">//</span> BETTING INTELLIGENCE</div>', unsafe_allow_html=True)
    st.markdown(
        '<div class="cbb-subtitle">Independent forecasts, sportsbook prices and market movement kept in separate, readable layers.</div>',
        unsafe_allow_html=True,
    )
    home_html = (
        '<div class="home-grid">'
        '<div class="home-card"><span>GAME BOARD</span><strong>Slate command center</strong><p>Winner probability, projected score, model spread, live sportsbook context and market disagreement in one premium card system.</p></div>'
        '<div class="home-card"><span>MATCHUP INTELLIGENCE</span><strong>Deep game research</strong><p>Team profiles, pace, adjusted efficiency, uncertainty and the evidence behind the model pick.</p></div>'
        '<div class="home-card"><span>PUBLIC MONEY</span><strong>Market context</strong><p>Validated betting populations, opening/current/closing prices and book agreement stay downstream from the frozen forecast.</p></div>'
        '<div class="home-card"><span>PERFORMANCE</span><strong>Immutable evaluation</strong><p>Historical grading, calibration and owner publishing operations are kept separate from the customer-facing prediction layer.</p></div>'
        '</div>'
    )
    st.markdown(compact_html(home_html), unsafe_allow_html=True)
    c1, c2, c3 = st.columns(3)
    with c1:
        metric_card("Latest published slate", latest, "Open Game Board")
    with c2:
        metric_card("Forecasting champion", "V1.1.4", "Independent baseline projections")
    with c3:
        metric_card("Market provider", "Owls Insight", "Sportsbook layer only")
    if store_error:
        st.info("Publishing storage is not available in this deployment. The methodology guide remains available below.")
    st.markdown('<div class="section-title">How to use the product</div>', unsafe_allow_html=True)
    st.markdown(
        "**Game Board** is the main betting workbench: it opens on the next published game day, lets you choose any saved date, and combines AP ranking, model confidence, sportsbook price, market availability, movement and data-quality filters with the same premium game cards. **Performance Lab** is for historical model evaluation."
    )
    with st.expander("Model and market guide"):
        render_model_guide(compact=True)


def format_board_for_table(board: pd.DataFrame) -> pd.DataFrame:
    out = board_table(board)
    if "Fair Spread For Pick" in board.columns:
        out["Fair Spread"] = board["Fair Spread For Pick"].combine_first(out["Fair Spread"])
    # Remove simulation internals from the public table; the card translates them into a plain-English outcome range.
    out = out.drop(columns=[c for c in ["Home Margin P10", "Home Margin P90"] if c in out.columns], errors="ignore")
    if "Win Probability" in out.columns:
        out["Win Probability"] = pd.to_numeric(out["Win Probability"], errors="coerce").map(lambda x: f"{x:.1%}" if pd.notna(x) else "—")
    spread_columns = [
        "Fair Spread", "Bet Home Spread", "Taken Home Spread", "Decision Home Spread",
        "Market Home Spread", "Sportsbook Home Spread", "Closing Home Spread",
    ]
    for c in spread_columns:
        if c in out.columns:
            out[c] = pd.to_numeric(out[c], errors="coerce").map(lambda x: f"{x:+.1f}" if pd.notna(x) else "—")

    # Prefer the Division I schedule-strength fields when both old and new aliases exist.
    if "V1.1 Home D1 SOS" in out.columns:
        out = out.drop(columns=["Home SOS"], errors="ignore")
    if "V1.1 Away D1 SOS" in out.columns:
        out = out.drop(columns=["Away SOS"], errors="ignore")

    rename = {
        "D1 Rank": "Division I Rank",
        "Game Classification": "Game Type",
        "Fair Spread": "Model Spread",
        "Fair Moneyline": "Model-Implied Odds",
        "Projected Total": "Projected Combined Points",
        "Expected Pace": "Projected Game Speed",
        "Margin SD": "Typical Margin Swing",
        "Home AdjO": "Home Offense Rating",
        "Home AdjD": "Home Defense Rating",
        "Home AdjNet": "Home Overall Rating",
        "Away AdjO": "Away Offense Rating",
        "Away AdjD": "Away Defense Rating",
        "Away AdjNet": "Away Overall Rating",
        "V1.1 Home D1 SOS": "Home Schedule Strength",
        "V1.1 Away D1 SOS": "Away Schedule Strength",
        "Home SOS": "Home Schedule Strength",
        "Away SOS": "Away Schedule Strength",
        "Home PPG": "Home Points / Game",
        "Away PPG": "Away Points / Game",
        "Home PPG Allowed": "Home Points Allowed / Game",
        "Away PPG Allowed": "Away Points Allowed / Game",
        "Home Matchup Adj /100": "Home Matchup Edge",
        "Away Matchup Adj /100": "Away Matchup Edge",
        "Data Quality": "Data Confidence",
        "Availability Verified": "Player Status Verified",
        "Bet Home Spread": "Saved Home Spread",
        "Taken Home Spread": "Saved Home Spread",
        "Decision Home Spread": "Saved Home Spread",
        "Market Home Spread": "Saved Home Spread",
        "Sportsbook Home Spread": "Saved Home Spread",
        "Closing Home Spread": "Closing Home Spread",
    }
    out = out.rename(columns=rename)
    # Duplicate aliases can occur when multiple market spread fields are published. Keep the first visible copy.
    out = out.loc[:, ~out.columns.duplicated()].copy()
    return out

def _ranked_game_count(board: pd.DataFrame) -> int:
    home = pd.to_numeric(board.get("Home Rank", pd.Series(np.nan, index=board.index)), errors="coerce")
    away = pd.to_numeric(board.get("Away Rank", pd.Series(np.nan, index=board.index)), errors="coerce")
    return int((home.between(1, 25, inclusive="both") | away.between(1, 25, inclusive="both")).sum())


def _market_coverage_count(board: pd.DataFrame) -> int:
    if board.empty:
        return 0
    enriched = enrich_filter_fields(board)
    ml = pd.to_numeric(enriched.get("_filter_best_ml"), errors="coerce").notna()
    spread = pd.to_numeric(enriched.get("_filter_best_spread"), errors="coerce").notna()
    return int((ml | spread).sum())


def render_board(board: pd.DataFrame, report) -> None:
    # Fast latest-slate product view. Deep filtering lives in Slates by Date.
    status_strip(report, board)
    strongest = board.sort_values("_win_prob", ascending=False).iloc[0] if len(board) else None
    ranked_games = _ranked_game_count(board)
    market_games = _market_coverage_count(board)
    graded = board[board.get("_grade_eligible", pd.Series(False, index=board.index)).fillna(False).astype(bool)].copy()
    ml_wins = int(graded.get("_ml_correct", pd.Series(dtype="boolean")).fillna(False).sum()) if len(graded) else 0
    spread_known = graded.get("_spread_correct", pd.Series(dtype="boolean")).notna().sum() if len(graded) else 0
    spread_wins = int(graded.get("_spread_correct", pd.Series(dtype="boolean")).fillna(False).sum()) if len(graded) else 0

    cols = st.columns(4)
    with cols[0]:
        metric_card("Games", f"{len(board)}", f"{report.d1_games} Division I matchups")
    with cols[1]:
        metric_card("Strongest model pick", str(strongest.get("Model Pick")) if strongest is not None else "—", fmt_pct(strongest.get("Win Probability")) if strongest is not None else "")
    with cols[2]:
        metric_card("AP-ranked games", f"{ranked_games}", "At least one AP Top 25 team", "Uses the published game-context AP rankings when available.")
    with cols[3]:
        metric_card("Sportsbook coverage", f"{market_games}/{len(board)}", "Current best spread or ML tracked")

    if len(graded):
        spread_note = f'<span class="grade-summary-pill gold">SPREAD {spread_wins}-{int(spread_known)-spread_wins}</span>' if spread_known else '<span class="grade-summary-pill muted">SPREAD — no pregame line saved</span>'
        st.markdown(f'<div class="grade-summary-strip"><span class="grade-summary-pill green">ML {ml_wins}-{len(graded)-ml_wins}</span>{spread_note}<span class="grade-summary-pill muted">{len(graded)} final games</span></div>', unsafe_allow_html=True)

    for warning in report.warnings:
        st.warning(warning, icon="⚠️")

    st.markdown("<div class=\"section-title\">Today's Board</div>", unsafe_allow_html=True)
    st.markdown('<div class="section-note">Open the <strong>Game intelligence dossier</strong> for a team assessment, Notable W/Ls and a price-aware Bottom Line.</div>', unsafe_allow_html=True)
    scope = st.segmented_control("Card depth", ["Top 10", "All"], default="Top 10", label_visibility="collapsed")
    n = 10 if scope == "Top 10" else len(board)
    st.markdown(game_card_grid_html(board.head(n)), unsafe_allow_html=True)
    st.caption("Need an older slate or more control? Use Slates by Date for sportsbook-odds, AP-ranking and advanced filters.")


def _compact_slate_table(board: pd.DataFrame) -> pd.DataFrame:
    if board.empty:
        return pd.DataFrame()
    work = enrich_filter_fields(board)
    out = pd.DataFrame({
        "Away": work.get("Away Team"),
        "Away AP": pd.to_numeric(work.get("Away Rank"), errors="coerce"),
        "Home": work.get("Home Team"),
        "Home AP": pd.to_numeric(work.get("Home Rank"), errors="coerce"),
        "Model Pick": work.get("Model Pick"),
        "Win Chance": pd.to_numeric(work.get("Win Probability"), errors="coerce"),
        "Model Spread": pd.to_numeric(work.get("Fair Spread For Pick",work.get("Fair Spread")), errors="coerce"),
        "Best Spread": pd.to_numeric(work.get("_filter_best_spread"), errors="coerce"),
        "Best ML": pd.to_numeric(work.get("_filter_best_ml"), errors="coerce"),
        "Spread Disagreement": pd.to_numeric(work.get("_filter_spread_gap"), errors="coerce"),
        "Data Confidence": pd.to_numeric(work.get("Data Quality"), errors="coerce"),
    })
    out["Win Chance"] = out["Win Chance"].map(lambda x: f"{x:.1%}" if pd.notna(x) else "—")
    for c in ["Model Spread", "Best Spread"]:
        out[c] = out[c].map(lambda x: f"{x:+.1f}" if pd.notna(x) else "—")
    out["Best ML"] = out["Best ML"].map(lambda x: f"{int(round(x)):+d}" if pd.notna(x) else "—")
    out["Spread Disagreement"] = out["Spread Disagreement"].map(lambda x: f"{x:.1f} pts" if pd.notna(x) else "—")
    for c in ["Away AP", "Home AP"]:
        out[c] = out[c].map(lambda x: f"#{int(x)}" if pd.notna(x) and 1 <= x <= 25 else "—")
    out["Data Confidence"] = out["Data Confidence"].map(lambda x: f"{x:.0f}/100" if pd.notna(x) else "—")
    return out


def render_slates_by_date(board: pd.DataFrame, report) -> None:
    record = daily_ml_record(board)
    if record:
        st.markdown(f"**{record}**")
    st.markdown('<div class="cbb-kicker">SLATE DISCOVERY</div>', unsafe_allow_html=True)
    st.markdown('<div class="section-title">Filter this slate</div>', unsafe_allow_html=True)
    st.markdown('<div class="slate-filter-note">Filters change only what is displayed. The published forecast stays fixed. Sportsbook information is shown for comparison.</div>', unsafe_allow_html=True)

    teams = sorted(set(board.get("Home Team", pd.Series(dtype=str)).astype(str)).union(set(board.get("Away Team", pd.Series(dtype=str)).astype(str))))
    st.caption("Choose every filter you want, then press GO once to update the slate.")
    with st.form("cbb_game_filters", clear_on_submit=False, border=False):
        c1, c2, c3, c4 = st.columns(4)
        with c1:
            selected_teams = st.multiselect("Teams", teams, placeholder="All teams")
        with c2:
            ranking_mode = st.selectbox("AP ranking", RANK_FILTERS, help="Uses published AP rankings in the game-context data when available.")
        with c3:
            confidence_floor = st.slider("Minimum model win chance", 50, 95, 50, 1)
        with c4:
            sort_by = st.selectbox("Sort games by", SORT_OPTIONS, help=SORT_HELP)

        c5, c6, c7, c8 = st.columns([1.15, 1, 1, 1.35])
        with c5:
            ml_enabled = st.toggle("Filter best ML price", value=False, help="Uses the best currently tracked sportsbook moneyline on the model's straight-up pick.")
        with c6:
            ml_min = st.number_input("ML from", value=-350, step=25, help="Applied only when Filter best ML price is on.")
        with c7:
            ml_max = st.number_input("ML to", value=500, step=25, help="Applied only when Filter best ML price is on.")
        with c8:
            market_mode = st.selectbox("Sportsbook availability", MARKET_FILTERS)

        with st.expander("More filters"):
            a1, a2, a3 = st.columns(3)
            with a1:
                min_gap = st.slider("Minimum spread disagreement", 0.0, 15.0, 0.0, 0.5, help="Absolute difference between model fair spread and the current best spread for the model pick. Display-only research filter.")
            with a2:
                movement_mode = st.selectbox("Line movement", MOVE_FILTERS)
            with a3:
                min_quality = st.slider("Minimum data confidence", 0, 100, 0, 5)
            b1, b2, b3 = st.columns(3)
            with b1:
                verified_only = st.toggle("Verified player status only", value=False)
            with b2:
                d1_only = st.toggle("Division I matchups only", value=False)
            with b3:
                venue_mode = st.selectbox("Venue", ["All venues", "Neutral court only", "Campus / scheduled site only"])

        go_col, _ = st.columns([1, 5])
        with go_col:
            st.form_submit_button("GO", type="primary", use_container_width=True)

    try:
        filtered = filter_board(
            board,
            teams=selected_teams,
            ranking_mode=ranking_mode,
            min_win_probability=confidence_floor / 100.0,
            ml_range_enabled=ml_enabled,
            ml_min=int(ml_min),
            ml_max=int(ml_max),
            market_mode=market_mode,
            min_spread_gap=float(min_gap),
            movement_mode=movement_mode,
            min_data_quality=float(min_quality),
            verified_only=verified_only,
            d1_only=d1_only,
            venue_mode=venue_mode,
            sort_by=sort_by,
        )
    except ValueError as exc:
        st.error(str(exc))
        return

    market_covered = _market_coverage_count(filtered)
    ranked_count = _ranked_game_count(filtered)
    st.markdown(f'<div class="section-title">Matching games ({len(filtered)})</div>', unsafe_allow_html=True)
    st.caption(f"{ranked_count} include an AP Top 25 team · {market_covered} have a tracked spread or moneyline")
    if filtered.empty:
        st.info("No games match these filters. Widen the odds/ranking/confidence range or choose a different slate date.")
        return

    board_view = st.segmented_control(
        "Board view",
        ["Cards", "Matchup Explorer", "Public Money", "Model Insights"],
        default="Cards",
        label_visibility="collapsed",
        key="cbb_board_view",
    )
    limit_choice = st.segmented_control("Cards shown", ["Top 10", "Top 25", "All"], default="Top 25", label_visibility="collapsed")
    limit = {"Top 10": 10, "Top 25": 25, "All": len(filtered)}.get(limit_choice, 25)
    visible = filtered.head(limit)

    if board_view == "Matchup Explorer":
        st.markdown('<div class="sf-board-view-note">One matchup at a time: model card, team profiles, matchup battle, projected margin and sportsbook context.</div>', unsafe_allow_html=True)
        render_matchup_explorer(visible)
    elif board_view == "Public Money":
        st.markdown('<div class="sf-board-view-note">Market populations remain downstream observations. They are displayed beside the frozen model, never blended into it.</div>', unsafe_allow_html=True)
        cols = st.columns(2, gap="medium")
        for i, (_, row) in enumerate(visible.iterrows()):
            with cols[i % 2]:
                st.markdown(game_card_html(row), unsafe_allow_html=True)
                st.markdown(market_context_html(row), unsafe_allow_html=True)
    elif board_view == "Model Insights":
        st.markdown('<div class="sf-board-view-note">This view emphasizes the evidence behind the pick, matchup uncertainty and the conditions that could invalidate the model edge.</div>', unsafe_allow_html=True)
        cols = st.columns(2, gap="medium")
        for i, (_, row) in enumerate(visible.iterrows()):
            with cols[i % 2]:
                st.markdown(game_card_html(row), unsafe_allow_html=True)
                st.markdown(evidence_html(row), unsafe_allow_html=True)
    else:
        st.markdown(game_card_grid_html(visible, summary_frame=filtered), unsafe_allow_html=True)

    if limit < len(filtered):
        st.caption(f"Showing {limit} of {len(filtered)} matching games. Choose All to render the full filtered slate.")


def matchup_label(row: pd.Series) -> str:
    marker = " · N" if bool(row.get("Neutral Site", False)) else ""
    return f"#{int(row.get('_rank', 0))} {row.get('Away Team')} vs {row.get('Home Team')}{marker}"


def render_matchup_explorer(board: pd.DataFrame) -> None:
    st.markdown('<div class="cbb-kicker">GAME BREAKDOWN</div>', unsafe_allow_html=True)
    st.markdown('<div class="section-title">Matchup Explorer</div>', unsafe_allow_html=True)
    labels = {matchup_label(row): idx for idx, row in board.iterrows()}
    choice = st.selectbox("Select a matchup", list(labels.keys()))
    row = board.loc[labels[choice]]
    st.markdown(game_card_html(row), unsafe_allow_html=True)

    st.markdown('<div class="section-title">Team profiles</div>', unsafe_allow_html=True)
    st.markdown(team_profile_pair_html(row), unsafe_allow_html=True)
    st.markdown(matchup_battle_html(row), unsafe_allow_html=True)

    st.markdown('<div class="section-title">Team strength comparison</div>', unsafe_allow_html=True)
    st.plotly_chart(team_comparison_chart(row), use_container_width=True)

    st.markdown('<div class="section-title">Game projection</div>', unsafe_allow_html=True)
    from cbb_dashboard.intelligence import margin_swing_text
    pick = str(row.get("Model Pick") or "Model pick")
    home = str(row.get("Home Team") or "")
    projected_home_margin = pd.to_numeric(row.get("Projected Home Score"), errors="coerce") - pd.to_numeric(row.get("Projected Away Score"), errors="coerce")
    projected_pick_margin = projected_home_margin if pick == home else -projected_home_margin
    sim = st.columns(4)
    with sim[0]: metric_card("Projected winning margin", fmt_num(projected_pick_margin, 1, " pts"), f"{pick} perspective", "The model's projected score difference for the selected team.")
    with sim[1]: metric_card("Typical margin swing", margin_swing_text(row), "Bigger = more unpredictable", "How uncertain the projected winning margin is. Larger numbers mean the final margin can move farther from the projection.")
    with sim[2]: metric_card("Projected combined points", fmt_num(row.get("Projected Total"), 1), "Both teams combined", "The model's expected total points scored by both teams.")
    with sim[3]: metric_card("Projected game speed", fmt_num(row.get("Expected Pace"), 1), "Estimated possessions", "Estimated number of possessions. More possessions usually means a faster game.")

    st.markdown(market_context_html(row), unsafe_allow_html=True)

def team_rows(board: pd.DataFrame, team: str) -> pd.DataFrame:
    return board[(board["Home Team"].astype(str) == team) | (board["Away Team"].astype(str) == team)].copy()


def render_team_intelligence(board: pd.DataFrame) -> None:
    st.markdown('<div class="cbb-kicker">TEAM DOSSIER</div>', unsafe_allow_html=True)
    st.markdown('<div class="section-title">Team Intelligence</div>', unsafe_allow_html=True)
    teams = sorted(set(board["Home Team"].astype(str)).union(set(board["Away Team"].astype(str))))
    team = st.selectbox("Select team", teams)
    rows = team_rows(board, team)
    row = rows.sort_values("_rank").iloc[0]
    home = str(row.get("Home Team")) == team
    prefix = "Home" if home else "Away"
    opponent = str(row.get("Away Team" if home else "Home Team"))
    model_pick = str(row.get("Model Pick") or "")
    pick_note = "MODEL PICK" if model_pick == team else f"MODEL PREFERS {model_pick}"
    model_prob = pd.to_numeric(row.get("Win Probability"), errors="coerce")
    team_prob = model_prob if model_pick == team else (1 - model_prob if pd.notna(model_prob) else np.nan)
    st.markdown(f'<div class="team-dossier-hero"><div><span>{esc(pick_note)}</span><strong>{esc(team)}</strong><p>vs {esc(opponent)} · {"neutral court" if bool(row.get("Neutral Site",False)) else "scheduled site"}</p></div><div><span>CHANCE TO WIN</span><strong>{fmt_pct(team_prob)}</strong><p>According to the current model</p></div></div>', unsafe_allow_html=True)

    cols = st.columns(6)
    ppg = row.get(f"{prefix} PPG", row.get(f"{prefix} Points Per Game"))
    ppga = row.get(f"{prefix} PPG Allowed", row.get(f"{prefix} Points Allowed Per Game"))
    metrics = [
        ("Offense rating", row.get(f"{prefix} AdjO"), "higher is better", "Opponent-adjusted points scored per 100 possessions."),
        ("Defense rating", row.get(f"{prefix} AdjD"), "lower is better", "Opponent-adjusted points allowed per 100 possessions."),
        ("Overall rating", row.get(f"{prefix} AdjNet"), "higher is better", "Offense rating minus defense rating."),
        ("Schedule strength", row.get(f"V1.1 {prefix} D1 SOS", row.get(f"{prefix} SOS")), "higher = tougher", "How difficult the team's Division I schedule has been."),
        ("Points / game", ppg, "pregame average", "Average points scored per game before this matchup."),
        ("Points allowed / game", ppga, "pregame average", "Average points allowed per game before this matchup."),
    ]
    for col, (label, value, foot, tip) in zip(cols, metrics):
        with col: metric_card(label, fmt_num(value, 1), foot, tip)
    if pd.isna(pd.to_numeric(ppg, errors="coerce")) or pd.isna(pd.to_numeric(ppga, errors="coerce")):
        st.caption("Points-per-game averages are blank until the production board publishes true pregame values. Projected scores are never substituted for them.")

    st.markdown('<div class="section-title">Head-to-head profile</div>', unsafe_allow_html=True)
    st.markdown(team_profile_pair_html(row, focus_team=team), unsafe_allow_html=True)
    st.markdown(matchup_battle_html(row, focus_team=team), unsafe_allow_html=True)

    st.markdown('<div class="section-title">Why the model likes its pick — and what could go wrong</div>', unsafe_allow_html=True)
    if model_pick != team:
        st.info(f"The current model pick is {model_pick}. The reasons below explain that selection; use the team comparison above to see how {team} could outperform it.")
    st.markdown(evidence_html(row), unsafe_allow_html=True)
    st.markdown(market_context_html(row), unsafe_allow_html=True)
    st.plotly_chart(team_comparison_chart(row), use_container_width=True)

    st.markdown('<div class="section-title">Slate game context</div>', unsafe_allow_html=True)
    st.dataframe(format_board_for_table(rows), use_container_width=True, hide_index=True)

def _market_table(board: pd.DataFrame) -> pd.DataFrame:
    research = market_research_frame(board)
    if research.empty:
        return research
    out = pd.DataFrame({
        "Away Team": board.get("Away Team"),
        "Home Team": board.get("Home Team"),
        "Model Pick": board.get("Model Pick"),
        "Model Win Probability": board.get("Win Probability"),
        "Model Spread": board.get("Fair Spread For Pick",board.get("Fair Spread")),
        "Betting Crowd": board.get("Betting Label", pd.Series("", index=board.index)),
        "Betting Read": board.apply(betting_crowd_read, axis=1),
        "Line Move Toward": research.get("Line Move Toward"),
        "Line Move Points": research.get("Line Move Points"),
        "Opening Home Spread": research.get("Opening Home Spread"),
        "Current Home Spread": research.get("Current Home Spread"),
        "Decision Home Spread": research.get("Decision Home Spread"),
        "Closing Home Spread": research.get("Closing Home Spread"),
        "Model-Market Gap": research.get("Model-Market Gap"),
        "Book Agreement": research.get("Book Agreement"),
        "Market Provider": research.get("Market Provider"),
    })
    out["Model Win Probability"] = pd.to_numeric(out["Model Win Probability"], errors="coerce").map(lambda x: f"{x:.1%}" if pd.notna(x) else "—")
    for c in ["Model Spread", "Opening Home Spread", "Current Home Spread", "Decision Home Spread", "Closing Home Spread"]:
        out[c] = pd.to_numeric(out[c], errors="coerce").map(lambda x: f"{x:+.1f}" if pd.notna(x) else "—")
    out["Line Move Points"] = pd.to_numeric(out["Line Move Points"], errors="coerce").map(lambda x: f"{x:.1f}" if pd.notna(x) else "—")
    out["Model-Market Gap"] = pd.to_numeric(out["Model-Market Gap"], errors="coerce").map(lambda x: f"{x:+.1f} pts" if pd.notna(x) else "—")
    return out


def render_market_terminal(board: pd.DataFrame, market_snapshots: pd.DataFrame, market_error: str | None, allow_download: bool = False) -> None:
    st.markdown('<div class="cbb-kicker">BETTING MARKET INTELLIGENCE</div>', unsafe_allow_html=True)
    st.markdown('<div class="section-title">Market Terminal</div>', unsafe_allow_html=True)
    st.markdown('<div class="firewall-note"><strong>Market firewall:</strong> sportsbook lines and betting-crowd context are downstream information only. They never change the published prediction.</div>', unsafe_allow_html=True)

    if market_error:
        st.info("Market storage is not ready on this deployment yet. The model board remains fully available. Run the latest Market Terminal Supabase migration from the setup notes to enable persistent market intelligence.")

    research = market_research_frame(board)
    crowd_reads = board.apply(betting_crowd_read, axis=1) if not board.empty else pd.Series(dtype=str)
    crowd_covered = int(crowd_reads.fillna("").astype(str).str.strip().ne("").sum()) if not crowd_reads.empty else 0
    line_series = pd.to_numeric(research.get("Current Home Spread", pd.Series(dtype=float)), errors="coerce") if not research.empty else pd.Series(dtype=float)
    line_covered = int(line_series.notna().sum()) if not line_series.empty else 0
    spotlight = int(research.get("Market Spotlight", pd.Series(False, index=research.index)).fillna(False).astype(bool).sum()) if not research.empty else 0
    moved = pd.to_numeric(research.get("Line Move Points", pd.Series(dtype=float)), errors="coerce") if not research.empty else pd.Series(dtype=float)
    biggest_move = float(moved.max()) if not moved.empty and moved.notna().any() else np.nan

    sharp_series = board.get("Betting Sharp Side", pd.Series("", index=board.index)).fillna("").astype(str).str.strip() if not board.empty else pd.Series(dtype=str)
    sharp_covered = int(sharp_series.ne("").sum()) if not sharp_series.empty else 0

    cols = st.columns(5)
    with cols[0]: metric_card("Games with lines", f"{line_covered}/{len(board)}", "sportsbook spread available")
    with cols[1]: metric_card("Games with crowd read", f"{crowd_covered}/{len(board)}", "owner-authorized qualitative betting context", "Raw Owls Insight ticket and handle percentages remain owner-only. Public visitors see only a plain-English summary.")
    with cols[2]: metric_card("Sharp-money reads", f"{sharp_covered}/{len(board)}", "dollars heavier than ticket share", "A sharp-money read is a betting-flow signal, not proof of bettor identity and not a model input.")
    with cols[3]: metric_card("Market Spotlights", f"{spotlight}", "ranked conference Saturday-night games")
    with cols[4]: metric_card("Biggest line move", fmt_num(biggest_move,1," pts"), "first saved/opening → current")

    spotlight_board = board[board.apply(lambda r: context_flags(r)["spotlight"], axis=1)].copy()
    if not spotlight_board.empty:
        st.markdown('<div class="section-title">Market Spotlight</div>', unsafe_allow_html=True)
        st.caption("High-attention context only: ranked vs ranked, conference, Saturday and prime time. This tag never changes the model projection.")
        st.markdown(game_card_grid_html(spotlight_board), unsafe_allow_html=True)

    if line_covered == 0 and crowd_covered == 0:
        st.markdown('<div class="section-title">Market feed</div>', unsafe_allow_html=True)
        st.info("No market intelligence has been published for this slate yet. Admin can refresh Owls Insight for sportsbook lines plus owner-only betting splits and public plain-English commentary.")
    else:
        c1, c2 = st.columns(2)
        with c1:
            st.markdown('<div class="section-title">Line movers</div>', unsafe_allow_html=True)
            line = research.copy()
            line["Line Move Points"] = pd.to_numeric(line.get("Line Move Points"), errors="coerce")
            line = line[line["Line Move Points"].notna()].copy()
            if line.empty:
                st.caption("Line movement appears after another sportsbook observation is captured or an explicit opener is backfilled.")
            else:
                cols_show = [c for c in ["Away Team","Home Team","Line Move Toward","Line Move Points","Opening Home Spread","Current Home Spread","Market Provider"] if c in line.columns]
                st.dataframe(line.sort_values("Line Move Points", ascending=False)[cols_show].head(10), use_container_width=True, hide_index=True)
        with c2:
            st.markdown('<div class="section-title">Sportsbook agreement</div>', unsafe_allow_html=True)
            books = research.copy()
            books["Book Spread Range"] = pd.to_numeric(books.get("Book Spread Range"), errors="coerce")
            books = books[books["Book Spread Range"].notna()].copy()
            if books.empty:
                st.caption("Cross-book spread comparison is not available for this slate yet.")
            else:
                cols_show = [c for c in ["Away Team","Home Team","Book Agreement","Book Spread Range","Current Home Spread","Market Provider"] if c in books.columns]
                st.dataframe(books.sort_values("Book Spread Range", ascending=False)[cols_show].head(10), use_container_width=True, hide_index=True)

        st.markdown('<div class="section-title">Betting crowd read</div>', unsafe_allow_html=True)
        crowd_rows = []
        for _, row in board.iterrows():
            read = betting_crowd_read(row)
            if read:
                crowd_rows.append({
                    "Away Team": row.get("Away Team"),
                    "Home Team": row.get("Home Team"),
                    "Model Pick": row.get("Model Pick"),
                    "Betting Crowd": row.get("Betting Label"),
                    "Sharp Money": row.get("Betting Sharp Side") or "—",
                    "Sharp Read": row.get("Betting Sharp Confidence") or "—",
                    "What it means": read,
                })
        if not crowd_rows:
            st.info("No public betting-crowd commentary has been published for this slate. Raw Owls Insight percentages are never exposed on the public site.")
        else:
            st.dataframe(pd.DataFrame(crowd_rows), use_container_width=True, hide_index=True)

    st.markdown('<div class="section-title">Model vs market</div>', unsafe_allow_html=True)
    st.caption("Largest differences between the production model spread and the saved decision-time sportsbook spread. Betting splits do not alter this calculation.")
    gap = research.copy()
    gap["Model-Market Gap"] = pd.to_numeric(gap.get("Model-Market Gap"), errors="coerce")
    gap = gap[gap["Model-Market Gap"].notna()].copy()
    if gap.empty:
        st.caption("No decision-time sportsbook spread is stored for this slate yet.")
    else:
        gap["Absolute Gap"] = gap["Model-Market Gap"].abs()
        gap_cols = [c for c in ["Away Team","Home Team","Model Pick","Model Spread","Decision Line For Model Pick","Model-Market Gap","Market Provider"] if c in gap.columns]
        st.dataframe(gap.sort_values("Absolute Gap", ascending=False)[gap_cols].head(10), use_container_width=True, hide_index=True)

    st.markdown('<div class="section-title">All games — model + market</div>', unsafe_allow_html=True)
    st.dataframe(_market_table(board), use_container_width=True, hide_index=True)

    with st.expander("Research dataset: ranked conference prime-time hypothesis", expanded=False):
        st.markdown("The site collects context needed to test the high-attention-game hypothesis after controlling for the model's expected margin and team strength. Raw owner-only betting percentages are intentionally excluded from this public export.")
        public_export = _market_table(board)
        st.dataframe(public_export, use_container_width=True, hide_index=True)
        if allow_download:
            st.download_button("Download public-safe research CSV", public_export.to_csv(index=False).encode("utf-8"), file_name="cbb_market_research_public_safe.csv", mime="text/csv")


def render_performance_lab(records: list[dict[str, Any]]) -> None:
    st.markdown('<div class="cbb-kicker">HOW THE MODEL HAS PERFORMED</div>', unsafe_allow_html=True)
    st.markdown('<div class="section-title">Performance Lab</div>', unsafe_allow_html=True)
    st.markdown('<div class="firewall-note"><strong>Results only:</strong> this page measures past predictions. It never changes future predictions.</div>', unsafe_allow_html=True)
    graded_records = [r for r in records if r.get("grading_json")]
    champion_records = [r for r in graded_records if str(r.get("model_version") or "").upper() == "1.1.4"]
    scoped = champion_records if champion_records else graded_records
    scope_label = "V1.1.4 production model" if champion_records else "Historical published archive (production-model results not yet published)"
    st.caption(scope_label)
    agg = aggregate_metrics(scoped)
    if not agg.get("games"):
        st.info("No graded games are available yet.")
        return

    cols = st.columns(4)
    with cols[0]: metric_card("Games graded", f"{int(agg.get('games',0)):,}", "Division I matchups", "Games where both teams are Division I and an official final score was available.")
    with cols[1]: metric_card("Winner accuracy", fmt_pct(agg.get("winner_accuracy")), "How often the picked team won")
    with cols[2]: metric_card("Average margin miss", fmt_num(agg.get("margin_mae"), 2, " pts"), "Lower is better", "Average number of points the projected winning margin missed the actual final margin by.")
    with cols[3]: metric_card("Average total-points miss", fmt_num(agg.get("total_mae"), 2, " pts"), "Lower is better", "Average number of points the projected combined score missed the actual combined score by.")

    with st.expander("Advanced probability checks", expanded=False):
        st.caption("These are technical ways to test whether the model's confidence percentages are trustworthy. Lower is better for both.")
        c1, c2 = st.columns(2)
        with c1: metric_card("Probability error (Brier score)", fmt_num(agg.get("brier"), 3), "Lower is better", "Measures how close predicted win probabilities were to actual results. Confident wrong picks are penalized.")
        with c2: metric_card("Confidence penalty (log loss)", fmt_num(agg.get("log_loss"), 3), "Lower is better", "Penalizes incorrect predictions more heavily when the model was very confident.")

    hist = history_frame(scoped)
    buckets = confidence_buckets(scoped)
    topk = top_k_summary(scoped)
    if not hist.empty:
        st.plotly_chart(performance_trend(hist), use_container_width=True)
    c1, c2 = st.columns([1.35, 1])
    with c1:
        if not buckets.empty:
            st.plotly_chart(calibration_chart(buckets), use_container_width=True)
    with c2:
        st.markdown('<div class="section-title">How the strongest picks performed</div>', unsafe_allow_html=True)
        if not topk.empty:
            display = topk.copy()
            display["Accuracy"] = display["Accuracy"].map(lambda x: f"{x:.1%}" if pd.notna(x) else "—")
            st.dataframe(display, use_container_width=True, hide_index=True)

    st.markdown('<div class="section-title">Past slates</div>', unsafe_allow_html=True)
    if not hist.empty:
        columns = [c for c in ["Slate Date", "Games", "Winner Accuracy", "Margin MAE", "Total MAE"] if c in hist.columns]
        display_hist = hist[columns].copy().rename(columns={"Margin MAE":"Average Margin Miss", "Total MAE":"Average Total Miss"})
        if "Winner Accuracy" in display_hist.columns:
            display_hist["Winner Accuracy"] = display_hist["Winner Accuracy"].map(lambda x: f"{x:.1%}" if pd.notna(x) else "—")
        st.dataframe(display_hist.sort_values("Slate Date", ascending=False), use_container_width=True, hide_index=True)

def render_model_guide(compact: bool = False) -> None:
    if not compact:
        st.markdown('<div class="cbb-kicker">HOW TO READ THE SITE</div>', unsafe_allow_html=True)
        st.markdown('<div class="section-title">Plain-English Guide</div>', unsafe_allow_html=True)
    st.markdown(
        """
The site is built to answer four simple questions: **Who does the model like? By how much? Why? What could go wrong?**

**Model spread** — the point spread implied by the model's projected score. A negative number means the selected team is favored by that many points.

**Model-implied odds** — American odds that match the model's win probability. These are **not** sportsbook odds.

**Data confidence** — a 0–100 score for how complete and reliable the inputs are. Higher is better.

**Player status** — whether player availability was verified before the game. If it says “not verified,” late injury or lineup news is a meaningful risk.

**Offense rating** — opponent-adjusted scoring efficiency. Higher is better.

**Defense rating** — opponent-adjusted points allowed. Lower is better.

**Overall rating** — offense rating minus defense rating. Higher is better.

**Schedule strength** — how difficult the team's Division I schedule has been. Higher means tougher competition.

**Typical margin swing** — how unpredictable the game's final margin is around the projection. Bigger means more uncertainty.

**Sportsbook comparison** — shown only when a pregame sportsbook line was saved. It is display-only and never changes the production prediction.

**ML** — moneyline / straight-up winner. The model gets an ML win when it picked the team that won the game.

**Spread** — graded only against a saved pregame or taken sportsbook spread. The closing line is tracked separately and never substituted for the line that was actually available.
        """
    )
    st.markdown('<div class="section-title">How to read sportsbook intelligence</div>', unsafe_allow_html=True)
    st.markdown(
        """
**Betting splits** — when a validated Owls snapshot exists, public game cards show the percentage of tickets and money on the relevant spread, moneyline and total. Missing or invalid split data is shown as unavailable rather than estimated.

**Money vs. bets** — when the share of dollars on one side is larger than its share of individual bets, the average wager on that side is larger.

**Sharp-money signal** — the dashboard flags a possible sharp-money side only when the dollar share is meaningfully heavier than the ticket share. Agreement across multiple split sources is stronger than a one-book signal. This can indicate larger or more informed wagers, but it does not prove who placed the bets and it is never fed into the production model.

**Line move** — how the sportsbook spread changed from the first saved/opening number to the latest saved number. With live Owls Insight polling, the first saved observation becomes our tracked opening unless an explicit opener is stored.

**Reverse movement** — most tickets favor one team while the spread moves toward the other team. It is a market-disagreement flag, not an automatic bet signal.

**Market Spotlight** — a research context tag for ranked-vs-ranked, in-conference, Saturday prime-time games. The model is not adjusted because of this tag.

**Decision line** — the pregame sportsbook spread closest to the model run / decision point. This is the line used for ATS grading when available.

**Closing line** — the last valid pregame line. It is stored separately to measure closing-line value and is never substituted for the decision line when grading ATS.

**Model vs market gap** — the difference between the projected spread and the decision-time sportsbook spread. It is descriptive until enough historical market data exists to validate a betting rule.
        """
    )

    st.markdown('<div class="section-title">Why some technical metrics are hidden</div>', unsafe_allow_html=True)
    st.markdown(
        """
The public cards intentionally hide development terminology, raw model field names and statistical abbreviations that do not help a bettor make a quick decision. Technical probability checks such as Brier score and log loss remain available inside the **Advanced probability checks** section of the Performance Lab, with definitions.
        """
    )

def render_admin_studio(store: SupabaseSlateStore | None, access, records: list[dict[str, Any]]) -> None:
    st.markdown('<div class="cbb-kicker">OWNER WORKFLOW</div>', unsafe_allow_html=True)
    st.markdown('<div class="section-title">Publishing Studio</div>', unsafe_allow_html=True)
    st.markdown('<div class="intel-callout"><strong>Admin-only workflow.</strong> Uploads and market refreshes remain private to this session until you explicitly publish. Public visitors never receive file-upload or refresh controls.</div>', unsafe_allow_html=True)
    if store is None:
        st.error("Supabase is not configured. Add the database secrets before publishing.")
        return
    if not access.authorized:
        st.error("This authenticated account is not authorized to publish.")
        return

    board_tab, grade_tab, market_tab, health_tab = st.tabs(["Publish Board", "Publish Grading", "Market Data", "Storage Health"])
    actor = audit_actor(access.email)

    with board_tab:
        st.markdown("#### Publish a CBB production / compatible historical decision board")
        board_upload = st.file_uploader("CBB decision-board CSV", type=["csv"], key="admin_board_upload")
        if board_upload is not None:
            try:
                candidate, report = normalize_board(read_csv(board_upload))
                st.success(f"Validated V{report.model_version} • {report.slate_date} • {report.rows} games • {report.d1_games} Division I games")
                st.dataframe(format_board_for_table(candidate.head(20)), use_container_width=True, hide_index=True)
                confirm = st.checkbox("I reviewed this board and authorize publication.", key="confirm_board_publish")
                if st.button("Publish decision board", type="primary", disabled=not confirm):
                    with st.spinner("Publishing board..."):
                        saved = store.publish_board(candidate, report, board_upload.name, actor)
                    st.success(f"Published {report.slate_date} revision {saved.get('revision',1)}.")
                    st.cache_data.clear()
                    st.rerun()
            except (DataValidationError, StorageOperationError, StorageConfigurationError) as exc:
                st.error(str(exc))
            except Exception as exc:
                st.error(f"Board publication failed safely: {type(exc).__name__}")

    with grade_tab:
        st.markdown("#### Publish completed-slate grading")
        grade_upload = st.file_uploader("CBB graded-board CSV", type=["csv"], key="admin_grade_upload")
        if grade_upload is not None:
            try:
                graded, report = normalize_graded_board(read_csv(grade_upload))
                eligible = int(graded.get("Primary Evaluation Eligible", graded.get("D1 Evaluation Eligible", pd.Series(False, index=graded.index))).fillna(False).astype(bool).sum())
                st.success(f"Validated grading • {report.slate_date} • {eligible} primary evaluation games")
                preview_cols = [c for c in ["Rank","Away Team","Home Team","Model Pick","Actual Winner","Model Winner Correct","Absolute Margin Error","V1.0.1 Baseline Winner Correct","V1.0.1 Baseline Absolute Margin Error"] if c in graded.columns]
                st.dataframe(graded[preview_cols].head(30), use_container_width=True, hide_index=True)
                confirm = st.checkbox("I reviewed these final scores and authorize grading publication.", key="confirm_grade_publish")
                if st.button("Publish grading", type="primary", disabled=not confirm):
                    with st.spinner("Publishing grading..."):
                        store.publish_grading(graded, report, grade_upload.name, actor)
                    st.success(f"Published grading for {report.slate_date}.")
                    st.cache_data.clear()
                    st.rerun()
            except (DataValidationError, StorageOperationError, StorageConfigurationError) as exc:
                st.error(str(exc))
            except Exception as exc:
                st.error(f"Grading publication failed safely: {type(exc).__name__}")

    with market_tab:
        st.markdown("#### Refresh / publish market intelligence")
        st.caption("Market data is downstream only. It cannot change the published prediction. Decision-time lines grade ATS; closing lines are retained separately for CLV.")
        if not records:
            st.info("Publish at least one decision board before adding market data.")
        else:
            market_dates = [str(r.get("slate_date")) for r in records if r.get("slate_date")]
            market_date = st.selectbox("Published slate for market data", market_dates, key="admin_market_date")
            market_record = next((r for r in records if str(r.get("slate_date")) == market_date), None)
            market_board = pd.DataFrame()
            if market_record:
                try:
                    market_board, _ = normalize_board(SupabaseSlateStore.board_frame(market_record))
                except Exception as exc:
                    st.error(f"Selected board could not be loaded: {exc}")

            owls_key = optional_secret("OWLS_INSIGHT_API_KEY")
            owls_odds_books = str(secret(
                "OWLS_INSIGHT_ODDS_BOOKS",
                "pinnacle,circa,draftkings,fanduel,betmgm,caesars,bet365,hardrock,westgate,wynn,south_point,stations",
            ) or "")
            owls_reference = str(secret("OWLS_INSIGHT_REFERENCE_BOOKMAKER", "draftkings") or "draftkings")
            st.markdown("##### Owls Insight sportsbook odds — sole production provider")
            if not owls_key:
                st.info("OWLS_INSIGHT_API_KEY is not configured. Add the full key to Streamlit Secrets before refreshing sportsbook lines or betting splits.")
            elif market_board.empty:
                st.info("The selected board could not be loaded, so market data cannot be refreshed yet.")
            else:
                st.success("Owls Insight is configured as the sole production market-data provider for sportsbook odds and the private raw betting-split archive.")
                st.caption("Sportsbook odds remain downstream only. DraftKings is the default reference line; Pinnacle/Circa and the broader returned book set are retained as market-comparison diagnostics.")
                owls_odds_role = st.selectbox(
                    "How should this sportsbook snapshot be used?",
                    ["observed", "open", "decision", "close"],
                    key="owls_odds_snapshot_role",
                    help="Observed builds line history only. Decision is the explicit pre-tip ATS grading line. Close is the explicit pre-tip CLV line. Roles are never promoted automatically.",
                )
                if st.button("Refresh Owls sportsbook lines", type="primary", key="refresh_owls_market_odds"):
                    try:
                        store.check_market_access(admin=True)
                        cfg = OwlsInsightOddsConfig(
                            api_key=owls_key,
                            books=owls_odds_books,
                            reference_bookmaker=owls_reference,
                        )
                        with st.spinner("Refreshing Owls sportsbook spreads, moneylines, totals and cross-book agreement..."):
                            snapshots, _, health = OwlsInsightOddsProvider(cfg).refresh(
                                market_board,
                                snapshot_role=owls_odds_role,
                            )
                            snapshot_count = store.publish_market_records(market_records(snapshots, actor)) if not snapshots.empty else 0
                        st.success(
                            f"Owls sportsbook refresh complete: {health.get('mapped_games',0)}/{health.get('board_games',0)} games mapped • "
                            f"{snapshot_count} snapshot rows • role={owls_odds_role}."
                        )
                        returned = [str(x) for x in (health.get("books_returned") or []) if str(x).strip()]
                        available = [str(x) for x in (health.get("available_books") or []) if str(x).strip()]
                        if returned:
                            st.caption(f"Books returned: {', '.join(returned)}")
                        elif available:
                            st.caption(f"Owls reports these books as available for this request: {', '.join(available)}")
                        freshness = health.get("freshness") or {}
                        if freshness:
                            age = freshness.get("ageSeconds")
                            stale = bool(freshness.get("stale"))
                            st.caption(f"Owls feed freshness: age={age if age is not None else '—'}s • stale={'yes' if stale else 'no'}")
                            if stale:
                                st.warning("Owls marked the returned odds feed as stale. The snapshot was stored with its provider timestamp; review freshness before using it as a decision or close line.")
                        rate = health.get("rate") or {}
                        if rate.get("remaining_month") or rate.get("remaining_minute"):
                            st.caption(f"Owls API requests remaining — minute: {rate.get('remaining_minute') or '—'} • month: {rate.get('remaining_month') or '—'}")
                        if health.get("unmatched_game_ids"):
                            st.warning(f"{len(health['unmatched_game_ids'])} published game(s) could not be matched to the current Owls NCAAB odds feed. No market line was fabricated for them.")
                        if health.get("reference_fallback_games"):
                            st.caption(f"DraftKings/the configured reference book was unavailable for {len(health['reference_fallback_games'])} game(s); the actual fallback sportsbook is preserved in each Source Label.")
                        st.cache_data.clear()
                    except (MarketDataError, StorageOperationError, StorageConfigurationError) as exc:
                        st.error(str(exc))
                    except Exception as exc:
                        st.error(f"Owls Insight sportsbook refresh failed safely: {type(exc).__name__}")
            st.markdown("##### Owls Insight live splits + private archive — owner view")
            if owls_key and not market_board.empty:
                st.success("Owls Insight is configured. Every live capture appends raw DraftKings/Circa ticket and handle splits plus sharp-money diagnostics to the private Supabase archive. Public game cards can render only the latest validated ticket/money percentages through a narrow server-side projection; raw rows and sharp diagnostics remain private.")

                def run_owls_live_refresh(target_date: str, target_board: pd.DataFrame, publish_public: bool, key_suffix: str, show_preview: bool = True, capture_trigger: str = "manual") -> dict[str, Any]:
                    store.check_owner_splits_access()
                    cfg = OwlsInsightConfig(api_key=owls_key)
                    provider = OwlsInsightSplitsProvider(cfg)
                    with st.spinner(f"Capturing live Owls Insight splits for {target_date} and matching games..."):
                        split_snapshots, split_health = provider.refresh(target_board, slate_date=target_date)
                    mapped = int(split_health.get("mapped_games", 0))
                    covered = int(split_health.get("split_games", 0))
                    if split_snapshots.empty:
                        st.warning(f"Owls Insight returned no usable live split rows for {target_date}: {mapped}/{len(target_board)} games mapped, 0 games with parsed splits.")
                    else:
                        split_snapshots = annotate_sharp_money_signals(split_snapshots, target_board)
                        owner_records = market_records(split_snapshots, actor)
                        for record in owner_records:
                            record["capture_trigger"] = capture_trigger
                        raw_count = store.publish_owner_split_records(owner_records)
                        public_notes = derive_public_betting_notes(target_board, split_snapshots)
                        note_count = store.publish_public_betting_notes(public_notes, actor=actor) if publish_public else 0
                        sharp_games = len({str(x.get("game_id") or "") for x in public_notes if x.get("betting_sharp_side")})
                        sharp_consensus = len({str(x.get("game_id") or "") for x in public_notes if x.get("betting_sharp_signal") == "sharp_consensus"})
                        public_status = f"{note_count} public plain-English reads updated" if publish_public else "public commentary left unchanged"
                        st.success(f"Live Owls snapshot archived for {target_date}: {mapped}/{len(target_board)} games mapped • {covered} games with splits • {sharp_games} games with a sharp-money read ({sharp_consensus} cross-book) • {raw_count} private history rows written • {public_status}.")
                        if show_preview:
                            preview_cols = [c for c in ["Game ID","Provider Game ID","Sportsbook Scope","Snapshot Time UTC","Market Type","Home Ticket %","Away Ticket %","Home Money %","Away Money %","Over Ticket %","Under Ticket %","Over Money %","Under Money %","Ticket Leader","Money Leader","Sharp Side","Sharp Gap Pts","Sharp Strength","Sharp Signal","Sharp Read"] if c in split_snapshots.columns]
                            st.caption("Owner-only diagnostics — ticket/handle percentages and row-level sharp reads are private. Sharp Gap Pts is money share minus ticket share on the flagged side; these are dashboard heuristics, not production-model inputs.")
                            st.dataframe(split_snapshots[preview_cols].tail(120), use_container_width=True, hide_index=True)
                            if public_notes:
                                public_preview = pd.DataFrame(public_notes).rename(columns={
                                    "game_id":"Game ID", "betting_label":"Public label", "betting_note":"Public wording",
                                    "betting_public_side":"Ticket side", "betting_money_side":"Money side",
                                    "betting_sharp_side":"Sharp-money side", "betting_sharp_confidence":"Sharp confidence",
                                })
                                st.caption("Public-safe output preview — no ticket or handle percentages are included below.")
                                st.dataframe(public_preview[[c for c in ["Game ID","Public label","Ticket side","Money side","Sharp-money side","Sharp confidence","Public wording"] if c in public_preview.columns]], use_container_width=True, hide_index=True)
                            st.download_button(
                                "Download this owner-only live split snapshot",
                                split_snapshots.to_csv(index=False).encode("utf-8"),
                                file_name=f"owls_owner_live_splits_{target_date}.csv",
                                mime="text/csv",
                                key=f"download_owner_owls_refresh_{key_suffix}",
                            )
                        st.cache_data.clear()
                    if split_health.get("empty_games"):
                        st.caption(f"Mapped games without a usable split market: {len(split_health['empty_games'])}.")
                    rate = split_health.get("rate") or {}
                    if rate.get("remaining_month") or rate.get("remaining_minute"):
                        st.caption(f"Owls API requests remaining — minute: {rate.get('remaining_minute') or '—'} • month: {rate.get('remaining_month') or '—'}")
                    return split_health

                selected_day = pd.to_datetime(market_date, errors="coerce")
                owls_today = pd.Timestamp.now(tz="America/New_York").date()
                live_mode = bool(pd.notna(selected_day) and selected_day.date() == owls_today)
                if live_mode:
                    st.caption("Live archive mode. Each capture is saved permanently in the private owner table; repeating captures through the day builds our own historical ticket/handle and sharp-money dataset.")
                else:
                    st.caption("Owls does not currently provide usable historical NCAAB public-betting splits through its archive. Past slates can only show split snapshots that we captured live and saved ourselves.")

                auto_archive = st.toggle(
                    "Auto-archive stale live splits on Admin Studio refresh",
                    value=True,
                    disabled=not live_mode,
                    help="When this Admin Studio page reruns, the site captures a fresh Owls snapshot only if our last private archive write is at least 15 minutes old. This is session-driven archival, not a background scheduler.",
                    key="owls_auto_archive_live",
                )
                if live_mode and auto_archive:
                    try:
                        now_utc = pd.Timestamp.now(tz="UTC")
                        latest_capture = store.latest_owner_split_capture_time(market_date)
                        latest_ts = pd.to_datetime(latest_capture, utc=True, errors="coerce") if latest_capture else pd.NaT
                        archive_stale = pd.isna(latest_ts) or (now_utc - latest_ts) >= pd.Timedelta(minutes=15)
                        attempt_key = f"owls_auto_archive_attempt_{market_date}"
                        last_attempt = pd.to_datetime(st.session_state.get(attempt_key), utc=True, errors="coerce")
                        session_ready = pd.isna(last_attempt) or (now_utc - last_attempt) >= pd.Timedelta(minutes=15)
                        if archive_stale and session_ready:
                            st.session_state[attempt_key] = now_utc.isoformat()
                            run_owls_live_refresh(market_date, market_board, True, "auto", show_preview=False, capture_trigger="auto_admin")
                        elif pd.notna(latest_ts):
                            age_mins = max(0, int((now_utc - latest_ts).total_seconds() // 60))
                            st.caption(f"Private Owls archive is current — last database write was about {age_mins} minute(s) ago.")
                    except (MarketDataError, StorageOperationError, StorageConfigurationError) as exc:
                        st.warning(f"Automatic Owls archive capture skipped: {exc}")
                    except Exception as exc:
                        st.warning(f"Automatic Owls archive capture skipped safely: {type(exc).__name__}")

                if st.button("Capture live Owls betting splits now", key="refresh_owls_splits", disabled=not live_mode):
                    try:
                        run_owls_live_refresh(market_date, market_board, True, "manual", show_preview=True, capture_trigger="manual_admin")
                    except (MarketDataError, StorageOperationError, StorageConfigurationError) as exc:
                        st.error(str(exc))
                    except Exception as exc:
                        st.error(f"Owls Insight live split refresh failed safely: {type(exc).__name__}")

                with st.expander("Private Owls split history", expanded=False):
                    try:
                        store.check_owner_splits_access()
                        private_rows = store.list_owner_split_snapshots(slate_date=market_date, limit=10000)
                        if not private_rows:
                            st.caption("No private Owls split snapshots are stored for this slate yet. For current slates, leave auto-archive enabled or use the capture button above.")
                        else:
                            private_frame = snapshots_frame(private_rows)
                            # Older rows created before v1.4.7 may not have persisted sharp columns.
                            if "Sharp Side" not in private_frame.columns or private_frame["Sharp Side"].fillna("").astype(str).str.strip().eq("").all():
                                private_frame = annotate_sharp_money_signals(private_frame, market_board)
                            snap_time = pd.to_datetime(private_frame["Snapshot Time UTC"], utc=True, errors="coerce")
                            first_snap = snap_time.min()
                            last_snap = snap_time.max()
                            unique_times = int(snap_time.dropna().nunique())
                            books = sorted({str(x) for x in private_frame.get("Sportsbook Scope", pd.Series(dtype=str)).dropna().astype(str) if str(x).strip()})
                            st.caption(f"Archive: {len(private_frame):,} market rows • {unique_times} provider snapshot time(s) • books: {', '.join(books) or '—'} • first: {first_snap.isoformat() if pd.notna(first_snap) else '—'} • latest: {last_snap.isoformat() if pd.notna(last_snap) else '—'}")
                            cols = [c for c in ["Game ID","Sportsbook Scope","Snapshot Time UTC","Market Type","Home Ticket %","Away Ticket %","Home Money %","Away Money %","Over Ticket %","Under Ticket %","Over Money %","Under Money %","Ticket Leader","Money Leader","Sharp Side","Sharp Gap Pts","Sharp Strength","Sharp Signal","Sharp Read","Capture Trigger"] if c in private_frame.columns]
                            st.dataframe(private_frame[cols].tail(250), use_container_width=True, hide_index=True)
                            st.download_button("Download private Owls split history CSV", private_frame.to_csv(index=False).encode("utf-8"), file_name=f"owls_private_split_history_{market_date}.csv", mime="text/csv", key="download_owner_owls_splits")
                    except (StorageOperationError, StorageConfigurationError) as exc:
                        st.warning(f"Owner-only split storage is not ready. Run the v1.4.7 Supabase migration once. ({exc})")
            else:
                st.info("OWLS_INSIGHT_API_KEY is not configured. Add the full key to Streamlit Secrets; do not paste it into the site or source code.")

            st.markdown("##### Manual market snapshot import")
            st.caption("Use this only for an authorized supplemental market source. Owls Insight handles sportsbook lines automatically and raw splits use the separate owner-only workflow above. One row = one market snapshot at one timestamp.")
            market_upload = st.file_uploader("Market snapshot CSV", type=["csv"], key="admin_market_snapshot_upload")
            if market_upload is not None:
                try:
                    market_candidate = normalize_market_import(read_csv(market_upload))
                    if market_date and not market_candidate["Slate Date"].astype(str).eq(market_date).all():
                        raise MarketDataError(f"Every row must belong to the selected slate {market_date}.")
                    st.success(f"Validated {len(market_candidate):,} market snapshot rows.")
                    preview = [c for c in ["Game ID","Snapshot Time UTC","Market Type","Provider","Home Ticket %","Away Ticket %","Home Money %","Away Money %","Opening Home Line","Home Line","Snapshot Role"] if c in market_candidate.columns]
                    st.dataframe(market_candidate[preview].head(40), use_container_width=True, hide_index=True)
                    confirm_market = st.checkbox("I am authorized to store/publish this market data.", key="confirm_market_publish")
                    if st.button("Publish market snapshots", disabled=not confirm_market, key="publish_market_snapshots"):
                        store.check_market_access(admin=True)
                        count = store.publish_market_records(market_records(market_candidate, actor))
                        st.success(f"Published {count:,} market snapshot rows.")
                        st.cache_data.clear()
                except (MarketDataError, StorageOperationError, StorageConfigurationError) as exc:
                    st.error(str(exc))
                except Exception as exc:
                    st.error(f"Market import failed safely: {type(exc).__name__}")

            st.markdown("##### Manual game-context import")
            st.caption("Optional historical backfill for AP ranks, conference-game flags and local prime-time context. This is especially useful when a current rankings endpoint cannot safely reconstruct an old date.")
            context_upload = st.file_uploader("Game context CSV", type=["csv"], key="admin_context_upload")
            if context_upload is not None:
                try:
                    context_candidate = normalize_context_import(read_csv(context_upload))
                    if market_date and not context_candidate["Slate Date"].astype(str).eq(market_date).all():
                        raise MarketDataError(f"Every row must belong to the selected slate {market_date}.")
                    st.success(f"Validated {len(context_candidate):,} game-context rows.")
                    st.dataframe(context_candidate.head(40), use_container_width=True, hide_index=True)
                    confirm_context = st.checkbox("I reviewed this game-context data.", key="confirm_context_publish")
                    if st.button("Publish game context", disabled=not confirm_context, key="publish_game_context"):
                        store.check_market_access(admin=True)
                        count = store.publish_context_records(context_records(context_candidate, actor))
                        st.success(f"Published {count:,} game-context rows.")
                        st.cache_data.clear()
                except (MarketDataError, StorageOperationError, StorageConfigurationError) as exc:
                    st.error(str(exc))
                except Exception as exc:
                    st.error(f"Game-context import failed safely: {type(exc).__name__}")

    with health_tab:
        st.markdown("#### Storage access")
        try:
            store.check_access(admin=False)
            st.success("Published slate read path: ready")
        except Exception as exc:
            st.error(f"Published slate read path: {exc}")
        try:
            store.check_access(admin=True)
            st.success("Published slate admin write path: ready")
        except Exception as exc:
            st.error(f"Published slate admin write path: {exc}")
        try:
            store.check_market_access(admin=False)
            st.success("Market/context public read path: ready")
        except Exception:
            st.warning("Market/context tables are not ready yet. Run supabase/market_terminal_v1_4.sql once in Supabase SQL Editor.")
        try:
            store.check_market_access(admin=True)
            st.success("Market/context admin write path: ready")
        except Exception:
            st.warning("Market/context admin write path unavailable until the v1.4 migration is applied.")
        try:
            store.check_owner_splits_access()
            st.success("Owls owner-only split storage: ready")
        except Exception:
            st.warning("Owls owner-only split storage is not ready. Run supabase/market_terminal_v1_4_7.sql once in Supabase SQL Editor.")
        try:
            store.check_best_odds_archive_access(admin=False)
            st.success("Automated Owls best-odds archive public read path: ready")
        except Exception:
            st.warning("Automated best-odds archive is not ready. Run supabase/market_archive_v1_5.sql, then configure the GitHub Actions secrets described in ARCHIVE_SETUP_V1_5_0.md.")
        st.caption(f"Published records visible to the app: {len(records)}. Secret values are never rendered here.")


@st.cache_data(ttl=60, show_spinner=False)
def cached_archive_catalog(_store):
    return _store.list_catalog() if _store else []

@st.cache_data(ttl=60, show_spinner=False)
def cached_archive_revisions(_store, day):
    return _store.list_revisions(day) if _store else []

@st.cache_data(ttl=60, show_spinner=False)
def cached_archive_record(_store, day, revision):
    return _store.get_revision(day, revision) if _store else None

@st.cache_data(ttl=30, show_spinner=False)
def cached_record_list(_store: SupabaseSlateStore | None) -> list[dict[str, Any]]:
    if _store is None:
        return []
    return _store.list_records(limit=120)


@st.cache_data(ttl=60, show_spinner=False)
def cached_best_odds_archive(_store: SupabaseSlateStore | None, start_utc: str, end_utc: str) -> list[dict[str, Any]]:
    if _store is None or not start_utc or not end_utc:
        return []
    return _store.list_best_odds_archive(start_utc=start_utc, end_utc=end_utc, limit=20000)


@st.cache_data(ttl=30, show_spinner=False)
def cached_market_context(_store: SupabaseSlateStore, slate_date: str) -> tuple[list[dict], list[dict]]:
    try:
        return _store.card_market_context(slate_date)
    except Exception:
        # Keep older deployments usable without passing off the first pages of
        # a busy day's history as the current market.
        prices = _store.list_market_snapshots(slate_date=slate_date, limit=5000)
        try:
            splits = _store.list_card_split_projection(slate_date=slate_date, limit=5000)
        except Exception:
            splits = []
        return (prices if len(prices) < 5000 else []), splits


@st.cache_data(ttl=30, show_spinner=False)
def cached_context_list(_store: SupabaseSlateStore | None, slate_date: str) -> list[dict[str, Any]]:
    if _store is None or not slate_date:
        return []
    return _store.list_game_context(slate_date=slate_date, limit=5000)


@st.cache_data(ttl=300, show_spinner=False)
def cached_college_history(_store: SupabaseSlateStore | None, season: int):
    return _store.list_college_history(season) if _store else ([], [])


def load_public_board(
    record: dict[str, Any] | None,
    store: SupabaseSlateStore | None,
) -> tuple[pd.DataFrame, Any, pd.DataFrame, pd.DataFrame, str | None]:
    """Load one published slate plus downstream market context only when a board page needs it."""
    if not record:
        return pd.DataFrame(), None, pd.DataFrame(), pd.DataFrame(), None
    board = pd.DataFrame()
    report = None
    market_snapshots = pd.DataFrame()
    market_context = pd.DataFrame()
    market_error: str | None = None
    try:
        board, report = normalize_board(SupabaseSlateStore.board_frame(record))
        grading = SupabaseSlateStore.grading_frame(record)
        if grading is not None and not grading.empty:
            board = attach_grading(board, grading)
        if store is not None:
            try:
                slate_date = str(record.get("slate_date") or "")
                prices, split_rows = cached_market_context(store, slate_date)
                market_snapshots = snapshots_frame(prices)
                market_context = context_frame(cached_context_list(store, slate_date))

                # Raw betting-split history remains private in Supabase. Pull only
                # the card-safe numeric projection server-side, with no line/sharp
                # fields and observational role only. This exposes the useful
                # ticket/money percentages without weakening table RLS or market
                # provenance.
                display_snapshots = market_snapshots
                try:
                    if split_rows:
                        split_projection = snapshots_frame(split_rows)
                        display_snapshots = pd.concat([market_snapshots, split_projection], ignore_index=True, sort=False)
                except Exception:
                    # Missing secret/private split storage should degrade only the
                    # split strip, never the model or sportsbook-odds card.
                    pass

                board = attach_market_to_board(board, display_snapshots, market_context)
                try:
                    board = attach_aggregated_consensus(store._public, board, slate_date)
                except Exception:
                    pass
                try:
                    start_source = board["_start_dt"] if "_start_dt" in board.columns else board.get("Start Time UTC", pd.Series(dtype=object))
                    starts = pd.to_datetime(start_source, utc=True, errors="coerce").dropna()
                    if not starts.empty:
                        archive_start = (starts.min() - pd.Timedelta(hours=8)).isoformat()
                        archive_end = (starts.max() + pd.Timedelta(hours=8)).isoformat()
                        archive_rows = cached_best_odds_archive(store, archive_start, archive_end)
                        board = attach_best_odds_to_board(board, archive_rows)
                except Exception:
                    # Archive setup is additive; its absence must never take down the model board.
                    pass
            except Exception as exc:
                market_error = str(exc)
    except Exception as exc:
        st.error(f"The published board could not be validated: {exc}")
    if not board.empty:
        from cbb_dashboard.college_research import attach_college_research, season_for_row
        history, coverage = [], []
        try:
            for season in {season_for_row(r) for _, r in board.iterrows()} - {None}:
                games, runs = cached_college_history(store, int(season))
                history.extend(games)
                coverage.extend(runs)
        except Exception:
            # An unavailable history feed must say unknown, never invent 0-0.
            history, coverage = [], []
        board = attach_college_research(board, history, coverage, market_snapshots,
                                        published_at=record.get("published_at"))
    return board, report, market_snapshots, market_context, market_error


store, store_error = make_store()
user = current_user_dict()
access = evaluate_admin_identity(user, str(secret("ADMIN_EMAIL", "") or ""))

records: list[dict[str, Any]] = []
if store is not None:
    try:
        records = cached_record_list(store)
        store_error = None
    except Exception as exc:
        store_error = str(exc)
        records = []

# v1.6.0: the sidebar is navigation only. Date discovery belongs to Slates by Date.
with st.sidebar:
    st.markdown('<div class="cbb-kicker">CBB MODEL</div>', unsafe_allow_html=True)
    st.caption("Stat Factory · College Basketball")
    public_pages = ["Home", "Game Board", "Pro Picks", "Performance Lab"]
    pages = public_pages + (["Admin Studio"] if access.authorized else [])
    page = st.radio("Navigate", pages, label_visibility="collapsed")

    st.divider()
    if access.authenticated:
        st.caption("Authenticated session")
        if access.authorized:
            st.success("Owner access enabled")
        else:
            st.info("Signed in · read-only")
        if st.button("Sign out", use_container_width=True):
            st.logout()
    elif auth_is_configured():
        st.caption("Owner publishing")
        if st.button("Admin sign in", use_container_width=True):
            st.login("google")
    else:
        st.caption("Google OIDC not configured yet")

    if store_error:
        st.caption("Publishing storage unavailable")
    st.markdown(f'<div class="small-muted" style="margin-top:1rem">Betting Intelligence v{APP_VERSION}</div>', unsafe_allow_html=True)

if page == "Home":
    render_home(records, store_error)
elif page == "Pro Picks":
    st.markdown('<div class="cbb-kicker">COLLEGE BASKETBALL INTELLIGENCE</div>', unsafe_allow_html=True)
    st.markdown('<div class="cbb-title">CBB MODEL <span style="color:#fbbf24">//</span> PRO PICKS</div>', unsafe_allow_html=True)
    st.markdown('<div class="cbb-subtitle">Official human selections published from Stat Factory · separate from the independent CBB forecast engine.</div>', unsafe_allow_html=True)
    st.markdown('<div class="sf-owner-band" style="border-left-color:#43E2CF;border-color:rgba(67,226,207,.22);background:rgba(67,226,207,.035);color:#9EF3E8">ANALYST LAYER · human editorial selections remain separate from the frozen CBB model</div>', unsafe_allow_html=True)
    render_stat_factory_analyst_picks("cbb", heading=False)
elif page == "Performance Lab":
    render_performance_lab(records)
elif page == "Admin Studio":
    st.markdown('<div class="sf-owner-band">OWNER OPERATIONS · publishing and write controls are not model output</div>', unsafe_allow_html=True)
    render_admin_studio(store, access, records)
else:
    archive_catalog = cached_archive_catalog(store) if store else records
    dates = [str(r.get("slate_date")) for r in archive_catalog if r.get("slate_date")]
    # Dates are independent of upload time and every published day remains selectable.
    dates = list(dict.fromkeys(dates))
    selected_date: str | None = next_slate_date(dates)
    if page == "Game Board":
        st.markdown('<div class="cbb-kicker">GAME BOARD</div>', unsafe_allow_html=True)
        st.markdown('<div class="cbb-title">CBB <span style="color:#f97316">GAME BOARD</span></div>', unsafe_allow_html=True)
        st.markdown('<div class="cbb-subtitle">Choose the latest or any published slate, then narrow the board by team, AP ranking, model confidence, sportsbook price and market behavior.</div>', unsafe_allow_html=True)
        if dates:
            selected_date = st.selectbox("Slate date", dates, index=dates.index(selected_date), help="Defaults to the next published game day; past slates remain available.")

    record = store.get(selected_date) if store and selected_date else None
    if store and selected_date:
        choices = cached_archive_revisions(store, selected_date)
        numbers = [int(r["revision"]) for r in choices]
        if numbers:
            revision = st.selectbox("Forecast revision", numbers, format_func=lambda n: f"Revision {n}" + (" (latest)" if n == numbers[0] else ""))
            record = cached_archive_record(store, selected_date, revision)
        if selected_date < datetime.now(ZoneInfo("America/Chicago")).strftime("%Y-%m-%d"):
            st.caption("Historical published board. No upcoming published slate is implied by this selection.")
    board, report, market_snapshots, market_context, market_error = load_public_board(record, store)
    if board.empty or report is None:
        render_empty_state(store_error)
    else:
        render_header(report, record, compact=(page == "Game Board"))
        if market_error:
            st.caption("Some sportsbook context is temporarily unavailable; the independent model board remains intact.")
        if page == "Game Board":
            render_slates_by_date(board, report)

st.markdown(
    f'<div class="small-muted" style="margin:2rem 0 .5rem">CBB Model Betting Intelligence v{APP_VERSION} • Independent market-blind forecast + downstream sportsbook intelligence</div>',
    unsafe_allow_html=True,
)
