"""Aggregati per giorno civile, in ora locale, ottenuti dai replay già archiviati."""
from collections import defaultdict
from datetime import datetime, timedelta
from itertools import groupby
import gzip
import json

from optimization import profiles
from service_metrics import hourly
from emissions import CURVES, Estimate, grid
from fleet import vehicle_details, LABELS, distance, scenario_fuel, STOPS
from gtfs_report import ROME, schedule
from history import ROUTES
from performance import trip_plan


def departures(day):
    """Una versione GTFS per data di servizio. Include partenze oltre le 24."""
    gtfs = schedule()
    result = {}
    for offset in (0, 1):
        key = (day - timedelta(days=offset)).strftime("%Y%m%d")
        active = {s for s, days in gtfs["services"].items() if key in days}
        if not active:
            continue
        version = max(int(s.split("_")[0]) for s in active)
        for trip, (service, route, times) in gtfs["trips"].items():
            if service not in active or not trip.startswith(f"{version}_") or not times:
                continue
            seconds = times[0][3] if times[0][3] is not None else times[0][2]
            if seconds is None or seconds // 86400 != offset:
                continue
            shape = ROUTES["trips"].get(trip)
            start, end = (STOPS.get(t[1], [t[1]])[0] for t in (times[0], times[-1]))
            result[trip] = (route, shape, seconds // 3600 % 24, start, end)
    return result


def segment(a, b):
    dt = b[0] - a[0]
    if not 0 < dt <= 90:
        return None
    metres = distance(a[1:3], b[1:3])
    if metres * 3.6 > 100 * dt:
        return None
    return dt, metres if metres >= 8 else 0


def calculate(day, tracks):
    plans = departures(day)
    observed = set()
    totals = defaultdict(lambda: [0, 0.0, 0])
    vehicles = []
    cells, environment = grid(), {}
    skipped = 0
    for bus, track in tracks.items():
        bus_m = 0
        fuel = scenario_fuel(bus)
        euro = (vehicle_details(bus) or {}).get("euro")
        estimate = Estimate(fuel, cells, euro) if fuel in CURVES else None
        for (trip, route), points in groupby(track, key=lambda p: (p[3], p[4])):
            points = list(points)
            if not trip or len(points) < 2:
                continue
            info, inferred = trip_plan(schedule(), trip, points[0][0]*1000)
            route = route or (info and info[1])
            match = "188_" + trip[4:] if inferred else trip
            good = metres = 0
            for a, b in zip(points, points[1:]):
                value = segment(a, b)
                if value is None:
                    if estimate:
                        estimate.flush()
                    skipped += 1
                    continue
                dt, m = value
                if estimate:
                    estimate.add(a, b, dt, m)
                bus_m += m
                good += 1
                metres += m
                if route:
                    hour = datetime.fromtimestamp(a[0], ROME).hour
                    row = totals[LABELS.get(route, route), hour]
                    row[0] += dt
                    row[1] += m
                    row[2] += 1
            if estimate:
                estimate.flush()
            if (good >= 2 and metres >= 300 and match in plans
                    and plans[match][0] == route):
                observed.add(match)
        if bus_m:
            if estimate:
                environment[bus] = estimate.result()
            vehicles.append([bus, fuel, round(bus_m/1000, 3)])
    routes = defaultdict(lambda: [0, 0])
    for trip, (route, shape, hour, start, end) in plans.items():
        pair = routes[LABELS.get(route, route), shape, hour, start, end]
        pair[0] += 1
        pair[1] += int(trip in observed)
    return dict(hourly=hourly(tracks),environment=environment, duties=profiles(tracks,segment),
                grid=[[*key, *(round(x,6) for x in masses)] for key,masses in cells.items()],
                pace=[[line,h,dt,round(m,1),n] for (line,h),(dt,m,n) in totals.items()],
                paths=[[*k,*v] for k,v in routes.items()], vehicles=vehicles, skipped=skipped,
                first=min(t[0][0] for t in tracks.values()), last=max(t[-1][0] for t in tracks.values()),
                inferred=day.isoformat() in ("2026-12-16", "2026-12-17"))


def prepare_mobility(db):
    from psycopg.types.json import Jsonb
    with db.transaction():
        days = db.execute("""
            SELECT report_day FROM public.bus_dashboard_replays
            EXCEPT SELECT report_day FROM public.bus_dashboard_mobility ORDER BY 1
        """).fetchall()
    for (day,) in days:
        with db.transaction():
            blob = db.execute("SELECT payload FROM public.bus_dashboard_replays WHERE report_day=%s",
                              (day,)).fetchone()[0]
            metrics = calculate(day, json.loads(gzip.decompress(blob))["tracks"])
            db.execute("""INSERT INTO public.bus_dashboard_mobility(report_day, metrics)
                          VALUES (%s,%s) ON CONFLICT DO NOTHING""", (day, Jsonb(metrics)))
            print(day, len(metrics['vehicles']), "mezzi analizzati", flush=True)
