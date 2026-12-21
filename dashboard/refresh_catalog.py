"""Aggiorna catalogo, metadati dei replay e indicatori senza riscrivere i GPS."""
from collections import Counter
import gzip
import json

from psycopg.types.json import Jsonb
from fleet import CATALOG, vehicle_details
from mobility import calculate


def refresh(db, apply=False):
    numbers = {str(n) for e in CATALOG["series"] for n in range(e["from"], e["to"]+1)}
    numbers.update(CATALOG["exceptions"])
    entries = []
    for num in sorted(numbers):
        v = vehicle_details(num)
        entries.append(("AMTS-"+num, v.get("model"), v.get("brand"), v.get("fuel"),
                        v.get("conflict",False), [url for _,url in v["sources"]],
                        v["confidence"], v.get("hypothesis"), v.get("note"), v.get("euro"), v.get("euroBasis"),
                        v.get("seriesYear"), v.get("engine"), v.get("euroConfidence")))
    with db.transaction():
        days = db.execute("""SELECT r.report_day, r.fixes, m.metrics->'vehicles'
            FROM public.bus_dashboard_replays r LEFT JOIN public.bus_dashboard_mobility m USING(report_day)
            ORDER BY report_day""").fetchall()
    counts = {}
    updates = []
    for day, fixes, old in days:
        with db.transaction():
            blob = db.execute("SELECT payload FROM public.bus_dashboard_replays WHERE report_day=%s",
                              (day,)).fetchone()[0]
        replay = json.loads(gzip.decompress(blob))
        tracks = replay["tracks"]
        if sum(map(len, tracks.values())) != fixes:
            raise ValueError(f"GPS incompleti {day}")
        replay["vehicles"] = {bus:vehicle_details(bus) for bus in tracks}
        metrics = calculate(day, tracks)
        if old is not None and {b:k for b,_,k in old} != {b:k for b,_,k in metrics["vehicles"]}:
            raise ValueError(f"Percorrenze diverse {day}")
        counts.update({b:f for b,f,k in metrics["vehicles"]})
        payload = gzip.compress(json.dumps(replay,separators=(",",":"),allow_nan=False).encode(),3)
        updates.append((day, payload, metrics))
        print(day, Counter(f for b,f,k in metrics["vehicles"]),flush=True)
    print("Matricole distinte",len(counts),Counter(counts.values()),flush=True)
    if not apply:
        return
    with db.transaction():
        db.execute("SET LOCAL lock_timeout='5s'")
        db.execute("SELECT pg_advisory_xact_lock(20895479)")
        for day,payload,metrics in updates:
            db.execute("UPDATE public.bus_dashboard_replays SET payload=%s WHERE report_day=%s",(payload,day))
            db.execute("""INSERT INTO public.bus_dashboard_mobility(report_day,metrics)
                        VALUES (%s,%s) ON CONFLICT(report_day) DO UPDATE
                        SET metrics=excluded.metrics, generated_at=now()""",(day,Jsonb(metrics)))
        db.execute("""ALTER TABLE amts_llm.vehicle_catalog
            ADD COLUMN IF NOT EXISTS confidence text,
            ADD COLUMN IF NOT EXISTS hypothesis text,
            ADD COLUMN IF NOT EXISTS euro_class text, ADD COLUMN IF NOT EXISTS euro_basis text,
            ADD COLUMN IF NOT EXISTS series_year text, ADD COLUMN IF NOT EXISTS engine text,
            ADD COLUMN IF NOT EXISTS euro_confidence text, ADD COLUMN IF NOT EXISTS source_note text""")
        with db.cursor() as cur:
            cur.executemany("""INSERT INTO amts_llm.vehicle_catalog
                (name,model,brand,fuel,source_conflict,source_urls,confidence,hypothesis,source_note,euro_class,euro_basis,series_year,engine,euro_confidence)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                ON CONFLICT(name) DO UPDATE SET model=excluded.model,brand=excluded.brand,
                fuel=excluded.fuel,source_conflict=excluded.source_conflict,source_urls=excluded.source_urls,
                confidence=excluded.confidence,hypothesis=excluded.hypothesis,source_note=excluded.source_note,
                euro_class=excluded.euro_class,euro_basis=excluded.euro_basis,
                series_year=excluded.series_year,engine=excluded.engine,euro_confidence=excluded.euro_confidence""", entries)
