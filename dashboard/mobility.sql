CREATE TABLE IF NOT EXISTS public.bus_dashboard_mobility (
    report_day date PRIMARY KEY REFERENCES public.bus_dashboard_replays(report_day),
    metrics jsonb NOT NULL,
    generated_at timestamptz NOT NULL DEFAULT now()
);
REVOKE ALL ON public.bus_dashboard_mobility FROM PUBLIC;
GRANT SELECT ON public.bus_dashboard_mobility TO bus_dashboard_reader;
