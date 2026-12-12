\set ON_ERROR_STOP on
BEGIN;
DO $$
BEGIN
    IF current_database() <> 'amts_dev' THEN
        RAISE EXCEPTION 'I dati simulati si applicano al solo database di sviluppo amts_dev';
    END IF;
END $$;

INSERT INTO public.key_dictionary (key_id, key) VALUES
    (1, 'latitude'), (2, 'longitude'), (3, 'route_id'), (4, 'trip_id')
ON CONFLICT DO NOTHING;

INSERT INTO public.device (id, name) VALUES
    ('00000000-0000-4000-8000-000000000001', 'AMTS-DEMO-01'),
    ('00000000-0000-4000-8000-000000000002', 'AMTS-DEMO-02')
ON CONFLICT DO NOTHING;

DELETE FROM public.ts_kv WHERE entity_id IN (
    '00000000-0000-4000-8000-000000000001',
    '00000000-0000-4000-8000-000000000002'
);

INSERT INTO public.ts_kv (entity_id, ts, key, dbl_v, str_v)
SELECT d.id, (extract(epoch FROM statement_timestamp()) * 1000)::bigint - elapsed * 1000,
       value.key, value.coordinate, value.label
FROM public.device AS d
CROSS JOIN (VALUES (20), (40), (60)) AS ages(elapsed)
CROSS JOIN LATERAL (
    VALUES
        (1, 37.5105 - elapsed * 0.000035, NULL),
        (2, 15.0855 + CASE WHEN d.name = 'AMTS-DEMO-01' THEN 0 ELSE 0.004 END, NULL),
        (4, NULL, 'DEMO-TRIP')
) AS value(key, coordinate, label)
WHERE d.id IN ('00000000-0000-4000-8000-000000000001','00000000-0000-4000-8000-000000000002');
COMMIT;
