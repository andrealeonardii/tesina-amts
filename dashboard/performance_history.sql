CREATE OR REPLACE FUNCTION public.bus_dashboard_performance_fixes(report_day date)
RETURNS TABLE(bus text, ts bigint, lat double precision, lon double precision, trip text, route text)
LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $$
    SELECT d.name, fixes.ts, fixes.lat, fixes.lon, fixes.trip, fixes.route
    FROM public.device AS d
    CROSS JOIN LATERAL (
        SELECT t.ts,
               max(t.dbl_v) FILTER (WHERE k.key = 'latitude') AS lat,
               max(t.dbl_v) FILTER (WHERE k.key = 'longitude') AS lon,
               max(t.str_v) FILTER (WHERE k.key = 'trip_id') AS trip,
               max(t.str_v) FILTER (WHERE k.key = 'route_id') AS route
        FROM public.ts_kv AS t
        JOIN public.key_dictionary AS k ON k.key_id = t.key
        WHERE t.entity_id = d.id
          AND t.ts >= (extract(epoch FROM coalesce(
              report_day::timestamp AT TIME ZONE 'Europe/Rome',
              statement_timestamp() - interval '24 hours')) * 1000)::bigint
          AND t.ts < (extract(epoch FROM coalesce(
              (report_day + 1)::timestamp AT TIME ZONE 'Europe/Rome',
              statement_timestamp() + interval '5 seconds')) * 1000)::bigint
          AND k.key IN ('latitude', 'longitude', 'trip_id', 'route_id')
        GROUP BY t.ts
    ) AS fixes
    WHERE d.name LIKE 'AMTS-%' AND fixes.trip IS NOT NULL
      AND fixes.lat BETWEEN -90 AND 90 AND fixes.lon BETWEEN -180 AND 180
    ORDER BY d.name, fixes.ts
$$;

REVOKE ALL ON FUNCTION public.bus_dashboard_performance_fixes(date) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.bus_dashboard_performance_fixes(date) TO bus_dashboard_reader;

-- Mantiene la firma usata dalla dashboard per la finestra mobile.
CREATE OR REPLACE FUNCTION public.bus_dashboard_performance_fixes()
RETURNS TABLE(bus text, ts bigint, lat double precision, lon double precision, trip text, route text)
LANGUAGE sql STABLE
AS $$
    SELECT * FROM public.bus_dashboard_performance_fixes(NULL::date)
$$;

REVOKE ALL ON FUNCTION public.bus_dashboard_performance_fixes() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.bus_dashboard_performance_fixes() TO bus_dashboard_reader;

CREATE TABLE IF NOT EXISTS public.bus_dashboard_daily_reports (
    report_day date PRIMARY KEY,
    summary jsonb NOT NULL,
    generated_at timestamptz NOT NULL DEFAULT now(),
    CHECK (summary->>'day' = to_char(report_day, 'YYYY-MM-DD'))
);
REVOKE ALL ON public.bus_dashboard_daily_reports FROM PUBLIC;
GRANT SELECT ON public.bus_dashboard_daily_reports TO bus_dashboard_reader;

-- Una giornata compressa per la mappa, mai pubblicata sul canale MQTT.
CREATE TABLE IF NOT EXISTS public.bus_dashboard_replays (
    report_day date PRIMARY KEY,
    first_ts bigint NOT NULL, last_ts bigint NOT NULL,
    fixes integer NOT NULL CHECK (fixes > 0),
    arrivals integer NOT NULL,
    payload bytea NOT NULL
);
REVOKE ALL ON public.bus_dashboard_replays FROM PUBLIC;
GRANT SELECT ON public.bus_dashboard_replays TO bus_dashboard_reader;
ALTER TABLE amts_llm.arrival_delays ADD COLUMN IF NOT EXISTS schedule_reconstructed boolean
    GENERATED ALWAYS AS (left(trip_id, 4) = '189_' AND
      (observed_at AT TIME ZONE 'Europe/Rome')::date IN (DATE '2026-12-16',DATE '2026-12-17')) STORED;
CREATE INDEX IF NOT EXISTS arrival_delays_observed_idx ON amts_llm.arrival_delays (observed_at);
CREATE OR REPLACE VIEW amts_llm.delay_days AS
    SELECT report_day, to_timestamp(first_ts) AS first_gps,
           to_timestamp(last_ts) AS last_gps, fixes, arrivals
    FROM public.bus_dashboard_replays;
GRANT SELECT ON amts_llm.delay_days TO bus_llm_reader;
