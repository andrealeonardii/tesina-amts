import gzip
import json
import unittest
from datetime import datetime
from unittest.mock import patch

from gtfs_report import ROME
from performance import trip_plan
from replay import encode


class ReplayTests(unittest.TestCase):
    def setUp(self):
        self.ms = int(datetime(2026, 12, 17, 7, tzinfo=ROME).timestamp()) * 1000
        self.plan = ["service", "421", [[1, "881", 26400, 26400]]]
        self.gtfs = {"trips": {"188_1": self.plan, "190_1": self.plan}}

    def test_require_agreement(self):
        self.assertEqual(trip_plan(self.gtfs, "189_1", self.ms), (self.plan, True))
        self.assertEqual(trip_plan(self.gtfs, "189_1", self.ms+86400000), (None, False))
        self.gtfs["trips"]["190_1"] = ["service", "421", [[1, "881", 26401, 26401]]]
        self.assertEqual(trip_plan(self.gtfs, "189_1", self.ms), (None, False))

    def test_archive_preserves_positions_and_separates_trips(self):
        rows = [("AMTS-1846", self.ms+i*15000, 37.51+i*.001, 15.08, trip, None)
                for i, trip in enumerate(["189_1", "189_1", "188_1"])]
        with patch("replay.schedule", return_value=self.gtfs):
            data = json.loads(gzip.decompress(encode(rows)))
        track = data["tracks"]["1846"]
        self.assertEqual([p[1:3] for p in track], [list(row[2:4]) for row in rows])
        self.assertEqual([p[5] for p in track], ["unknown", "moving", "unknown"])
        self.assertEqual(track[0][4], "421")
