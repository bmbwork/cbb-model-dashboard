from __future__ import annotations

import json
import os
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from supabase import create_client

TZ=ZoneInfo("America/Chicago")
MAX_SLATE_AGE_DAYS=4


def active_window(day: date) -> bool:
    if day.month in {11,12,1,2,3}:
        return True
    return day.month == 4 and day.day <= 10


def release_alerts(report, local):
    errors=[]
    boards=report.get("boards",[])
    for b in boards:
        if not b["settled"]:
            continue  # publication precedes the isolated trial by a few minutes
        if b["model_version"]!="1.1.4" or not b["board_rows"] or b["guarded"]!=b["board_rows"]:
            errors.append("forecast policy or verified history")
        if b["trial_count"]!=b["d1"]:
            errors.append("independent trial coverage")
    if report.get("grading")=="failed":
        errors.append("grading review")
    if report.get("odds")=="failed":
        errors.append("market ingestion")
    if any(b["due"] for b in boards):
        stamp=report.get("last_price")
        if not stamp or local-datetime.fromisoformat(stamp.replace("Z","+00:00"))>timedelta(hours=4):
            errors.append("stale pregame prices")
    sample=report.get("forward",{})
    if sample.get("recent_home_games",0)>=100 and abs(sample["recent_home_bias"])>3:
        errors.append("home margin bias")
    return sorted(set(errors))


def main() -> int:
    local=datetime.now(TZ)
    day=local.date()
    if not active_window(day):
        print(json.dumps({"status":"healthy_offseason_idle","date":day.isoformat()}))
        return 0

    url=str(os.environ.get("SUPABASE_URL") or "").strip()
    key=str(os.environ.get("SUPABASE_SERVICE_ROLE_KEY") or os.environ.get("SUPABASE_SECRET_KEY") or "").strip()
    if not url or not key:
        raise RuntimeError("CBB production-health Supabase secrets are not configured")
    client=create_client(url,key)
    rows=(client.table("cbb_slate_revisions")
          .select("slate_date,revision,archived_at")
          .order("slate_date",desc=True)
          .order("revision",desc=True)
          .limit(1).execute().data or [])
    if not rows:
        if day.month == 11 and day.day <= 10:
            print(json.dumps({"status":"healthy_season_startup_no_slate_yet","date":day.isoformat()}))
            return 0
        raise RuntimeError("No CBB published slate revisions exist during the active season")
    latest=rows[0]
    slate=date.fromisoformat(str(latest["slate_date"]))
    age=(day-slate).days
    if age > MAX_SLATE_AGE_DAYS:
        raise RuntimeError(
            f"CBB published slate is stale: slate={slate.isoformat()} age_days={age}"
        )
    report=client.rpc("cbb_release_monitor_v114",{}).execute().data
    if not isinstance(report,dict) or "forward" not in report:
        raise RuntimeError("Missing CBB release diagnostics")
    alerts=release_alerts(report,local)
    if alerts:
        raise RuntimeError("CBB health needs review - "+", ".join(alerts))
    if report["forward"]["games"]>=500 and report["forward"]["dates"]>=21:
        print("::notice::CBB prospective cohort ready for paired review. No automatic promotion.")
    print(json.dumps({"status":"healthy","latest":latest,"slate_age_days":age},default=str,sort_keys=True))
    return 0


if __name__=="__main__":
    raise SystemExit(main())
