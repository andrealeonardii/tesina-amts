"""Tempi a bordo lungo le geometrie GTFS e servizio programmato per data."""
from collections import defaultdict, Counter
from datetime import datetime
from functools import lru_cache
from itertools import groupby
from math import hypot

from fleet import LABELS, STOPS, distance
from gtfs_report import ROME, schedule
from history import ROUTES, route_geometry
from performance import trip_plan


@lru_cache(maxsize=256)
def index(shape):
    scale, segments = route_geometry(shape)
    cells = defaultdict(list)
    offset = 0
    for x,y,dx,dy,norm in segments:
        length = norm**.5
        for i in range(int(min(x,x+dx)//100),int(max(x,x+dx)//100)+1):
            for j in range(int(min(y,y+dy)//100),int(max(y,y+dy)//100)+1):
                cells[i,j].append((x,y,dx,dy,norm,length,offset))
        offset += length
    return scale,cells


def project(point, spatial, previous=None, limit=0):
    scale,cells = spatial
    x,y = point[2]*scale,point[1]*111195
    i,j = int(x//100),int(y//100)
    choices = []
    for a in range(i-1,i+2):
        for b in range(j-1,j+2):
            for sx,sy,dx,dy,norm,length,offset in cells.get((a,b),()):
                u,v = x-sx,y-sy
                f = max(0,min(1,(u*dx+v*dy)/norm))
                d = hypot(u-f*dx,v-f*dy)
                pos = offset+f*length
                if d<=75 and (previous is None or -18<=pos-previous<=limit):
                    choices.append((d,pos))
    if not choices:
        return None
    d,pos = min(choices)
    if any(error<d+6 and abs(other-pos)>50 for error,other in choices):
        return None
    return pos


def hourly(tracks):
    totals = defaultdict(lambda:[0,0,set()])
    last = 0
    for bus,track in tracks.items():
        for (trip,route),points in groupby(track,key=lambda p:(p[3],p[4])):
            points = list(points)
            if not trip or len(points)<2:
                continue
            plan,inferred = trip_plan(schedule(),trip,points[0][0]*1000)
            if not plan or (route and plan[1]!=route):
                continue
            shape = ROUTES["trips"].get("188_"+trip[4:] if inferred else trip)
            if not route_geometry(shape):
                continue
            spatial = index(shape)
            line = LABELS.get(plan[1],plan[1])
            prev = None
            for a,b in zip(points,points[1:]):
                dt = b[0]-a[0]
                if not 0<dt<=90 or distance(a[1:3],b[1:3])*3.6>100*dt:
                    prev = None
                    continue
                if prev is None:
                    prev = project(a,spatial)
                if prev is None:
                    continue
                pos = project(b,spatial,prev,100*dt/3.6)
                if pos is None:
                    prev = None
                    continue
                metres = pos-prev if pos-prev>=8 else 0
                prev += metres
                start = a[0]
                while start<b[0]:
                    end = min(b[0],(start//3600+1)*3600)
                    hour = datetime.fromtimestamp(start,ROME).hour
                    for key in (hour,-1):
                        row = totals[line,key]
                        row[0] += end-start
                        row[1] += metres*(end-start)/dt
                        if metres:
                            row[2].add(trip)
                    start = end
                last = max(last,b[0])
    return dict(last=last, rows=[[line,h,dt,round(m,2),len(trips)]
                               for (line,h),(dt,m,trips) in totals.items()])


@lru_cache(maxsize=1)
def calendar():
    return sorted({d[:4]+"-"+d[4:6]+"-"+d[6:] for dates in schedule()["services"].values() for d in dates})


@lru_cache(maxsize=12)
def coverage(day):
    gtfs = schedule()
    active = {s for s,dates in gtfs["services"].items() if day.replace("-","") in dates}
    versions = sorted({int(s.split("_")[0]) for s in active})
    if not versions:
        return dict(versions=[],paths=[],shapes={},stops={})
    trips = defaultdict(dict)
    for trip,(service,route,times) in gtfs["trips"].items():
        if service in active and times:
            trips[int(service.split("_")[0])][trip] = (route,times)
    def signature(version):
        return Counter((route,tuple(map(tuple,times))) for route,times in trips[version].values())
    if len(versions)>1 and any(signature(v)!=signature(versions[-1]) for v in versions[:-1]):
        return dict(versions=versions,conflict=True,paths=[],shapes={},stops={})
    paths = {}
    codes = set()
    for trip,(route,times) in trips[versions[-1]].items():
        shape = ROUTES["trips"].get(trip)
        line = LABELS.get(route,route)
        start,end = [STOPS.get(t[1],[t[1]])[0] for t in (times[0],times[-1])]
        item = paths.setdefault((line,shape),dict(line=line,shape=shape,start=start,end=end,count=0,stops=set()))
        item["count"] += 1
        item["stops"].update(t[1] for t in times)
    for item in paths.values():
        codes.update(item["stops"])
        item["stops"] = sorted(item["stops"])
    return dict(versions=versions,paths=list(paths.values()),stops={s:STOPS[s] for s in codes if s in STOPS},
                shapes={s:ROUTES["shapes"][s] for _,s in paths if s in ROUTES["shapes"]})
