"""Indicatori della rete calcolati sui passaggi GPS confrontabili."""
from collections import defaultdict
from datetime import datetime
from itertools import groupby
from statistics import median

from fleet import LABELS, STOPS, distance
from gtfs_report import MAX_GAP_MS, ROME, TIME_WINDOW, plan_day, schedule, stop_check
from history import ROUTES

PUNCTUAL_SECONDS = 300
SLOW_SECONDS = 45


def band(timestamp):
    hour = datetime.fromtimestamp(timestamp, ROME).hour
    return hour - hour % 2


def runs(rows):
    track = []
    for row in rows:
        if track and (row[3] != track[-1][3] or row[0] - track[-1][0] > TIME_WINDOW * 1000):
            yield track
            track = []
        track.append(row)
    if track:
        yield track


def observed_segments(stops, track):
    for origin, target in zip(stops, stops[1:]):
        planned_out, planned_in = origin["plannedOut"], target["plannedIn"]
        gps_out, gps_in = origin["gpsOut"], target["gpsIn"]
        if None in (planned_out, planned_in, gps_out, gps_in) or origin["id"] == target["id"]:
            continue
        planned = planned_in - planned_out
        observed = gps_in - gps_out
        if planned < 30 or observed <= 0:
            continue
        window = [row[0] for row in track if gps_out <= row[0] // 1000 <= gps_in]
        if any(end - start > MAX_GAP_MS for start, end in zip(window, window[1:])):
            continue
        yield origin["id"], target["id"], band(planned_out), planned, observed


def segment_path(shape_id, origin, target):
    start, end = STOPS[origin][1:], STOPS[target][1:]
    shape = ROUTES["shapes"].get(shape_id)
    if shape:
        start_index = min(range(len(shape)), key=lambda index: distance(start, shape[index]))
        end_index = min(range(len(shape)), key=lambda index: distance(end, shape[index]))
        if (start_index < end_index and distance(start, shape[start_index]) <= 80
                and distance(end, shape[end_index]) <= 80):
            return [start, *shape[start_index:end_index+1], end], False
    return [start, end], True


def trip_plan(gtfs, trip, timestamp_ms):
    plan = gtfs["trips"].get(trip)
    inferred = False
    # Il 16 e il 17 dicembre manca il GTFS 189. Accettiamo solo corse
    # con linea, sequenze di fermate e orari identici in 188 e 190.
    if (not plan and trip and trip.startswith("189_") and
            datetime.fromtimestamp(timestamp_ms/1000, ROME).date().isoformat()
            in {"2026-12-16", "2026-12-17"}):
        before = gtfs["trips"].get("188_" + trip[4:])
        after = gtfs["trips"].get("190_" + trip[4:])
        if before and after and before[1:] == after[1:]:
            plan = before
            inferred = True
    return plan, inferred


def summarize(rows, as_of, estimates=None):
    gtfs = schedule()
    punctuality = defaultdict(list)
    segments = defaultdict(list)
    buses = set()
    trips = 0
    reconstructed = 0
    latest = None
    for bus, positions in groupby(rows, key=lambda row: row[0]):
        for track in runs(row[1:] for row in positions):
            latest = max(latest or 0, track[-1][0] // 1000)
            trip = track[0][3]
            plan, inferred = trip_plan(gtfs, trip, track[0][0])
            if not plan or len(track) < 3:
                continue
            service, route, times = plan
            if any(row[4] and row[4] != route for row in track):
                continue
            day = plan_day(track, times, gtfs["services"].get(service, ()))
            if day is None:
                continue
            stops = stop_check(track, times, day)
            arrivals = [stop for stop in stops if stop["inDelta"] is not None]
            if len(arrivals) < 2:
                continue
            buses.add(bus)
            trips += 1
            reconstructed += int(inferred)
            for stop in arrivals:
                punctuality[route, band(stop["plannedIn"])].append(stop["inDelta"])
                if estimates is not None:
                    estimates.append((bus, route, trip, stop["id"],
                                      datetime.fromtimestamp(stop["plannedIn"], ROME),
                                      datetime.fromtimestamp(stop["gpsIn"], ROME), stop["inDelta"]))
            for origin, target, slot, planned, observed in observed_segments(stops, track):
                segments[route, origin, target, slot].append((bus, planned, observed, ROUTES["trips"].get(trip)))

    timing = [
        {"line": LABELS.get(route, route), "band": slot, "count": len(deltas),
         "onTime": sum(abs(delta) <= PUNCTUAL_SECONDS for delta in deltas),
         "median": round(median(deltas))}
        for (route, slot), deltas in sorted(punctuality.items())
    ]
    slow_segments = []
    for (route, origin, target, slot), samples in segments.items():
        slow = [sample for sample in samples if sample[2] - sample[1] >= max(SLOW_SECONDS, sample[1] * .25)]
        slow_buses = len({sample[0] for sample in slow})
        if len(samples) < 3 or slow_buses < 2:
            continue
        path, approximate = segment_path(slow[0][3], origin, target)
        slow_segments.append({
            "line": LABELS.get(route, route), "band": slot, "origin": STOPS[origin][0], "target": STOPS[target][0],
            "count": len(samples), "slow": len(slow), "buses": slow_buses,
            "extra": round(median(observed - planned for _, planned, observed, _ in slow)),
            "path": path, "approximate": approximate,
        })
    slow_segments.sort(key=lambda segment: (-segment["slow"], -segment["extra"], segment["line"]))
    return {"asOf": as_of, "reconstructedTrips": reconstructed, "latestFix": latest, "buses": len(buses), "trips": trips,
            "timing": timing, "segments": slow_segments}
