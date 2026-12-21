from datetime import date
import unittest
from unittest.mock import patch

from mobility import calculate, departures, segment


class MobilityTest(unittest.TestCase):
    def test_quality(self):
        self.assertIsNone(segment([0,37,15],[91,37,15]))
        self.assertIsNone(segment([0,37,15],[0,37,15]))
        self.assertIsNone(segment([0,37,15],[10,38,15]))
        self.assertEqual(segment([0,37,15],[30,37.00001,15]), (30,0))

    def test_schedule_version_and_midnight(self):
        gtfs = dict(services={"188_a":["20261219"],"190_b":["20261219"],"190_c":["20261218"]},
                    trips={"188_1":["188_a","1",[[1,"A",0,0]]],
                           "190_1":["190_b","1",[[1,"A",0,0]]],
                           "190_2":["190_c","2",[[1,"B",90000,90000]]]})
        with patch("mobility.schedule", return_value=gtfs):
            plans = departures(date(2026,12,19))
        self.assertEqual(set(plans),{"190_1","190_2"})
        self.assertEqual(plans["190_2"][2],1)

    @patch("mobility.departures",return_value={"trip":("X","shape",10,"A","B")})
    @patch("mobility.trip_plan",return_value=(None,False))
    @patch("mobility.schedule",return_value={})
    def test_deduplicate_and_keep_dwell(self,*_):
        track=[[i*30,37+dy,15,"trip","X"] for i,dy in enumerate([0,.002,.002,.004])]
        data=calculate(date(2026,12,11),{"1846":track,"9999":track})
        self.assertEqual(data["paths"][0][-2:],[1,1])
        self.assertEqual(data["pace"][0][2],180)
        self.assertAlmostEqual(data["pace"][0][3],890,delta=2)
        self.assertIsNone(data["vehicles"][1][1])
        self.assertEqual(data["vehicles"][0][1],"Gasolio")


class CatalogTest(unittest.TestCase):
    def test_confidence(self):
        from fleet import vehicle_details, scenario_fuel
        for bus in ("4401","4402","4404","4405"):
            self.assertEqual(vehicle_details(bus)["confidence"],"confirmed")
            self.assertEqual(scenario_fuel(bus),"Metano (CNG)")
        for bus in ("2410","2412","2413","2414","2415","2416","2417"):
            self.assertEqual(vehicle_details(bus)["confidence"],"secondary")
            self.assertEqual(scenario_fuel(bus),"Metano (CNG)")
        for bus in ("2034","2036","4204","4206"):
            self.assertEqual(vehicle_details(bus)["confidence"],"secondary")
            self.assertEqual(scenario_fuel(bus),"Elettrico")
        self.assertTrue(vehicle_details("4204")["conflict"])
        self.assertTrue(vehicle_details("4206")["conflict"])

    def test_unverified_excluded(self):
        from fleet import vehicle_details, scenario_fuel
        self.assertEqual(vehicle_details("2033")["confidence"],"unverified")
        self.assertIn("K-Bus",vehicle_details("2033")["hypothesis"])
        self.assertIsNone(scenario_fuel("2033"))
        self.assertIsNone(scenario_fuel("9999"))


class EmissionTest(unittest.TestCase):
    def test_interpolation_and_limits(self):
        from emissions import factors
        self.assertAlmostEqual(factors("Gasolio",15)[2],2.1)
        self.assertEqual(factors("Gasolio",0),factors("Gasolio",10))
        self.assertEqual(factors("Metano (CNG)",80),factors("Metano (CNG)",70))

    def test_stop_and_grid(self):
        from emissions import Estimate, grid
        a,b = [0,37.5025,15.0872],[30,37.5035,15.0872]
        cells = grid()
        bus = Estimate("Gasolio",cells)
        bus.add(a,b,30,400)
        bus.add(b,b,30,0)
        bus.flush()
        self.assertEqual(bus.seconds,60)
        self.assertEqual(bus.dwell,30)
        self.assertAlmostEqual(bus.centre_km,.4)
        self.assertAlmostEqual(bus.total[3],.4*.017)
        self.assertGreater(bus.total[2],.4*1.19)
        for i in range(4):
            self.assertAlmostEqual(sum(v[i] for v in cells.values()),bus.total[i])
        bus.add(b,b,60,0)
        bus.flush()
        self.assertEqual(bus.dwell,30)

    def test_euro_is_independent_of_fuel(self):
        from fleet import vehicle_details
        for bus in ("1846","2410","3410"):
            self.assertEqual(vehicle_details(bus)["euro"],"VI")
            self.assertTrue(vehicle_details(bus)["euroBasis"])
        for bus in ("2033","2402","3403","4401","2802"):
            self.assertNotIn("euro",vehicle_details(bus))
