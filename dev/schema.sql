\set ON_ERROR_STOP on
DO $$
BEGIN
    IF current_database() <> 'amts_dev' THEN
        RAISE EXCEPTION 'Questo schema si applica al solo database di sviluppo amts_dev';
    END IF;
END $$;

CREATE ROLE bus_dashboard_reader LOGIN NOINHERIT;
CREATE TABLE public.device (id uuid PRIMARY KEY, name text NOT NULL UNIQUE);
CREATE TABLE public.key_dictionary (key_id int PRIMARY KEY, key text NOT NULL UNIQUE);
CREATE TABLE public.ts_kv (
    entity_id uuid NOT NULL REFERENCES public.device(id),
    key int NOT NULL REFERENCES public.key_dictionary(key_id),
    ts bigint NOT NULL,
    dbl_v double precision,
    str_v text,
    PRIMARY KEY (entity_id, key, ts)
);
