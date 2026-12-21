"""Classifica le ultime posizioni GPS e prepara il payload pubblico della vista."""
from collections import defaultdict
import json
from math import asin, cos, radians, sin, sqrt
from pathlib import Path
import time

from history import ROUTES, near_route, route_geometry

GTFS = json.loads(Path(__file__).with_name("gtfs.json").read_text())
LABELS = GTFS["routes"]
STOPS = GTFS["stops"]
ROUTE_SERVICES = GTFS.get("route_services", {})
CATALOG = json.loads(Path(__file__).with_name("vehicle_catalog.json").read_text())

# VTT-CR-00544-19, tabella 1. Prove, CO2, CO, NOx, PM in g/km.
# Il contachilometri individuale non è disponibile. Pesi per numero di prove.
EEV_CNG_TESTS = ((6, 1302, 1.25, 2.91, .009),
                 (2, 1187, 2.53, 2.06, .004),
                 (3, 1263, 10.52, 6.64, .005))
EEV_CNG = tuple(sum(row[0]*row[i] for row in EEV_CNG_TESTS) /
                sum(row[0] for row in EEV_CNG_TESTS) for i in range(1,5))

# OpenStreetMap way 41979236, piazzale della Rimessa 8, semplificato di circa 2 m.
RIMESSA_8 = (
    (37.4543928, 15.0512562), (37.455053, 15.0516248), (37.4550816, 15.0515618),
    (37.4562035, 15.0522757), (37.456532, 15.052581), (37.4566681, 15.0527924),
    (37.4568291, 15.0531687), (37.4569238, 15.053643), (37.4569156, 15.0545767),
    (37.4568374, 15.0545729), (37.4567712, 15.0547435), (37.4569114, 15.0548288),
    (37.4569019, 15.0557564), (37.4537785, 15.0539786), (37.4534938, 15.0536409),
    (37.4542869, 15.051537), (37.4539667, 15.0513554), (37.4541668, 15.0507975),
    (37.4544905, 15.0509772), (37.4543928, 15.0512562),
)
DEVIATION_RADIUS = 120


def vehicle_details(bus_id):
    if not (bus_id.isascii() and bus_id.isdecimal() and len(bus_id) <= 6):
        return None
    number = int(bus_id)
    if str(number) != bus_id:
        return None
    entry = CATALOG["exceptions"].get(bus_id)
    if entry is None:
        entry = next((row for row in CATALOG["series"] if row["from"] <= number <= row["to"]), None)
    if entry is None:
        return None
    return {**{field: entry[field] for field in ("model", "brand", "fuel", "conflict", "confidence", "hypothesis", "note", "euro", "euroBasis", "seriesYear", "engine", "euroConfidence") if field in entry},
            "sources": [CATALOG["sources"][ref] for ref in entry["refs"]]}


def scenario_fuel(bus_id):
    info = vehicle_details(bus_id) or {}
    if info.get("confidence") in {"confirmed", "secondary"}:
        return info.get("fuel")
    return None


def distance(a, b):
    lat, lon, target_lat, target_lon = map(radians, (*a, *b))
    h = sin((target_lat-lat)/2)**2 + cos(lat)*cos(target_lat)*sin((target_lon-lon)/2)**2
    return 12_742_000 * asin(sqrt(min(1, h)))


def nearby_stop(point):
    latlon = point["position"]
    hinted = STOPS.get(point["stop"])
    if hinted and distance(latlon, hinted[1:]) <= 35:
        return hinted
    choices = (STOPS[s] for s in GTFS["route_stops"].get(point["route"], []) if s in STOPS)
    return min((s for s in choices if distance(latlon, s[1:]) <= 35),
               key=lambda s: distance(latlon, s[1:]), default=None)


def classify(track, now):
    last = track[0]
    if now - last["ts"] > 120 or last["ts"] > now + 5:
        return "stale", None, "Ultimo fix oltre la soglia di freschezza"
    stop = nearby_stop(last)
    prev = track[1] if len(track) > 1 else None
    if prev:
        elapsed = last["ts"] - prev["ts"]
        displacement = distance(last["position"], prev["position"])
        if 5 <= elapsed <= 65 and displacement >= max(35, elapsed * 1.5):
            return "moving", None, f"Spostamento GPS di {round(displacement)} m in {elapsed} s"
        if stop and 10 <= elapsed <= 65 and displacement <= 18:
            same_area = distance(prev["position"], stop[1:]) <= 35
            third = track[2] if len(track) > 2 else None
            stable = (third and elapsed < last["ts"] - third["ts"] <= 90
                      and distance(third["position"], last["position"]) <= 18
                      and distance(third["position"], stop[1:]) <= 35)
            feed_stopped = last["status"] in {"STOPPED_AT", "1"} and prev["status"] in {"STOPPED_AT", "1"}
            if same_area and (stable or feed_stopped):
                return "stopped", stop, "Posizioni consecutive stabili vicino a una fermata AMTS"
    return "unknown", None, "Posizioni insufficienti per riconoscere movimento o sosta"


def in_rimessa(position):
    lat, lon = position
    inside = False
    for (a_lat, a_lon), (b_lat, b_lon) in zip(RIMESSA_8, RIMESSA_8[1:]):
        if (a_lat > lat) != (b_lat > lat) and lon < a_lon + (b_lon - a_lon) * (lat - a_lat) / (b_lat - a_lat):
            inside = not inside
    return inside


def sustained_alert(track, condition, kind, minimum_seconds):
    recent = []
    for point in track:
        if recent and recent[-1]["ts"] - point["ts"] > 60:
            break
        if not condition(point):
            break
        recent.append(point)
    if len(recent) < 4:
        return None
    duration = recent[0]["ts"] - recent[-1]["ts"]
    if duration < minimum_seconds:
        return None
    return {"kind": kind, "since": recent[-1]["ts"], "seconds": duration,
            "points": [point["position"] for point in reversed(recent)]}


def active_alerts(track):
    latest = track[0]
    trip = latest["trip"]
    geometry = route_geometry(ROUTES["trips"].get(trip))
    alerts = []
    if geometry:
        deviation = sustained_alert(track, lambda point: point["trip"] == trip
                                    and point["route"] == latest["route"]
                                    and not near_route(point["position"], geometry, DEVIATION_RADIUS),
                                    "deviation", 120)
        if deviation:
            alerts.append(deviation)
    if in_rimessa(latest["position"]):
        depot = sustained_alert(track, lambda point: in_rimessa(point["position"])
                                and distance(point["position"], latest["position"]) <= 40,
                                "depot", 180)
        if depot:
            alerts.append(depot)
    return alerts


def snapshot(tsv, as_of=None):
    now = int(time.time()) if as_of is None else as_of
    fleet = defaultdict(list)
    for line in tsv.splitlines():
        bus, timestamp, lat, lon, route, stop, status, *trip = line.split("\t")
        fleet[bus].append({"ts": int(timestamp) // 1000, "position": [float(lat), float(lon)],
                           "route": route, "stop": stop, "status": status, "trip": next(iter(trip), "")})
    buses = []
    for bus, track in sorted(fleet.items()):
        track.sort(key=lambda point: point["ts"], reverse=True)
        state, stop, evidence = classify(track, now)
        last = track[0]
        bus_id = bus.removeprefix("AMTS-")
        buses.append({"id": bus_id, "ts": last["ts"], "position": last["position"],
                      "line": LABELS.get(last["route"], last["route"]), "state": state,
                      "service": ROUTE_SERVICES.get(last["route"], "unknown"),
                      "stop": stop, "evidence": evidence,
                      "vehicle": vehicle_details(bus_id),
                      "alerts": active_alerts(track) if state != "stale" else [],
                      "trail": [point["position"] for point in reversed(track[:6])]})
    return {"asOf": now, "buses": buses}
