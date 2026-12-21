import unittest
from unittest.mock import patch

import monitor


class MonitorTests(unittest.TestCase):
    def test_external_stall_and_off_hours(self):
        source = {"health": {"state": "stalled", "expected_trips": 12},
                  "feeds": {"vehicle_positions": {"count": 0, "timestamp": 1}}}
        self.assertEqual(monitor.classify(5000, "1", source, False), "busone-fermo")
        source["health"]["expected_trips"] = 0
        self.assertIsNone(monitor.classify(5000, "1", source, False))

    def test_persistence_and_recovery(self):
        source = {"health": {"expected_trips": 2},
                  "feeds": {"vehicle_positions": {"count": 2, "timestamp": 4990}}}
        self.assertEqual(monitor.classify(5000, "1", source, False), "raccolta-ferma")
        self.assertEqual(monitor.classify(5000, "4990", source, False), "ripristino")
        self.assertEqual(monitor.classify(5000, "4990", source, True), "raccolta-ferma")
        self.assertEqual(monitor.classify(5000, "1", None, False), "verifica-fallita")

    def test_reject_stale_ip(self):
        self.assertIsNone(monitor.recent_sample("AMTS_EGRESS 1000 1.1.1.1", "AMTS_EGRESS", 2000))

    @patch.dict("os.environ", PG_RESOURCE_ID="/server")
    @patch("monitor.firewall_rule")
    @patch("monitor.az")
    def test_single_rule(self, az, update):
        def saved(ip):
            return {"properties": {"startIpAddress": ip, "endIpAddress": ip}}
        az.side_effect = [saved("1.1.1.1"), saved("8.8.8.8"), saved("8.8.8.8")]
        self.assertTrue(monitor.reconcile("8.8.8.8"))
        self.assertFalse(monitor.reconcile("8.8.8.8"))
        update.assert_called_once_with("/server", "egress-tesina-https", "8.8.8.8")
        with self.assertRaises(ValueError):
            monitor.reconcile("192.168.1.1")

    @patch.dict("os.environ", AZURE_RESOURCE_GROUP="test")
    @patch("monitor.az", return_value=[["2026-12-20", "amts-busone-fermo"]])
    def test_no_repeat(self, az):
        monitor.notify("busone-fermo")
        self.assertEqual(az.call_count, 1)
