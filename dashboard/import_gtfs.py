"""Produce il catalogo locale da un archivio GTFS ufficiale AMTS."""
import csv
import io
import json
from pathlib import Path
import sys
import zipfile


def rows(archive, name):
    with archive.open(name + ".txt") as source:
        yield from csv.DictReader(io.TextIOWrapper(source, encoding="utf-8-sig"))


def route_services(boundaries, stops, route_stops):
    """Classify each route by the municipalities of its scheduled stops."""
    from osgeo import ogr

    source = ogr.Open(boundaries)
    if source is None:
        raise ValueError(f"Unable to read municipal boundaries: {boundaries}")
    municipalities = {}
    for feature in source.GetLayer():
        code = feature.GetField("PRO_COM_T")
        geometry = feature.GetGeometryRef().Clone()
        municipalities[code] = (geometry, geometry.GetEnvelope())
    catania = "087015"
    if catania not in municipalities:
        raise ValueError("The municipal boundaries must include Catania")

    stop_municipalities = {}
    point = ogr.Geometry(ogr.wkbPoint)
    for stop_id, (_, lat, lon) in stops.items():
        point.SetPoint_2D(0, lon, lat)
        matches = [code for code, (geometry, (west, east, south, north)) in municipalities.items()
                   if west <= lon <= east and south <= lat <= north and geometry.Intersects(point)]
        if len(matches) == 1:
            stop_municipalities[stop_id] = matches[0]

    services = {}
    for route_id, stop_ids in route_stops.items():
        codes = {stop_municipalities.get(stop_id) for stop_id in stop_ids}
        known_codes = codes - {None}
        if len(known_codes) > 1:
            services[route_id] = "interurban"
        elif known_codes and None not in codes:
            services[route_id] = "urban" if catania in known_codes else "local"
    return services


with zipfile.ZipFile(sys.argv[1]) as archive:
    stops = {s["stop_id"]: [s["stop_name"], float(s["stop_lat"]), float(s["stop_lon"])]
             for s in rows(archive, "stops") if s["stop_lat"] and s["stop_lon"]}
    routes = {r["route_id"]: r["route_short_name"] or r["route_id"] for r in rows(archive, "routes")}
    trip_rows = list(rows(archive, "trips"))
    trips = {t["trip_id"]: t["route_id"] for t in trip_rows}
    trip_shapes = {t["trip_id"]: t["shape_id"] for t in trip_rows if t.get("shape_id")}
    shapes = {}
    if "shapes.txt" in archive.namelist():
        for point in rows(archive, "shapes"):
            coordinates = [round(float(point["shape_pt_lat"]), 6), round(float(point["shape_pt_lon"]), 6)]
            shapes.setdefault(point["shape_id"], []).append((int(point["shape_pt_sequence"]), coordinates))
    route_stops = {r: set() for r in routes}
    for stop_time in rows(archive, "stop_times"):
        route_stops[trips[stop_time["trip_id"]]].add(stop_time["stop_id"])
    path = Path(__file__).with_name("gtfs.json")
    services = route_services(sys.argv[2], stops, route_stops) if len(sys.argv) > 2 else {}
    path.write_text(json.dumps({"stops": stops, "routes": routes, "route_services": services,
                                "route_stops": {r: sorted(s) for r, s in route_stops.items()}},
                               ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    path.with_name("shapes.json").write_text(json.dumps({
        "trips": trip_shapes, "shapes": {k: [point for _, point in sorted(v)] for k, v in shapes.items()},
    }, separators=(",", ":")), encoding="utf-8")
    print(f"{len(stops)} fermate e {len(routes)} linee AMTS")
