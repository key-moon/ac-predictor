import json
from unittest import TestCase

from ac_predictor_crawler.client.history import HistoryRecord, _hook


class ReadHistoryTests(TestCase):
    record = {
        "IsRated": True, "Place": 10, "OldRating": 1000, "NewRating": 1050,
        "Performance": 1500, "InnerPerformance": 1510,
        "ContestScreenName": "abc487", "ContestName": "ABC487",
        "ContestNameEn": "ABC487", "EndTime": "2026-12-05T22:40:00+09:00",
    }

    def test_additional_fields(self):
        new = dict(self.record, StartTime="2026-12-05T21:00:00+09:00", Division=0, FutureField=1)
        actual = json.loads(json.dumps(new), object_hook=_hook)
        self.assertIsInstance(actual, HistoryRecord)
        self.assertEqual(actual, _hook(self.record))
        self.assertEqual(actual.InnerPerformance, 1510)
        self.assertEqual(actual.EndTime.utcoffset().total_seconds(), 9 * 3600)

    def test_missing_required_field_is_still_invalid(self):
        record = dict(self.record)
        del record["InnerPerformance"]
        with self.assertRaises(TypeError):
            _hook(record)
