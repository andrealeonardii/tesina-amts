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
        for bus in ("1846","2410","3410","2402","4401","4406"):
            self.assertEqual(vehicle_details(bus)["euro"],"VI")
            self.assertTrue(vehicle_details(bus)["euroBasis"])
        for bus in ("2033","2802"):
            self.assertNotIn("euro",vehicle_details(bus))

    def test_eev_catalog_and_map(self):
        from emissions import factors
        from fleet import vehicle_details, EEV_CNG
        self.assertEqual(vehicle_details("3403")["euroConfidence"],"media")
        self.assertEqual(vehicle_details("3404")["euro"],"EEV")
        self.assertAlmostEqual(EEV_CNG[2],41.5/11)
        for speed in [5,30,70]:
            self.assertEqual(factors("Metano (CNG)",speed,"EEV"),EEV_CNG)
        track=[[i*30,37+dy,15,"trip","X"] for i,dy in enumerate([0,.002,.002,.004])]
        with patch("mobility.departures",return_value={}), patch("mobility.trip_plan",return_value=(None,False)), patch("mobility.schedule",return_value={}):
            result=calculate(date(2026,12,11),{"3403":track})
        km=sum(segment(a,b)[1] for a,b in zip(track,track[1:]))/1000
        for i,rate in enumerate(EEV_CNG):
            self.assertAlmostEqual(result["environment"]["3403"][i],km*rate,places=5)
            self.assertAlmostEqual(sum(cell[3+i] for cell in result["grid"]),km*rate,places=5)


class OptimizationTest(unittest.TestCase):
    def setUp(self):
        def service(line, km, proxy=None):
            return dict(km=km,line=line,lines={line:km},start=0,end=15000,
                        speed=18,stops=5,coverage=.9,shapes=[],proxy=proxy)
        self.t = service("A",100)
        self.e = service("B",60,[60000,20,50,1])
        self.days = [
            ("2026-12-10",{"1846":self.t,"2801":self.e,"2802":self.e},
             {"1846":[100000,40,150,1.7]}),
            ("2026-12-11",{"1846":service("B",20),"2801":service("A",120),
                          "2802":service("A",115)},{"1846":[20000,8,30,.34]})]

    def test_net_gain_and_no_double_booking(self):
        from optimization import compare
        result=compare(self.days)
        self.assertEqual(len(result["swaps"]),1)
        self.assertEqual(result["reassigned"][:3],[40000,20,100])
        self.assertEqual(result["total"][0],120000)
        self.assertEqual(result["lines"]["A"]["Elettrico"],235)

    def test_screening(self):
        from optimization import compare
        self.assertFalse(compare(self.days[:1])["swaps"])
        for key,bad in [("coverage",.49),("start",5000),("proxy",[80000,10,160,1])]:
            self.assertFalse(compare([(d,{b:({**p,key:bad} if p is self.e else p)
                for b,p in group.items()},env) for d,group,env in self.days])["swaps"])
        self.t["km"]=125
        self.t["lines"]["A"]=125
        self.assertFalse(compare(self.days)["swaps"])


class ServiceTest(unittest.TestCase):
    def test_calendar_examples_and_overlap(self):
        from service_metrics import coverage
        d=coverage("2026-12-28")
        self.assertEqual(len(d["paths"]),102)
        self.assertEqual(len(d["stops"]),1398)
        self.assertEqual(len({p["line"] for p in d["paths"]}),50)
        self.assertEqual(sum(p["count"] for p in d["paths"]),2808)
        self.assertEqual([p["count"] for p in d["paths"] if p["line"]=="BRT1"],[119,119])
        self.assertEqual(sum(p["count"] for p in d["paths"] if p["line"]=="601L"),14)
        self.assertEqual(sum(p["count"] for p in coverage("2026-12-21")["paths"]),2868)

    def test_hours_split_stops_and_dedup(self):
        from service_metrics import hourly
        fake=dict(trips={"t":["s","X",[]]})
        track=[[t,0,x,"t","X"] for t,x in [(3590,0),(3610,100),(3630,100),(3640,150),(3800,200)]]
        spatial=(1,{(0,0):[(0,0,200,0,40000,200,0)]})
        with patch("service_metrics.schedule",return_value=fake), patch("service_metrics.route_geometry",return_value=True), patch("service_metrics.index",return_value=spatial), patch("service_metrics.distance",return_value=50):
            rows=hourly({"1":track})["rows"]
        self.assertEqual([r[2:] for r in rows if r[1]==-1],[[50,150,1]])
        self.assertEqual([r[2:] for r in rows if r[1]!=-1],[[10,50,1],[40,100,1]])

    def test_ambiguous_projection(self):
        from service_metrics import project
        index=(1,{(0,0):[(0,0,10,0,100,10,0),(0,0,10,0,100,10,200)]})
        self.assertIsNone(project([0,0,2],index))
        self.assertEqual(project([0,0,2],index,0,20),2)
