CREATE OR REPLACE VIEW public.bus_dashboard_recent_positions AS
WITH fixes AS (
    SELECT d.name, t.ts,
           max(t.dbl_v) FILTER (WHERE k.key = 'latitude') AS lat,
           max(t.dbl_v) FILTER (WHERE k.key = 'longitude') AS lon,
           max(t.str_v) FILTER (WHERE k.key = 'route_id') AS route,
           max(t.str_v) FILTER (WHERE k.key = 'stop_id') AS stop,
           max(t.str_v) FILTER (WHERE k.key = 'current_status') AS status,
           max(t.str_v) FILTER (WHERE k.key = 'trip_id') AS trip
    FROM public.ts_kv AS t
    JOIN public.device AS d ON d.id = t.entity_id
    JOIN public.key_dictionary AS k ON k.key_id = t.key
    WHERE d.name LIKE 'AMTS-%'
      AND t.ts >= (extract(epoch FROM statement_timestamp()) * 1000)::bigint - 300000
      AND k.key IN ('latitude', 'longitude', 'route_id', 'stop_id', 'current_status', 'trip_id')
    GROUP BY d.name, t.ts
)
SELECT name, ts, lat, lon, route, stop, status, trip
FROM fixes
WHERE lat BETWEEN -90 AND 90 AND lon BETWEEN -180 AND 180;

REVOKE ALL ON public.bus_dashboard_recent_positions FROM PUBLIC;
GRANT SELECT ON public.bus_dashboard_recent_positions TO bus_dashboard_reader;
