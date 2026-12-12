CREATE OR REPLACE FUNCTION public.bus_dashboard_trip_fixes(bus_name text)
RETURNS TABLE(ts bigint, lat double precision, lon double precision, trip text, route text)
LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $$
    SELECT t.ts,
           max(t.dbl_v) FILTER (WHERE k.key = 'latitude'),
           max(t.dbl_v) FILTER (WHERE k.key = 'longitude'),
           max(t.str_v) FILTER (WHERE k.key = 'trip_id'),
           max(t.str_v) FILTER (WHERE k.key = 'route_id')
    FROM public.device AS d
    JOIN public.ts_kv AS t ON d.id = t.entity_id
    JOIN public.key_dictionary AS k ON k.key_id = t.key
    WHERE d.name = bus_name AND d.name LIKE 'AMTS-%'
      AND t.ts BETWEEN
          (extract(epoch FROM statement_timestamp() - interval '24 hours') * 1000)::bigint
          AND (extract(epoch FROM statement_timestamp() + interval '5 seconds') * 1000)::bigint
      AND k.key IN ('latitude', 'longitude', 'trip_id', 'route_id')
    GROUP BY t.ts
    HAVING max(t.dbl_v) FILTER (WHERE k.key = 'latitude') BETWEEN -90 AND 90
       AND max(t.dbl_v) FILTER (WHERE k.key = 'longitude') BETWEEN -180 AND 180
    ORDER BY t.ts DESC
$$;

REVOKE ALL ON FUNCTION public.bus_dashboard_trip_fixes(text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.bus_dashboard_trip_fixes(text) TO bus_dashboard_reader;
