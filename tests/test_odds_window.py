from unittest import TestCase
from unittest.mock import MagicMock
from types import SimpleNamespace
import pandas as pd

from scripts.archive_owls_best_odds import current_window


class OddsWindowTest(TestCase):
    def test_loads_all_pages_in_order(self):
        client = MagicMock()
        rpc = client.rpc.return_value
        rpc.order.return_value = rpc
        rpc.range.return_value.execute.side_effect = [
            SimpleNamespace(data=[{'id': i} for i in range(250)]),
            SimpleNamespace(data=[{'id': 250}]),
        ]
        result = current_window(client, pd.Timestamp('2026-12-14T22:00:00Z'))
        self.assertEqual([x['id'] for x in result], list(range(251)))
        self.assertEqual(client.rpc.call_args.args[0], 'cbb_odds_window_v114')
        rpc.range.assert_called_with(250, 499)
