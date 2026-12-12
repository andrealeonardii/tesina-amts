"""Ricostruisce la corsa osservata senza disegnare linee nei vuoti GPS."""
import json
from functools import lru_cache
from math import cos, radians
from pathlib import Path

ROUTES = json.loads(Path(__file__).with_name("shapes.json").read_text())


@lru_cache(maxsize=256)
def route_geometry(shape_id):
    shape = ROUTES["shapes"].get(shape_id, ())
    if len(shape) < 2:
        return None
    scale = 111_195 * cos(radians(shape[0][0]))
    vertices = [(lon * scale, lat * 111_195) for lat, lon in shape]
    segments = []
    for (x, y), (end_x, end_y) in zip(vertices, vertices[1:]):
        dx, dy = end_x - x, end_y - y
        if dx or dy:
            segments.append((x, y, dx, dy, dx * dx + dy * dy))
    return (scale, segments) if segments else None


def near_route(position, geometry, radius):
    lat, lon = position
    scale, segments = geometry
    px, py = lon * scale, lat * 111_195
    for x, y, dx, dy, norm in segments:
        fraction = max(0, min(1, ((px - x) * dx + (py - y) * dy) / norm))
        if (px - x - fraction * dx)**2 + (py - y - fraction * dy)**2 <= radius**2:
            return True
    return False


def journey(rows):
    if not rows:
        return {"segments": [], "planned": [], "count": 0}
    newest, _, _, latest_trip, latest_route = rows[0]
    trip = latest_trip or next(
        (row[3] for row in rows if row[3] and newest - row[0] <= 90_000
         and (not latest_route or row[4] == latest_route)), None
    )
    fixes = []
    for row in rows:
        timestamp, _, _, row_trip, row_route = row
        if fixes and fixes[-1][0] - timestamp > 45 * 60_000:
            break
        if trip:
            if row_trip and row_trip != trip:
                break
            if latest_route and row_route and row_route != latest_route:
                break
            if not row_trip and fixes and fixes[-1][0] - timestamp > 120_000:
                break
        elif newest - timestamp > 30 * 60_000 or (fixes and (
            fixes[-1][0] - timestamp > 120_000 or
            (latest_route and row_route and row_route != latest_route)
        )):
            break
        fixes.append(row)

    segments = []
    previous_ts = None
    for timestamp, lat, lon, _, _ in reversed(fixes):
        if previous_ts is None or timestamp - previous_ts > 120_000:
            segments.append([])
        segments[-1].append([lat, lon])
        previous_ts = timestamp
    shape_id = ROUTES["trips"].get(trip)
    return {
        "trip": trip, "count": len(fixes), "segments": segments,
        "planned": ROUTES["shapes"].get(shape_id, []),
        "from": fixes[-1][0] // 1000 if fixes else None, "to": newest // 1000,
    }
