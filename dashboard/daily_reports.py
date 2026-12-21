"""Calcola le giornate concluse, con una transazione per giorno."""

from datetime import date, datetime
import time

from psycopg.types.json import Jsonb

from gtfs_report import ROME
from performance import summarize
from replay import store_day

FIRST_DAY = date(2026, 12, 10)


def prepare_reports(db):
    today = datetime.now(ROME).date()
    with db.transaction():
        missing = db.execute("""
            SELECT %s::date + offset_days AS day
            FROM generate_series(0, %s::date - %s::date - 1) AS offset_days
            WHERE NOT EXISTS (
                SELECT 1 FROM public.bus_dashboard_daily_reports r
                WHERE r.report_day = %s::date + offset_days
            )
            ORDER BY day DESC
        """, (FIRST_DAY, today, FIRST_DAY, FIRST_DAY)).fetchall()

    for (day,) in missing:
        with db.transaction():
            db.execute("SET LOCAL statement_timeout = '120s'")
            rows = db.execute(
                "SELECT * FROM public.bus_dashboard_performance_fixes(%s::date)", (day,)
            ).fetchall()
            estimates = []
            summary = summarize(rows, int(time.time()), estimates)
            store_day(db, day, rows, estimates)
            summary["day"] = day.isoformat()
            db.execute("""
                INSERT INTO public.bus_dashboard_daily_reports (report_day, summary)
                VALUES (%s, %s) ON CONFLICT (report_day) DO NOTHING
            """, (day, Jsonb(summary)))
            del rows
        print(day, summary["trips"], "corse confrontabili", flush=True)
