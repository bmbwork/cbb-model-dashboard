from __future__ import annotations

import json
import os
import re
import time
import unicodedata
from html import escape
from urllib.parse import quote
from urllib.request import Request, urlopen

import pandas as pd

_APPLIED = False
_ESPN_TEAMS = "https://site.api.espn.com/apis/site/v2/sports/basketball/mens-college-basketball/teams?limit=1000"
_ESPN_TEAM = "https://site.api.espn.com/apis/site/v2/sports/basketball/mens-college-basketball/teams/{slug}"
_ESPN_SCOREBOARD = "https://site.api.espn.com/apis/site/v2/sports/basketball/mens-college-basketball/scoreboard?dates={date}&limit=500"
_DIRECTORY: dict[str, str] = {}
_DIRECTORY_ATTEMPTED_AT = 0.0
_SCOREBOARD_DIRECTORIES: dict[str, dict[str, str]] = {}
_SCOREBOARD_ATTEMPTED_AT: dict[str, float] = {}
_RETRY_SECONDS = 90.0
_LOGO_CACHE: dict[str, str] = {}

PREMIUM_CSS = r"""
<style>
.cbb-logo-matchup{display:grid;grid-template-columns:minmax(0,1fr) auto minmax(0,1fr);align-items:center;gap:.7rem;border:1px solid rgba(249,115,22,.20);border-radius:14px;background:linear-gradient(110deg,rgba(249,115,22,.075),rgba(20,10,12,.82),rgba(251,191,36,.035));padding:.62rem .7rem;margin:0 0 .62rem}.cbb-logo-team{display:flex;align-items:center;gap:.52rem;min-width:0}.cbb-logo-team.home{justify-content:flex-end;text-align:right}.cbb-logo-team img,.cbb-logo-fallback{width:2rem;height:2rem;object-fit:contain;flex:0 0 2rem}.cbb-logo-fallback{display:inline-flex;align-items:center;justify-content:center;border-radius:50%;background:rgba(249,115,22,.10);border:1px solid rgba(249,115,22,.28);color:#ffd0a8;font-size:.62rem;font-weight:900}.cbb-logo-team strong{display:block;color:#fff7f1;font-size:.83rem;line-height:1.1}.cbb-logo-team small{display:block;color:#a18479;font-size:.56rem;margin-top:.13rem}.cbb-logo-vs{color:#936f62;font-size:.62rem;font-weight:900}
.cbb-money-shell{border:1px solid rgba(249,115,22,.18);border-radius:14px;background:linear-gradient(145deg,rgba(27,11,14,.96),rgba(14,8,10,.98));padding:.72rem .76rem;margin:.64rem 0}.cbb-money-head{display:flex;align-items:center;justify-content:space-between;gap:.55rem;margin-bottom:.58rem}.cbb-money-head strong{color:#ffb56f;font-size:.67rem;letter-spacing:.08em}.cbb-money-head span{color:#927b73;font-size:.55rem}.cbb-money-grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:.52rem}.cbb-money-card{border:1px solid rgba(148,163,184,.11);border-radius:11px;background:linear-gradient(180deg,rgba(255,255,255,.024),rgba(255,255,255,.012));padding:.58rem .60rem;min-width:0}.cbb-money-title{color:#f5ded2;font-size:.59rem;font-weight:900;letter-spacing:.07em;margin-bottom:.34rem}.cbb-money-lead{color:#fff8f4;font-size:.70rem;font-weight:800;line-height:1.24;margin-bottom:.40rem;min-height:1.75em}.cbb-money-meter{position:relative;height:1.58rem;border-radius:8px;overflow:hidden;background:#271a1d;border:1px solid rgba(255,255,255,.07);box-shadow:inset 0 0 0 1px rgba(0,0,0,.12)}.cbb-money-fill{position:absolute;top:0;bottom:0;z-index:1}.cbb-money-fill.left{left:0;background:linear-gradient(90deg,#088f59,#20c982)}.cbb-money-fill.right{right:0;background:linear-gradient(90deg,#e84b5e,#f06470)}.cbb-money-pct{position:absolute;top:50%;transform:translateY(-50%);z-index:3;color:#fff;font-size:.61rem;font-weight:950;line-height:1;padding:.18rem .30rem;border-radius:999px;background:rgba(8,10,12,.68);border:1px solid rgba(255,255,255,.13);text-shadow:0 1px 2px rgba(0,0,0,.65);white-space:nowrap}.cbb-money-pct.left{left:.24rem}.cbb-money-pct.right{right:.24rem}.cbb-money-labels{display:flex;justify-content:space-between;gap:.42rem;color:#b9a197;font-size:.56rem;margin-top:.31rem}.cbb-money-labels span{min-width:0;overflow-wrap:anywhere}.cbb-ticket-line{color:#927f76;font-size:.54rem;margin-top:.32rem;line-height:1.34}.cbb-money-legend{display:flex;gap:.5rem;align-items:center;color:#806c64;font-size:.51rem;margin-top:.45rem}.cbb-money-legend i{display:inline-block;width:.42rem;height:.42rem;border-radius:50%;margin-right:.18rem}.cbb-money-legend .green{background:#20c982}.cbb-money-legend .red{background:#f06470}
@media(max-width:900px){.cbb-money-grid{grid-template-columns:1fr}.cbb-logo-team img,.cbb-logo-fallback{width:1.72rem;height:1.72rem;flex-basis:1.72rem}.cbb-logo-team strong{font-size:.75rem}}
.sf-money-source-group{min-width:0}.sf-split-source{font-size:.65rem;color:#b4c9bd;line-height:1.5;margin:.4rem .2rem}.aggregate-public p{font-size:.73rem;color:#b4c9bd}.sf-money-shell{border:1px solid rgba(52,211,153,.18);border-radius:15px;background:linear-gradient(145deg,rgba(9,26,18,.96),rgba(5,16,12,.98));padding:.72rem .78rem;margin:.48rem 0 .78rem}.sf-money-head{display:flex;align-items:center;justify-content:space-between;gap:.6rem;margin-bottom:.6rem}.sf-money-head strong{color:#92f4c5;font-size:.69rem;letter-spacing:.09em}.sf-money-head span{color:#6d8d7d;font-size:.57rem}.sf-money-grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:.52rem}.sf-money-card{border:1px solid rgba(148,163,184,.10);border-radius:11px;background:rgba(255,255,255,.018);padding:.58rem .62rem}.sf-money-title{color:#d9eadf;font-size:.61rem;font-weight:900;letter-spacing:.075em;margin-bottom:.35rem}.sf-money-lead{color:#f5fbf7;font-size:.72rem;font-weight:800;line-height:1.25;margin-bottom:.38rem;min-height:1.8em}.sf-money-bar{height:1.38rem;display:flex;border-radius:7px;overflow:hidden;background:#17231e;border:1px solid rgba(255,255,255,.06)}.sf-money-bar .left,.sf-money-bar .right{display:flex;align-items:center;color:#fff;font-size:.62rem;font-weight:950;padding:0 .33rem;min-width:0}.sf-money-bar .left{justify-content:flex-start;background:linear-gradient(90deg,#079a5a,#16c784)}.sf-money-bar .right{justify-content:flex-end;background:linear-gradient(90deg,#ef4d60,#f15b69)}.sf-money-labels{display:flex;justify-content:space-between;gap:.35rem;color:#9db3a7;font-size:.58rem;margin-top:.3rem}.sf-ticket-line{color:#789486;font-size:.56rem;margin-top:.32rem;line-height:1.35}.sf-ticket-line b{color:#adc5b8}
@media(max-width:900px){.sf-money-grid{grid-template-columns:1fr}}
</style>
"""


def _norm(value: object) -> str:
    text = unicodedata.normalize("NFKD", str(value or "")).encode("ascii", "ignore").decode("ascii").lower()
    text = text.replace("&", " and ").replace("(fl)", " fl ").replace("(oh)", " oh ")
    return " ".join(re.sub(r"[^a-z0-9]+", " ", text).split())


def _fetch_json(url: str) -> dict:
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return {}
    try:
        req = Request(url, headers={"User-Agent": "StatFactory/1.0"})
        with urlopen(req, timeout=6.0) as response:
            return json.loads(response.read().decode("utf-8"))
    except Exception:
        return {}


def _team_record(team: dict) -> tuple[list[str], str]:
    logos = team.get("logos") or []
    href = str(team.get("logo") or "")
    if not href and logos and isinstance(logos[0], dict):
        href = str(logos[0].get("href") or "")
    team_id = str(team.get("id") or "").strip()
    if not href and team_id.isdigit():
        href = f"https://a.espncdn.com/i/teamlogos/ncaa/500/{team_id}.png"
    fields = [team.get(k) for k in ("displayName", "shortDisplayName", "name", "nickname", "location", "abbreviation", "slug")]
    return [x for x in (_norm(v) for v in fields) if x], href


def _add_team_to_directory(directory: dict[str, str], team: object) -> None:
    if not isinstance(team, dict):
        return
    keys, href = _team_record(team)
    if href:
        for key in keys:
            directory.setdefault(key, href)


def _team_directory() -> dict[str, str]:
    global _DIRECTORY, _DIRECTORY_ATTEMPTED_AT
    if _DIRECTORY:
        return _DIRECTORY
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return {}
    now = time.time()
    if _DIRECTORY_ATTEMPTED_AT and now - _DIRECTORY_ATTEMPTED_AT < _RETRY_SECONDS:
        return {}
    _DIRECTORY_ATTEMPTED_AT = now
    payload = _fetch_json(_ESPN_TEAMS)
    directory: dict[str, str] = {}
    sports = payload.get("sports") or []
    leagues = sports[0].get("leagues") if sports and isinstance(sports[0], dict) else []
    entries = leagues[0].get("teams") if leagues and isinstance(leagues[0], dict) else []
    for wrapper in entries or []:
        team = wrapper.get("team", wrapper) if isinstance(wrapper, dict) else {}
        _add_team_to_directory(directory, team)
    if directory:
        _DIRECTORY = directory
    return _DIRECTORY


def _scoreboard_directory(game_date: str) -> dict[str, str]:
    date_key = re.sub(r"[^0-9]", "", str(game_date or ""))[:8]
    if len(date_key) != 8:
        return {}
    if _SCOREBOARD_DIRECTORIES.get(date_key):
        return _SCOREBOARD_DIRECTORIES[date_key]
    now = time.time()
    attempted = _SCOREBOARD_ATTEMPTED_AT.get(date_key, 0.0)
    if attempted and now - attempted < _RETRY_SECONDS:
        return {}
    _SCOREBOARD_ATTEMPTED_AT[date_key] = now
    payload = _fetch_json(_ESPN_SCOREBOARD.format(date=date_key))
    directory: dict[str, str] = {}
    for event in payload.get("events") or []:
        if not isinstance(event, dict):
            continue
        for competition in event.get("competitions") or []:
            if not isinstance(competition, dict):
                continue
            for competitor in competition.get("competitors") or []:
                if not isinstance(competitor, dict):
                    continue
                _add_team_to_directory(directory, competitor.get("team"))
    if directory:
        _SCOREBOARD_DIRECTORIES[date_key] = directory
    return directory


def _row_game_date(row: pd.Series) -> str:
    for field in ("Target Date", "V1.1.3 Target Date", "Start Time UTC", "_start_dt"):
        value = row.get(field)
        if value is None or str(value).strip() in {"", "NaT", "nan", "None"}:
            continue
        parsed = pd.to_datetime(value, errors="coerce", utc=True)
        if pd.notna(parsed):
            return parsed.strftime("%Y%m%d")
        compact = re.sub(r"[^0-9]", "", str(value))[:8]
        if len(compact) == 8:
            return compact
    return ""


def team_logo_url(team_name: str, game_date: str = "") -> str:
    key = _norm(team_name)
    if not key:
        return ""
    if key in _LOGO_CACHE:
        return _LOGO_CACHE[key]
    aliases = {
        "miami fl": "miami hurricanes",
        "miami florida": "miami hurricanes",
        "nc state": "nc state wolfpack",
        "usc": "usc trojans",
        "ole miss": "ole miss rebels",
        "st john s": "st johns red storm",
        "saint mary s": "saint marys gaels",
    }
    candidates = tuple(x for x in (key, aliases.get(key, "")) if x)
    if game_date:
        scoreboard = _scoreboard_directory(game_date)
        for candidate in candidates:
            if scoreboard.get(candidate):
                _LOGO_CACHE[key] = scoreboard[candidate]
                return _LOGO_CACHE[key]
    directory = _team_directory()
    for candidate in candidates:
        if directory.get(candidate):
            _LOGO_CACHE[key] = directory[candidate]
            return _LOGO_CACHE[key]
    slug = quote(re.sub(r"\s+", "-", aliases.get(key, key)))
    payload = _fetch_json(_ESPN_TEAM.format(slug=slug))
    team = payload.get("team") if isinstance(payload, dict) else None
    if isinstance(team, dict):
        _, href = _team_record(team)
        if href:
            _LOGO_CACHE[key] = href
            return href
    return ""


def _logo_html(team: str, game_date: str = "") -> str:
    from .team_logos import bundled_logo_source
    url = bundled_logo_source(team) or team_logo_url(team, game_date)
    if url:
        return f'<img src="{escape(url, quote=True)}" alt="{escape(team)} logo" loading="lazy">'
    letters = "".join(part[:1] for part in str(team).split()[:2]).upper() or "SF"
    return f'<span class="cbb-logo-fallback">{escape(letters)}</span>'


def _finite(value: object) -> float | None:
    value = pd.to_numeric(value, errors="coerce")
    return None if pd.isna(value) else float(value)


def _matchup_banner(row: pd.Series) -> str:
    from .college_research import team_record_label
    away = str(row.get("Away Team") or "Away")
    home = str(row.get("Home Team") or "Home")
    game_date = _row_game_date(row)
    return '<div class="cbb-logo-matchup">' + f'<div class="cbb-logo-team away">{_logo_html(away, game_date)}<div><strong>{escape(team_record_label(row,away))}</strong><small>AWAY</small></div></div>' + '<div class="cbb-logo-vs">VS</div>' + f'<div class="cbb-logo-team home"><div><strong>{escape(team_record_label(row,home))}</strong><small>HOME</small></div>{_logo_html(home, game_date)}</div>' + '</div>'


def _line_team(team: str, line: object) -> str:
    number = _finite(line)
    return team if number is None else f"{team} {number:+.1f}"


def _money_card(title: str, left_label: str, left_money: object, left_tickets: object, right_label: str, right_money: object, right_tickets: object) -> str:
    lm, rm = _finite(left_money), _finite(right_money)
    if lm is None or rm is None or not (0 <= lm <= 100 and 0 <= rm <= 100) or abs((lm + rm) - 100.0) > 1.01:
        return ""
    left_width = max(0.0, min(100.0, lm))
    leader = left_label if lm >= rm else right_label
    leader_pct = max(lm, rm)
    lead = f"Money heavily favors {leader}" if leader_pct >= 75 else (f"Money favors {leader}" if leader_pct >= 60 else f"Money leans {leader}")
    lt, rt = _finite(left_tickets), _finite(right_tickets)
    ticket_text = "Ticket split unavailable"
    if lt is not None and rt is not None and 0 <= lt <= 100 and 0 <= rt <= 100 and abs((lt + rt) - 100.0) <= 1.01:
        ticket_text = f"Tickets: {left_label} {lt:.0f}% · {right_label} {rt:.0f}%"
    return '<div class="sf-money-card">' + f'<div class="sf-money-title">{escape(title)}</div><div class="sf-money-lead">{escape(lead)}</div>' + f'<div class="sf-money-bar" aria-label="{escape(title)} money share"><span class="left" style="width:{left_width:.1f}%">{lm:.0f}%</span><span class="right" style="width:{100-left_width:.1f}%">{rm:.0f}%</span></div>' + f'<div class="sf-money-labels"><span>{escape(left_label)}</span><span>{escape(right_label)}</span></div>' + f'<div class="sf-ticket-line">{escape(ticket_text)}</div></div>'


def premium_betting_splits_html(row: pd.Series) -> str:
    from .public_consensus import split_snapshot_label
    away,home = str(row.get("Away Team") or "Away"),str(row.get("Home Team") or "Home")
    cards=[]
    sources=set()
    specs = [
        ("spread","SPREAD MONEY",_line_team(away,row.get("_market_spread_split_away_line",row.get("_market_current_away_spread"))),_line_team(home,row.get("_market_spread_split_home_line",row.get("_market_current_home_spread"))),"_market_away","_market_home"),
        ("ml","MONEYLINE MONEY",away,home,"_market_ml_away","_market_ml_home"),
        ("total","TOTAL MONEY","Over","Under","_market_total_over","_market_total_under"),
    ]
    for prefix,title,left,right,lf,rf in specs:
        if prefix=="total":
            line=_finite(row.get("_market_total_split_total_line",row.get("_market_total_line")))
            if line is not None:left,right=f"Over {line:.1f}",f"Under {line:.1f}"
        card=_money_card(title,left,row.get(lf+"_money_pct"),row.get(lf+"_ticket_pct"),right,row.get(rf+"_money_pct"),row.get(rf+"_ticket_pct"))
        if not card:
            lt,rt=_finite(row.get(lf+"_ticket_pct")),_finite(row.get(rf+"_ticket_pct"))
            if lt is None or rt is None or not(0<=lt<=100 and 0<=rt<=100) or abs(lt+rt-100)>1.01:continue
            card=f'<div class="sf-money-card"><div class="sf-money-title">{escape(title)}</div><p>Money not reported</p><p>Tickets: {escape(left)} {lt:.0f}% · {escape(right)} {rt:.0f}%</p></div>'
        source=row.get(f"_market_{prefix}_split_source_label",row.get("_market_split_source_label")) or "Owls Insight"
        sources.add(str(source))
        stamp=row.get(f"_market_{prefix}_split_time",row.get("_market_split_latest_snapshot_utc"))
        cards.append('<div class="sf-money-source-group">'+card+f'<p class="sf-split-source">{escape(str(source))} · {escape(split_snapshot_label(stamp,row))}</p></div>')
    source = next(iter(sources)) if len(sources) == 1 else "By sportsbook"
    if not cards:
        if bool(row.get("_aggregate_public_available",False)):
            message="Owl sportsbook splits not reported; reported public consensus is shown below."
        else:message="No validated money split snapshot for this matchup. Splits have not been reported."
        return '<div class="split-strip empty"><div class="split-strip-head"><span>BETTING SPLITS</span><em>'+message+'</em></div></div>'
    return f'<div class="sf-money-shell"><div class="sf-money-head"><strong>BETTING SPLITS · {escape(source.upper())}</strong><span>Money = handle share</span></div><div class="sf-money-grid">{"".join(cards)}</div></div>'


def _snapshot_value(row: pd.Series, *names: str) -> float | None:
    for name in names:
        if name in row.index:
            value = _finite(row.get(name))
            if value is not None:
                return value
    return None


def _patch_market_attach() -> None:
    from . import market
    if getattr(market.attach_market_to_board, "_sf_premium", False):
        return
    original = market.attach_market_to_board

    def patched(board: pd.DataFrame, snapshots: pd.DataFrame, context: pd.DataFrame | None = None) -> pd.DataFrame:
        out = original(board, snapshots, context)
        new_fields = ("_market_current_away_spread", "_market_ml_away_ticket_pct", "_market_ml_away_money_pct", "_market_total_under_ticket_pct", "_market_total_under_money_pct")
        for field in new_fields:
            if field not in out.columns:
                out[field] = None
        if out.empty or snapshots is None or snapshots.empty:
            return out
        snap = snapshots.copy()
        gid_col = "Game ID" if "Game ID" in snap.columns else ("game_id" if "game_id" in snap.columns else None)
        market_col = "Market Type" if "Market Type" in snap.columns else ("market_type" if "market_type" in snap.columns else None)
        time_col = "Snapshot Time UTC" if "Snapshot Time UTC" in snap.columns else ("snapshot_time_utc" if "snapshot_time_utc" in snap.columns else None)
        if not gid_col or not market_col:
            return out
        if time_col:
            snap[time_col] = pd.to_datetime(snap[time_col], utc=True, errors="coerce")
        for idx, game in out.iterrows():
            gid = str(game.get("Game ID") or "")
            game_rows = snap[snap[gid_col].astype(str).eq(gid)].copy()
            if game_rows.empty:
                continue
            start = pd.to_datetime(game.get("_start_dt"), utc=True, errors="coerce")
            if time_col and pd.notna(start):
                game_rows = game_rows[game_rows[time_col] < start]
            if game_rows.empty:
                continue

            def latest(kind: str, columns: tuple[str, ...]) -> pd.Series | None:
                rows = game_rows[game_rows[market_col].astype(str).str.lower().eq(kind)].copy()
                usable = pd.Series(False,index=rows.index)
                for column in columns:
                    if column in rows:usable |= pd.to_numeric(rows[column],errors="coerce").notna()
                rows = rows.loc[usable]
                if rows.empty:return None
                if time_col:rows = rows.sort_values(time_col)
                return rows.iloc[-1]

            spread = latest("spread",("Away Line","away_line"))
            if spread is not None:
                out.at[idx,"_market_current_away_spread"] = _snapshot_value(spread,"Away Line","away_line")
            # Both sides, source, timestamp and market line must come from ONE
            # split row. Newer odds-only rows must never erase a reported split.
            for kind,prefix,left,right in (("spread","spread","Home","Away"),("moneyline","ml","Home","Away"),("total","total","Over","Under")):
                # A newer tickets-only feed cannot erase a complete handle pair.
                # Keep both sides and provenance from the same snapshot.
                selected = None
                rows = game_rows[game_rows[market_col].astype(str).str.lower().eq(kind)]
                if time_col:
                    rows = rows.sort_values(time_col, ascending=False)
                for metric in ("Money", "Ticket"):
                    a, b = f"{left} {metric} %", f"{right} {metric} %"
                    if a not in rows or b not in rows:
                        continue
                    x, y = (pd.to_numeric(rows[col], errors="coerce") for col in (a, b))
                    valid = rows[x.between(0, 100) & y.between(0, 100) & (x + y - 100).abs().le(1.01)]
                    if not valid.empty:
                        selected = valid.iloc[0]
                        break
                if selected is None:continue
                for side,field in ((left,"home" if kind!="total" else "over"),(right,"away" if kind!="total" else "under")):
                    for metric in ("money","ticket"):
                        name = f"_market_{field}_{metric}_pct" if kind=="spread" else f"_market_{prefix}_{field}_{metric}_pct"
                        out.at[idx,name] = _snapshot_value(selected,f"{side} {metric.title()} %",f"{field}_{metric}_pct")
                out.at[idx,f"_market_{prefix}_split_source_label"] = selected.get("Source Label",selected.get("source_label","Owls Insight"))
                out.at[idx,f"_market_{prefix}_split_time"] = str(selected.get(time_col) or "") if time_col else ""
                for side in ("Home","Away"):
                    out.at[idx,f"_market_{prefix}_split_{side.lower()}_line"] = _snapshot_value(selected,f"{side} Line",f"{side.lower()}_line")
                out.at[idx,f"_market_{prefix}_split_total_line"] = _snapshot_value(selected,"Total Line","total_line")
        return out

    patched._sf_premium = True
    market.attach_market_to_board = patched


def _patch_intelligence() -> None:
    from . import intelligence
    if getattr(intelligence.game_card_html, "_sf_premium", False):
        return
    intelligence.betting_splits_html = premium_betting_splits_html
    original_card = intelligence.game_card_html

    def patched_card(row: pd.Series) -> str:
        base = original_card(row)
        end = base.find(">")
        if end < 0:
            return base
        return base[: end + 1] + _matchup_banner(row) + base[end + 1 :]

    patched_card._sf_premium = True
    intelligence.game_card_html = patched_card


def apply_premium_ui_patch() -> None:
    global _APPLIED
    if _APPLIED:
        return
    from . import ui
    if PREMIUM_CSS not in ui.GLOBAL_CSS:
        ui.GLOBAL_CSS += PREMIUM_CSS
    _patch_market_attach()
    _patch_intelligence()
    _APPLIED = True
