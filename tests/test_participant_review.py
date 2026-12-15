import unittest
import pandas as pd
from cbb_dashboard.final_results import final_scores, grade_frozen_board


class IdentityTests(unittest.TestCase):
    def test_retains_exclusion_on_new_poll(self):
        frame=pd.DataFrame({"Game ID":[1,2,3], "Home Team":["One","Two","Three"],
            "Away Team":["Other","Guest","TBD"], "D1 Evaluation Eligible":[True]*3})
        scores=final_scores([{"id":i,"homeTeam":h,"awayTeam":"Guest","status":"final",
                              "homePoints":77,"awayPoints":72}
                             for i,h in enumerate(["One","Two","Three"],1)])
        out=grade_frozen_board(frame,scores)
        self.assertEqual(out["Status"].tolist(),["Excluded","Final","Excluded"])
        self.assertEqual(out["Primary Evaluation Eligible"].tolist(),[False,True,False])
        replay=grade_frozen_board(frame,dict(scores),out)
        self.assertEqual(replay["Status"].tolist(),out["Status"].tolist())
        self.assertTrue(pd.isna(replay.loc[0,"Final Home Score"]))

    def test_score_revisions_still_require_review(self):
        b=pd.DataFrame({"Game ID":[1],"Home Team":["H"],"Away Team":["A"]})
        old=grade_frozen_board(b,{'1':(70,60)})
        with self.assertRaisesRegex(ValueError,'correction requires review'):
            grade_frozen_board(b,{'1':(71,60)},old)
