CREATE OR REPLACE FUNCTION public.bus_dashboard_performance_fixes()
RETURNS TABLE(bus text, ts bigint, lat double precision, lon double precision, trip text, route text)
LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $$
    WITH fixes AS (
        SELECT d.name AS bus, t.ts,
               max(t.dbl_v) FILTER (WHERE k.key = 'latitude') AS lat,
               max(t.dbl_v) FILTER (WHERE k.key = 'longitude') AS lon,
               max(t.str_v) FILTER (WHERE k.key = 'trip_id') AS trip,
               max(t.str_v) FILTER (WHERE k.key = 'route_id') AS route
        FROM public.device AS d
        JOIN public.ts_kv AS t ON t.entity_id = d.id
        JOIN public.key_dictionary AS k ON k.key_id = t.key
        WHERE d.name LIKE 'AMTS-%'
          AND t.ts BETWEEN
              (extract(epoch FROM statement_timestamp() - interval '24 hours') * 1000)::bigint
              AND (extract(epoch FROM statement_timestamp() + interval '5 seconds') * 1000)::bigint
          AND k.key IN ('latitude', 'longitude', 'trip_id', 'route_id')
        GROUP BY d.name, t.ts
    )
    SELECT bus, ts, lat, lon, trip, route
    FROM fixes
    WHERE trip IS NOT NULL AND lat BETWEEN -90 AND 90 AND lon BETWEEN -180 AND 180
    ORDER BY bus, ts
$$;

REVOKE ALL ON FUNCTION public.bus_dashboard_performance_fixes() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.bus_dashboard_performance_fixes() TO bus_dashboard_reader;
