from unittest import TestCase
from scripts.production_health import release_alerts, datetime, TZ


class ReleaseTests(TestCase):
    def test_rejects_healthy_looking_future_slate_with_broken_history(self):
        now=datetime(2026,12,15,10,tzinfo=TZ)
        record={"board_rows":45, "guarded":45, "model_version":"1.1.4","settled":True,
                "trial_count":35, "d1":35, "due":3}
        report={"boards":[record],"last_price":now.isoformat(),"odds":"completed",
                "grading":"completed","forward":{"recent_home_games":102,"recent_home_bias":1}}
        self.assertEqual(release_alerts(report,now),[])
        record.update(guarded=0,trial_count=0)
        report.update(last_price=None,grading="failed",odds="failed")
        report["forward"]["recent_home_bias"]=-5
        self.assertEqual(len(release_alerts(report,now)),6)
