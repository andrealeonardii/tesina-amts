"""Installa la funzione in sola lettura per lo storico della corsa."""
import json
from pathlib import Path
from urllib.request import urlopen

from configure_azure import az, pg_connect, PG, RG, HERE


def main():
    if not PG:
        raise SystemExit("Impostare BUS_PG_SERVER")
    account = az("account", "show")
    if account["name"] != "Azure for Students" or account["state"] != "Enabled":
        raise RuntimeError("Usare la sottoscrizione studenti della tesina")
    folder = Path.home() / ".local/state/tesina-iot-bus" / account["id"]
    credentials = json.loads((folder / "accessi.json").read_text())
    dashboard = json.loads((folder / "dashboard.json").read_text())
    addr = urlopen("https://api.ipify.org", timeout=10).read(64).decode().strip()
    host = PG + ".postgres.database.azure.com"
    from configure_azure import firewall
    firewall("setup-trip-history", addr)
    try:
        with pg_connect(host, "tb_runtime", credentials["pg_runtime"]) as db:
            db.execute((HERE / "trip_history.sql").read_text())
        from history import journey
        with pg_connect(host, "bus_dashboard_reader", dashboard["db"]) as db:
            rows = db.execute("SELECT DISTINCT name FROM public.bus_dashboard_recent_positions").fetchall()
            best = None
            for (bus,) in rows:
                fixes = db.execute(
                    "SELECT * FROM public.bus_dashboard_trip_fixes(%s) ORDER BY ts DESC", (bus,),
                ).fetchall()
                result = journey(fixes)
                if result["count"] > 6 and result["planned"]:
                    best = (bus, result["count"], len(result["planned"]))
                    break
            if best:
                print(f"{best[0]} · {best[1]} fix GPS e {best[2]} punti della geometria GTFS", flush=True)
            else:
                print("Funzione verificata. Nessun esempio GTFS completo nelle posizioni recenti.", flush=True)
    finally:
        az("postgres", "flexible-server", "firewall-rule", "delete", "-g", RG,
           "-s", PG, "-n", "setup-trip-history", "--yes", output="none")


if __name__ == "__main__":
    main()
