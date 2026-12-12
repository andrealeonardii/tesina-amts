"""Configura accesso, lettura PostgreSQL e ZIP della dashboard App Service."""
import argparse
import ipaddress
import json
import os
from pathlib import Path
import secrets
import subprocess
import tempfile
import time
import zipfile
from urllib.request import Request, urlopen

import psycopg
from psycopg import sql

HERE = Path(__file__).resolve().parent
RG = "rg-tesina-bus-aci"
WEB = os.getenv("BUS_WEB_APP")
PG = os.getenv("BUS_PG_SERVER")
APP_ID = os.getenv("BUS_ENTRA_APP_ID")
AZ = os.environ.get("AZ_BIN", "az")
API = "2024-11-01"


def az(*args, output="json"):
    process = subprocess.run([AZ, *args, "--only-show-errors", "-o", output],
                             text=True, capture_output=True, timeout=960)
    if process.returncode:
        # Non includere argomenti o risposte che potrebbero contenere segreti.
        raise RuntimeError(f"Operazione Azure fallita ({' '.join(args[:3])})")
    return json.loads(process.stdout) if output == "json" else process.stdout.strip()


def payload_call(payload, operation):
    with tempfile.NamedTemporaryFile(mode="w", suffix=".json") as tmp:
        json.dump(payload, tmp)
        tmp.flush()
        return operation("@" + tmp.name)


def firewall(name, addr):
    ip = str(ipaddress.IPv4Address(addr))
    az("postgres", "flexible-server", "firewall-rule", "create", "-g", RG,
       "-s", PG, "-n", name, "--start-ip-address", ip, "--end-ip-address", ip, output="none")


def remove_setup():
    az("postgres", "flexible-server", "firewall-rule", "delete", "-g", RG,
       "-s", PG, "-n", "setup-dashboard", "--yes", output="none")


def pg_connect(host, name, password):
    return psycopg.connect(host=host, dbname="thingsboard", user=name, password=password,
                           sslmode="verify-full", sslrootcert="/etc/ssl/certs/ca-certificates.crt",
                           connect_timeout=9)


def prepare_database(host, existing, password):
    addr = urlopen("https://api.ipify.org", timeout=10).read(64).decode().strip()
    firewall("setup-dashboard", addr)
    try:
        with pg_connect(host, "buspgadmin", existing["pg_admin"]) as db:
            if db.execute("SELECT 1 FROM pg_roles WHERE rolname='bus_dashboard_reader'").fetchone() is None:
                db.execute(sql.SQL("CREATE ROLE bus_dashboard_reader LOGIN PASSWORD {}").format(sql.Literal(password)))
        with pg_connect(host, "tb_runtime", existing["pg_runtime"]) as db:
            db.execute((HERE / "dashboard_view.sql").read_text())
        with pg_connect(host, "bus_dashboard_reader", password) as db:
            count = db.execute("SELECT count(*) FROM public.bus_dashboard_recent_positions").fetchone()[0]
            direct = db.execute("SELECT has_table_privilege('public.ts_kv','SELECT'), "
                                "has_table_privilege('public.bus_dashboard_recent_positions','INSERT')").fetchone()
            if any(direct):
                raise RuntimeError("Il ruolo dashboard ha più privilegi del previsto")
            print(f"Lettura tramite la vista verificata ({count} fix).", flush=True)
    finally:
        remove_setup()


def configure_auth(site, tenant, identities):
    registration = {
        "clientId": APP_ID,
        "clientSecretSettingName": "BUS_ENTRA_SECRET",
        "openIdIssuer": f"https://login.microsoftonline.com/{tenant}/v2.0",
    }
    settings = {
        "platform": {"enabled": True, "runtimeVersion": "~1"},
        "globalValidation": {"requireAuthentication": True, "unauthenticatedClientAction": "RedirectToLoginPage",
                             "redirectToProvider": "azureactivedirectory"},
        "httpSettings": {"requireHttps": True},
        "identityProviders": {"azureActiveDirectory": {
            "enabled": True, "registration": registration,
            "validation": {"defaultAuthorizationPolicy": {"allowedPrincipals": {"identities": identities}}},
        }},
    }
    url = f"https://management.azure.com{site['id']}/config/authsettingsV2?api-version={API}"
    payload_call({"properties": settings}, lambda path: az(
        "rest", "--method", "put", "--url", url, "--body", path, output="none"))
    check = az("rest", "--url", url)["properties"]
    allowed = check["identityProviders"]["azureActiveDirectory"]["validation"]["defaultAuthorizationPolicy"]["allowedPrincipals"]["identities"]
    if not check["globalValidation"]["requireAuthentication"] or set(allowed) != set(identities):
        raise RuntimeError("Autenticazione App Service non confermata")


def deploy():
    with tempfile.TemporaryDirectory() as work:
        bundle = Path(work) / "dashboard.zip"
        vendor = os.environ.get("BUS_DASHBOARD_VENDOR")
        files = [HERE / name for name in ("app.py", "fleet.py", "history.py", "gtfs_report.py", "performance.py",
                                          "gtfs.json", "shapes.json", "schedule.json.gz",
                                          "vehicle_catalog.json", "requirements.txt")]
        files.extend((HERE / "web").iterdir())
        with zipfile.ZipFile(bundle, "w", compression=zipfile.ZIP_DEFLATED) as package:
            for file in files:
                package.write(file, file.relative_to(HERE))
            if vendor:
                deps = Path(vendor)
                for file in deps.rglob("*"):
                    relative = file.relative_to(deps)
                    if file.is_file() and "__pycache__" not in relative.parts and relative.parts[0] != "bin":
                        package.write(file, Path("vendor") / relative)
        if vendor:
            token = az("account", "get-access-token", "--query", "accessToken", output="tsv")
            request = Request(f"https://{WEB}.scm.azurewebsites.net/api/zip/site/wwwroot/",
                              data=bundle.read_bytes(), method="PUT",
                              headers={"Authorization": "Bearer " + token, "Content-Type": "application/zip"})
            with urlopen(request, timeout=90) as response:
                print("Pacchetto precompilato caricato:", response.status, flush=True)
            az("webapp", "restart", "-g", RG, "-n", WEB, output="none")
            return
        process = subprocess.run([AZ, "webapp", "deploy", "-g", RG, "-n", WEB, "--src-path",
                                  str(bundle), "--type", "zip", "--async", "true", "--track-status", "false",
                                  "--only-show-errors"], timeout=300)
        process.check_returncode()


def configure_egress(site, pg_id, observed=None):
    ips = {ipaddress.IPv4Address(ip) for ip in (site.get("outboundIpAddresses") or "").split(",") if ip}
    if observed:
        if observed not in (site.get("possibleOutboundIpAddresses") or "").split(","):
            raise RuntimeError("L'indirizzo osservato non appartiene alla Web App")
        ips = {ipaddress.IPv4Address(observed)}
    if not ips:
        raise RuntimeError("Indirizzi di uscita App Service mancanti")
    if not all(ip.is_global for ip in ips):
        raise RuntimeError("Indirizzi di uscita App Service mancanti o non validi")
    rules = {f"dashboard-{str(ip).replace('.', '-')}": str(ip) for ip in ips}
    root = f"https://management.azure.com{pg_id}/firewallRules"
    api_version = "api-version=2024-08-01"
    have = az("rest", "--url", f"{root}?{api_version}")["value"]
    for rule in have:
        properties = rule["properties"]
        if rules.get(rule["name"]) == properties["startIpAddress"] == properties["endIpAddress"]:
            del rules[rule["name"]]
    for name, ip in sorted(rules.items()):
        params = {"properties": {"startIpAddress": ip, "endIpAddress": ip}}
        for attempt in range(24):
            try:
                payload_call(params, lambda body: az("rest", "--method", "put", "--url",
                                                    f"{root}/{name}?{api_version}", "--body", body,
                                                    output="none"))
                break
            except RuntimeError:
                if attempt == 23:
                    raise
                time.sleep(5)


def publish_app(site, pg_id):
    configure_egress(site, pg_id)
    startup = "gunicorn --bind=0.0.0.0:8000 --workers=1 --threads=4 --timeout=45 app:app"
    if os.environ.get("BUS_DASHBOARD_VENDOR"):
        az("webapp", "config", "appsettings", "set", "-g", RG, "-n", WEB, "--settings",
           "SCM_DO_BUILD_DURING_DEPLOYMENT=false", "ENABLE_ORYX_BUILD=false", output="none")
        startup = "cd /home/site/wwwroot && PYTHONPATH=/home/site/wwwroot/vendor python -m " + startup
    az("webapp", "config", "set", "-g", RG, "-n", WEB, "--startup-file", startup, output="none")
    print("Distribuzione della dashboard su App Service.", flush=True)
    deploy()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--guest-id", help="Object ID dell'ospite già invitato")
    parser.add_argument("--auth-only", action="store_true")
    parser.add_argument("--resume-web", action="store_true")
    parser.add_argument("--observed-egress")
    args = parser.parse_args()
    if not WEB or not PG:
        parser.error("Impostare BUS_WEB_APP e BUS_PG_SERVER per l'ambiente Azure scelto")
    if not (args.resume_web or args.observed_egress) and not APP_ID:
        parser.error("Impostare BUS_ENTRA_APP_ID per configurare il login")
    os.umask(0o077)
    account = az("account", "show")
    site = az("webapp", "show", "-g", RG, "-n", WEB)
    if not site["httpsOnly"]:
        raise RuntimeError("Impostare HTTPS Only sulla risorsa prima di pubblicare")
    pg_id = f"/subscriptions/{account['id']}/resourceGroups/{RG}/providers/Microsoft.DBforPostgreSQL/flexibleServers/{PG}"
    if args.observed_egress:
        configure_egress(site, pg_id, observed=args.observed_egress)
        print("Indirizzo osservato del worker autorizzato nel firewall.", flush=True)
        return
    if args.resume_web:
        publish_app(site, pg_id)
        return
    me = az("ad", "signed-in-user", "show")["id"]
    identities = [me] + ([args.guest_id] if args.guest_id else [])
    tenant = account["tenantId"]
    if args.auth_only:
        configure_auth(site, tenant, identities)
        return
    folder = Path.home() / ".local/state/tesina-iot-bus" / account["id"]
    existing = json.loads((folder / "accessi.json").read_text())
    path = folder / "dashboard.json"
    if not path.exists():
        with path.open("x") as handle:
            json.dump({"db": secrets.token_urlsafe(34)}, handle)
    state = json.loads(path.read_text())
    host = site["defaultHostName"]
    az("ad", "app", "update", "--id", APP_ID, "--web-redirect-uris",
       f"https://{host}/.auth/login/aad/callback", output="none")
    if "entra" not in state:
        result = az("ad", "app", "credential", "reset", "--id", APP_ID, "--append",
                    "--display-name", "App Service tesina", "--end-date", "2027-03-01T22:00:00Z")
        state["entra"] = result["password"]
        path.write_text(json.dumps(state))
    pg_host = PG + ".postgres.database.azure.com"
    settings = {"BUS_DB_HOST": pg_host, "BUS_DB_PASSWORD": state["db"], "BUS_ENTRA_SECRET": state["entra"],
                "SCM_DO_BUILD_DURING_DEPLOYMENT": "true", "ENABLE_ORYX_BUILD": "true"}
    payload_call(settings, lambda body: az("webapp", "config", "appsettings", "set", "-g", RG,
                                          "-n", WEB, "--settings", body, output="none"))
    configure_auth(site, tenant, identities)
    print("Login Microsoft richiesto per pagina e API.", flush=True)
    prepare_database(pg_host, existing, state["db"])
    publish_app(site, pg_id)


if __name__ == "__main__":
    main()
