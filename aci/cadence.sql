-- Un fix per bus e timestamp GPS. Mediana e P90 pesano ogni intervallo osservato.
WITH sample AS (
  SELECT d.name, t.ts,
         lag(t.ts) OVER (PARTITION BY d.id ORDER BY t.ts) AS prev
  FROM ts_kv t
  JOIN key_dictionary k ON k.key_id = t.key
  JOIN device d ON d.id = t.entity_id
  WHERE k.key = 'latitude' AND d.name LIKE 'AMTS-%'
    AND t.ts BETWEEN (extract(epoch FROM now() - interval '10 minutes') * 1000)::bigint
                 AND (extract(epoch FROM now()) * 1000)::bigint
)
SELECT count(*) AS fixes, count(DISTINCT name) AS buses, count(prev) AS intervals,
       percentile_disc(0.5) WITHIN GROUP (ORDER BY (ts-prev)/1000) AS median_seconds,
       percentile_disc(0.9) WITHIN GROUP (ORDER BY (ts-prev)/1000) AS p90_seconds,
       to_timestamp(min(ts)/1000.0) AS first_fix, to_timestamp(max(ts)/1000.0) AS latest_fix
FROM sample;
