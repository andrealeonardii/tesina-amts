import copy
import unittest
from unittest.mock import Mock, patch
from collector import collect, fixes, read_feed

def entity(ts, bus="1835", lat=37.51):
    return {"vehicle":{"vehicle":{"id":bus},"position":{"latitude":lat,"longitude":15.12},
                       "trip":{"route_id":"948"},"timestamp":ts}}

class TestCollector(unittest.TestCase):
    def test_same_coordinates_new_fix_is_preserved(self):
        calls=[]; latest={}; connected=set(); pub=lambda t,d:calls.append((t,d))
        for t in (900,900,930):
            collect({"entity":[entity(t)]},1000,latest,connected,pub)
        self.assertEqual(len(calls),3)
        self.assertEqual([x[1]["AMTS-1835"][0]["ts"] for x in calls[1:]], [900000,930000])
    def test_missing_stale_future_or_invalid_fixes(self):
        self.assertEqual(list(fixes({"header":{"timestamp":1000},"entity":[{},entity(800),entity(1005),entity(999,lat=float('nan'))]},1000)),[])
    def test_ack_and_retry(self):
        latest={}; conn=set(); f={"entity":[entity(999)]}
        def fail(t,d):
            if t.endswith("telemetry"): raise ConnectionError
        with self.assertRaises(ConnectionError): collect(f,1000,latest,conn,fail)
        self.assertFalse(latest)
        self.assertEqual(collect(f,1000,latest,conn,lambda *a:None),1)
    def test_distinct_buses(self):
        latest={}; f={"entity":[entity(999,'1'),entity(999,'2')]}
        self.assertEqual(collect(f,1000,latest,set(),lambda *a:None),2)
    @patch('collector.urlopen')
    def test_headers(self,op):
        op.return_value.__enter__.return_value.read.return_value=b'{"entity":[]}'
        self.assertEqual(read_feed('contatto@example.invalid'),{"entity":[]})
        h=dict((k.lower(),v) for k,v in op.call_args.args[0].header_items())
        self.assertEqual(h['x-busone-use'],'nonprofit')
        self.assertIn('contatto@example.invalid',h['x-busone-client'])
if __name__=="__main__": unittest.main()
