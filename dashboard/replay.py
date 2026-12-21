"""Archivio giornaliero per la mappa e stime interrogabili dall'agente."""
from collections import defaultdict
import gzip
import json

from fleet import LABELS, ROUTE_SERVICES, classify, vehicle_details
from gtfs_report import TIME_WINDOW, schedule
from performance import trip_plan


def encode(rows):
    tracks = defaultdict(list)
    gtfs = schedule()
    routes = {}
    vehicles = {}
    previous = []
    last = None
    for name, ms, lat, lon, trip, route in rows:
        bus = name.removeprefix("AMTS-")
        ts = ms // 1000
        if not route:
            plan, _ = trip_plan(gtfs, trip, ms)
            if plan:
                route = plan[1]
        if last != (bus, trip, route) or ts - previous[0]["ts"] > 90:
            previous = []
        last = bus, trip, route
        if bus not in vehicles:
            vehicles[bus] = vehicle_details(bus)
        routes[route or ""] = [LABELS.get(route, route), ROUTE_SERVICES.get(route, "unknown")]
        point = dict(ts=ts, position=[lat, lon], route=route, stop=None, status=None)
        previous = [point, *previous[:2]]
        state, stop, evidence = classify(previous, ts)
        tracks[bus].append([ts, lat, lon, trip, route or "", state, stop,
                            evidence if state == "moving" else None])
    data = dict(tracks=tracks, routes=routes, vehicles=vehicles)
    return gzip.compress(json.dumps(data, separators=(",", ":"), allow_nan=False).encode(), 3)


def store_day(db, day, rows, estimates):
    if not rows:
        return
    first = min(row[1] for row in rows) // 1000
    last = max(row[1] for row in rows) // 1000
    payload = encode(rows)
    db.execute("SET LOCAL lock_timeout = '5s'")
    db.execute("SELECT pg_advisory_xact_lock(20895479)")
    # Non sostituire una giornata già popolata con una rielaborazione vuota.
    if not estimates and db.execute("""
        SELECT 1 FROM amts_llm.arrival_delays
        WHERE (observed_at AT TIME ZONE 'Europe/Rome')::date = %s LIMIT 1
    """, (day,)).fetchone():
        raise ValueError("Stime mancanti per una giornata già elaborata")
    db.execute("""
        DELETE FROM amts_llm.arrival_delays
        WHERE observed_at >= %s::date::timestamp AT TIME ZONE 'Europe/Rome'
          AND observed_at < (%s::date + 1)::timestamp AT TIME ZONE 'Europe/Rome'
    """, (day, day))
    with db.cursor().copy("""COPY amts_llm.arrival_delays
            (name,route_id,trip_id,stop_id,scheduled_at,observed_at,delay_seconds) FROM STDIN""") as copy:
        for record in estimates:
            copy.write_row(record)
    db.execute("""
        INSERT INTO public.bus_dashboard_replays VALUES (%s,%s,%s,%s,%s,%s)
        ON CONFLICT(report_day) DO UPDATE SET first_ts=excluded.first_ts,
        last_ts=excluded.last_ts, fixes=excluded.fixes, arrivals=excluded.arrivals,
        payload=excluded.payload
    """, (day, first, last, len(rows), len(estimates), payload))
    db.execute("""
        INSERT INTO amts_llm.delay_coverage (id,window_start,window_end,matching_limit_seconds)
        SELECT true, to_timestamp(min(first_ts)), to_timestamp(max(last_ts)+1), %s
        FROM public.bus_dashboard_replays
        ON CONFLICT(id) DO UPDATE SET window_start=excluded.window_start,
          window_end=excluded.window_end,matching_limit_seconds=excluded.matching_limit_seconds
    """, (TIME_WINDOW,))
