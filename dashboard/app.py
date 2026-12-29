"""Dashboard AMTS su Azure App Service con autenticazione Microsoft Entra."""
from collections import OrderedDict
from datetime import date, datetime
from pathlib import Path
import os
import gzip
import json
import re
import threading
import time

from flask import Flask, Response, abort, jsonify, request, send_from_directory
import psycopg

from fleet import EEV_CNG, snapshot, vehicle_details, scenario_fuel
from history import journey, ROUTES
from gtfs_report import ROME, report
from performance import summarize

WEB = Path(__file__).with_name("web")
app = Flask(__name__, static_folder=None)
lock = threading.Lock()
last_read = 0.0
cached = None
performance_lock = threading.Lock()
performance_cache = OrderedDict()


def connect_readonly():
    return psycopg.connect(
        host=os.environ["BUS_DB_HOST"],
        dbname="thingsboard",
        user="bus_dashboard_reader",
        password=os.environ["BUS_DB_PASSWORD"],
        sslmode="verify-full",
        sslrootcert="/etc/ssl/certs/ca-certificates.crt",
        connect_timeout=6,
        options="-c default_transaction_read_only=on -c statement_timeout=6000",
    )


@app.before_request
def require_identity():
    if not request.headers.get("X-MS-CLIENT-PRINCIPAL-ID"):
        abort(401)


@app.after_request
def security_headers(response):
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@app.get("/")
@app.get("/<any(app.js,style.css,sample.js,collaudo.js,prestazioni.js,mobilita.js,optimization.js,mobilita.css):asset>")
def home(asset="index.html"):
    return send_from_directory(WEB, asset)


@app.get("/collaudo")
def collaudo():
    return send_from_directory(WEB, "collaudo.html")


@app.get("/prestazioni")
def prestazioni():
    return send_from_directory(WEB, "prestazioni.html")


@app.get("/api/prestazioni/giorni")
def performance_days():
    try:
        with connect_readonly() as db:
            days = db.execute("""
                SELECT report_day FROM public.bus_dashboard_daily_reports
                WHERE (summary->>'trips')::integer > 0
                  AND report_day < (now() AT TIME ZONE 'Europe/Rome')::date
                ORDER BY report_day
            """).fetchall()
    except psycopg.Error as error:
        app.logger.warning("Elenco giornate non disponibile (%s)", type(error).__name__)
        return jsonify(error="Elenco giornate non disponibile"), 503
    return jsonify([day.isoformat() for (day,) in days])


@app.get("/api/prestazioni")
def performance():
    today = datetime.now(ROME).date()
    selected = request.args.get("day")
    day = None
    if selected is not None:
        try:
            day = date.fromisoformat(selected)
        except ValueError:
            abort(400)
        if selected != day.isoformat() or day > today:
            abort(400)

    # Le giornate concluse non devono attendere il calcolo della finestra mobile.
    if day and day < today:
        try:
            with connect_readonly() as db:
                row = db.execute(
                    "SELECT summary FROM public.bus_dashboard_daily_reports WHERE report_day = %s",
                    (day,),
                ).fetchone()
        except psycopg.Error as error:
            app.logger.warning("Riepilogo non disponibile (%s)", type(error).__name__)
            return jsonify(error="Storico di rete non disponibile"), 503
        if row:
            return jsonify(row[0])
        return jsonify(day=selected, pending=True), 202

    with performance_lock:
        cached_day = performance_cache.get(day)
        if cached_day and time.monotonic() - cached_day[0] < 300:
            performance_cache.move_to_end(day)
            return jsonify(cached_day[1])
        try:
            with connect_readonly() as db:
                db.execute("SET LOCAL statement_timeout = '22s'")
                as_of = int(time.time())
                rows = db.execute(
                    "SELECT * FROM public.bus_dashboard_performance_fixes(%s::date)", (day,)
                ).fetchall()
        except psycopg.Error as error:
            app.logger.warning("Storico di rete non disponibile (%s)", type(error).__name__)
            if cached_day:
                return jsonify(**cached_day[1], stale=True)
            return jsonify(error="Storico di rete non disponibile"), 503
        summary = summarize(rows, as_of)
        summary["day"] = selected
        performance_cache[day] = (time.monotonic(), summary)
        performance_cache.move_to_end(day)
        if len(performance_cache) > 10:
            performance_cache.popitem(last=False)
        return jsonify(summary)


@app.get("/api/fleet")
def fleet():
    global last_read, cached
    with lock:
        if not last_read or time.monotonic() - last_read >= 25:
            last_read = time.monotonic()
            try:
                with connect_readonly() as db:
                    rows = db.execute(
                        "SELECT name, ts, lat, lon, route, stop, status, trip "
                        "FROM public.bus_dashboard_recent_positions ORDER BY name, ts DESC"
                    )
                    tsv = "\n".join("\t".join("" if value is None else str(value) for value in row) for row in rows)
                    cached = snapshot(tsv)
            except (psycopg.Error, KeyError) as error:
                app.logger.warning("Lettura PostgreSQL interrotta (%s)", type(error).__name__)
                cached = None
        if cached is None:
            return jsonify(error="Lettura Azure non disponibile"), 503
        return jsonify(cached)


@app.get("/api/fleet/<bus_id>/journey")
def trip(bus_id):
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,80}", bus_id):
        abort(404)
    try:
        with connect_readonly() as db:
            data = journey(db.execute(
                "SELECT ts, lat, lon, trip, route FROM public.bus_dashboard_trip_fixes(%s) ORDER BY ts DESC",
                ("AMTS-" + bus_id,),
            ).fetchall())
    except (psycopg.Error, KeyError) as error:
        app.logger.warning("Lettura della corsa interrotta (%s)", type(error).__name__)
        return jsonify(error="Percorso GPS non disponibile"), 503
    return jsonify(data)


@app.get("/api/collaudo/<bus_id>")
def collaudo_bus(bus_id):
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,80}", bus_id):
        abort(404)
    try:
        with connect_readonly() as db:
            rows = db.execute(
                "SELECT ts, lat, lon, trip, route FROM public.bus_dashboard_trip_fixes(%s) ORDER BY ts DESC",
                ("AMTS-" + bus_id,),
            ).fetchall()
        return jsonify(report(rows))
    except psycopg.Error as error:
        app.logger.warning("Lettura per il collaudo interrotta (%s)", type(error).__name__)
        return jsonify(error="GPS non disponibili"), 503


@app.get("/api/replay")
def replay_days():
    with connect_readonly() as db:
        days = db.execute("""
            SELECT report_day, first_ts, last_ts, fixes FROM public.bus_dashboard_replays
            ORDER BY report_day DESC
        """).fetchall()
    return jsonify([dict(day=d.isoformat(), start=a, end=b, count=c) for d, a, b, c in days])


@app.get("/api/replay/<day>")
def replay_data(day):
    try:
        selected = date.fromisoformat(day)
    except ValueError:
        abort(404)
    with connect_readonly() as db:
        row = db.execute("SELECT payload FROM public.bus_dashboard_replays WHERE report_day=%s",
                         (selected,)).fetchone()
    if not row:
        abort(404)
    return Response(bytes(row[0]), mimetype="application/json", headers={"Content-Encoding": "gzip"})


@app.get("/mobilita")
def mobility():
    return send_from_directory(WEB, "mobilita.html")


def service_response(payload):
    raw = json.dumps(payload,separators=(",",":"),allow_nan=False).encode()
    if request.accept_encodings["gzip"]:
        return Response(gzip.compress(raw,3),mimetype="application/json",
                        headers={"Content-Encoding":"gzip","Vary":"Accept-Encoding"})
    return Response(raw,mimetype="application/json")


@app.get("/api/copertura")
def service_map():
    from service_metrics import calendar, coverage
    dates = calendar()
    today = datetime.now(ROME).date().isoformat()
    day = request.args.get("day") or (today if today in dates else dates[-1] if dates else None)
    if day not in dates:
        abort(404)
    from fleet import STOPS
    compiled = WEB.parent / "service-days" / (day+".json")
    if compiled.is_file():
        plan = json.loads(compiled.read_text())
        plan["stops"] = {s:STOPS[s] for p in plan["paths"] for s in p["stops"] if s in STOPS}
        plan["shapes"] = {p["shape"]:ROUTES["shapes"][p["shape"]] for p in plan["paths"]
                          if p["shape"] in ROUTES["shapes"]}
    else:
        plan = coverage(day)
    return service_response(dict(days=dates,day=day,**plan))


@app.get("/api/copertura/gps")
def coverage_gps():
    try:
        day = date.fromisoformat(request.args.get("day",""))
    except ValueError:
        abort(404)
    with connect_readonly() as db:
        data = db.execute("SELECT metrics->'paths' FROM public.bus_dashboard_mobility WHERE report_day=%s",
                          (day,)).fetchone()
    lines = {}
    for line,_,_,_,_,plan,gps in (data[0] if data else []):
        counts = lines.setdefault(line,[0,0])
        counts[0] += plan
        counts[1] += gps
    return jsonify(lines)


pace_lock = threading.Lock()
pace_cache = {}


@app.get("/api/tempi")
def service_pace():
    from collections import defaultdict
    from service_metrics import hourly
    today = datetime.now(ROME).date()
    if request.args.get("today"):
        with pace_lock:
            if pace_cache.get("day")!=today or time.monotonic()-pace_cache["at"]>=300:
                tracks = defaultdict(list)
                try:
                    with connect_readonly() as db:
                        db.execute("SET LOCAL statement_timeout='15s'")
                        for bus,ms,lat,lon,trip,route in db.execute(
                                "SELECT * FROM public.bus_dashboard_performance_fixes(%s::date)",(today,)):
                            tracks[bus].append([ms//1000,lat,lon,trip,route])
                except psycopg.Error:
                    return jsonify(error="GPS di oggi non disponibili"),503
                pace_cache.update(day=today,record=hourly(tracks),at=time.monotonic())
            return service_response({str(today):pace_cache["record"]})
    try:
        with connect_readonly() as db:
            days = {str(d):item for d,item in db.execute(
                "SELECT report_day,metrics->'hourly' FROM public.bus_dashboard_mobility ORDER BY 1")
                if item and item["rows"]}
    except psycopg.Error:
        return jsonify(error="Archivio non disponibile"),503
    return service_response(dict(days=days,today=str(today)))


@app.get("/api/ottimizzazione")
def optimization_api():
    from optimization import compare
    try:
        with connect_readonly() as db:
            days = db.execute("""
                SELECT report_day, metrics->'duties', metrics->'environment'
                FROM public.bus_dashboard_mobility ORDER BY report_day
            """).fetchall()
    except psycopg.Error:
        return jsonify(error="Storico non disponibile"), 503
    if any(p is None or e is None for _,p,e in days):
        return jsonify(error="Preparazione dello storico in corso"), 503
    raw = json.dumps(compare(days),separators=(",",":"),allow_nan=False).encode()
    if request.accept_encodings["gzip"]:
        return Response(gzip.compress(raw,3),mimetype="application/json",
                        headers={"Content-Encoding":"gzip","Vary":"Accept-Encoding"})
    return Response(raw,mimetype="application/json")


@app.get("/api/mobilita")
def mobility_api():
    selected = request.args.get("day")
    try:
        with connect_readonly() as db:
            days = [row[0].isoformat() for row in db.execute(
                "SELECT report_day FROM public.bus_dashboard_mobility ORDER BY report_day DESC")]
            if not days:
                return jsonify(days=[])
            selected = selected or days[0]
            if selected not in days:
                abort(404)
            totals = db.execute("""
                SELECT v->>0, sum((v->>2)::numeric)::float, count(*)
                FROM public.bus_dashboard_mobility
                CROSS JOIN LATERAL jsonb_array_elements(metrics->'vehicles') AS v
                GROUP BY 1 ORDER BY 1
            """).fetchall()
            history_env = {}
            for (env,) in db.execute("SELECT metrics->'environment' FROM public.bus_dashboard_mobility"):
                for bus, values in (env or {}).items():
                    previous = history_env.setdefault(bus, [0]*len(values))
                    history_env[bus] = [a+b for a,b in zip(previous,values)]
            # Una settimana civile fino al giorno scelto, con eventuali lacune.
            rows = db.execute("""
                SELECT report_day, (CASE WHEN report_day=%s::date THEN metrics - 'hourly' - 'duties'
                    ELSE metrics - 'hourly' - 'duties' - 'grid' - 'environment' - 'paths' - 'vehicles' END)::text
                FROM public.bus_dashboard_mobility
                WHERE report_day BETWEEN %s::date - 6 AND %s::date ORDER BY report_day
            """, (selected, selected, selected)).fetchall()
    except psycopg.Error as error:
        app.logger.warning("Mobilità non disponibile (%s)", type(error).__name__)
        return jsonify(error="Indicatori non disponibili"), 503
    data = {"days": days, "day": selected, "week": {}}
    for day, metrics in rows:
        item = json.loads(metrics)
        data["week"][day.isoformat()] = {"pace": item["pace"], "first": item["first"], "last": item["last"]}
        if day.isoformat() == selected:
            data.update(item)
    data["eevFactors"] = EEV_CNG
    data["historyEnvironment"] = history_env
    data["historyFleet"] = [[bus, scenario_fuel(bus), km, n] for bus, km, n in totals]
    data["catalog"] = {bus: vehicle_details(bus) for bus, _, _ in totals}
    data["shapes"] = {key: ROUTES["shapes"][key] for key in {r[1] for r in data["paths"]}
                      if key in ROUTES["shapes"]}
    raw = json.dumps(data, separators=(",", ":"), allow_nan=False).encode()
    if request.accept_encodings["gzip"]:
        return Response(gzip.compress(raw, 3), mimetype="application/json",
                        headers={"Content-Encoding": "gzip", "Vary": "Accept-Encoding"})
    return Response(raw, mimetype="application/json")
