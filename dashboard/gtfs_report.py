"""Confronto retrospettivo dei GPS archiviati con il GTFS statico AMTS."""
from collections import defaultdict
import csv
from datetime import datetime, timedelta, time
from functools import lru_cache
import gzip
import io
import json
from pathlib import Path
import zipfile
from zoneinfo import ZoneInfo

from fleet import STOPS, LABELS, distance
from history import ROUTES, near_route, route_geometry

HERE = Path(__file__).resolve().parent
ROME = ZoneInfo("Europe/Rome")
STOP_RADIUS = 35
ROUTE_RADIUS = 75
MAX_GAP_MS = 90_000
TIME_WINDOW = 45 * 60


def gtfs_time(value):
    if not value:
        return None
    h, m, s = map(int, value.split(":"))
    return h * 3600 + m * 60 + s


def compile_schedule(source, target):
    with zipfile.ZipFile(source) as bundle:
        def records(file):
            with bundle.open(file + ".txt") as stream:
                yield from csv.DictReader(io.TextIOWrapper(stream, encoding="utf-8-sig"))
        services = defaultdict(list)
        for row in records("calendar_dates"):
            if row["exception_type"] == "1":
                services[row["service_id"]].append(row["date"])
        trips = {row["trip_id"]: [row["service_id"], row["route_id"], []] for row in records("trips")}
        for row in records("stop_times"):
            stop_time = [int(row["stop_sequence"]), row["stop_id"],
                         gtfs_time(row["arrival_time"]), gtfs_time(row["departure_time"])]
            trips[row["trip_id"]][2].append(stop_time)
        for _, _, times in trips.values():
            times.sort()
        with gzip.open(target, "wt", encoding="utf-8") as file:
            json.dump({"trips": trips, "services": services}, file, separators=(",", ":"))


@lru_cache(maxsize=1)
def schedule():
    with gzip.open(HERE / "schedule.json.gz", "rt", encoding="utf-8") as file:
        return json.load(file)


def plan_day(track, times, dates):
    first = datetime.fromtimestamp(track[0][0]/1000, ROME)
    scheduled = [value for _, _, arr, dep in times for value in (arr, dep) if value is not None]
    if not scheduled:
        return None
    candidates = []
    for day in (first.date(), first.date() - timedelta(days=1)):
        if day.strftime("%Y%m%d") not in dates:
            continue
        midnight = datetime.combine(day, time(), ROME)
        seconds = (first - midnight).total_seconds()
        outside = max(min(scheduled) - seconds, seconds - max(scheduled), 0)
        if outside <= TIME_WINDOW:
            candidates.append((outside, abs(min(scheduled)-seconds), midnight))
    return min(candidates)[2] if candidates else None


def route_check(track, shape_id):
    geometry = route_geometry(shape_id)
    if geometry is None:
        return None
    near = sum(near_route((lat, lon), geometry, ROUTE_RADIUS) for _, lat, lon, *_ in track)
    return {"near": near, "far": len(track)-near, "total": len(track), "threshold": ROUTE_RADIUS}


def stop_check(track, times, day):
    results = []
    cursor = 0
    timestamps = [point[0] for point in track]

    def planned(value):
        return None if value is None else int((day + timedelta(seconds=value)).timestamp())

    for _, stop_id, raw_arrival, raw_departure in times:
        stop = STOPS.get(stop_id)
        if not stop:
            continue
        arrival, departure = planned(raw_arrival), planned(raw_departure)
        reference = arrival if arrival is not None else departure
        entered = exited = None
        if reference is not None:
            inside = [abs(ts/1000-reference) <= TIME_WINDOW and
                      abs(lat - stop[1]) <= 0.0004 and abs(lon - stop[2]) <= 0.0005 and
                      distance((lat, lon), stop[1:]) <= STOP_RADIUS for ts, lat, lon, *_ in track]
            for i in range(cursor, len(track)):
                if not inside[i]:
                    continue
                last = i
                while last+1 < len(track) and inside[last+1] and timestamps[last+1]-timestamps[last] <= MAX_GAP_MS:
                    last += 1
                cursor = last+1
                if i > 0 and not inside[i-1] and timestamps[i]-timestamps[i-1] <= MAX_GAP_MS:
                    entered = timestamps[i] // 1000
                if last+1 < len(track) and not inside[last+1] and timestamps[last+1]-timestamps[last] <= MAX_GAP_MS:
                    exited = timestamps[last+1] // 1000
                break
        results.append({"id": stop_id, "name": stop[0], "plannedIn": arrival, "plannedOut": departure,
                        "gpsIn": entered, "gpsOut": exited,
                        "inDelta": entered-arrival if entered is not None and arrival is not None else None,
                        "outDelta": exited-departure if exited is not None and departure is not None else None})
    return results


def report(rows):
    gtfs = schedule()
    trips = defaultdict(list)
    for row in reversed(rows):
        if row[3]:
            runs = trips[row[3]]
            if not runs or row[0] - runs[-1][-1][0] > TIME_WINDOW * 1000:
                runs.append([])
            runs[-1].append(row)
    results = []
    # Only compare GPS whose trip ID was present in the feed.
    observed = ((trip, track) for trip, runs in trips.items() for track in runs)
    for trip, track in sorted(observed, key=lambda item: item[1][-1][0], reverse=True):
        info = gtfs["trips"].get(trip)
        if not info or len(track) < 2:
            continue
        service, route, times = info
        day = plan_day(track, times, gtfs["services"].get(service, ()))
        if day is None:
            continue
        shape_id = ROUTES["trips"].get(trip)
        results.append({"id": trip, "line": LABELS.get(route, route), "date": day.date().isoformat(),
                        "fixes": len(track), "route": route_check(track, shape_id),
                        "stops": stop_check(track, times, day)})
        if len(results) >= 10:
            break
    valid = [day for days in gtfs["services"].values() for day in days]
    return {"trips": results, "fixes": len(rows), "tripIds": len(trips), "scheduleEnd": max(valid, default=None),
            "stopRadius": STOP_RADIUS}


if __name__ == "__main__":
    import sys
    compile_schedule(sys.argv[1], HERE / "schedule.json.gz")
