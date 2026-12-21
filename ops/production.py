"""Applica SQL della dashboard oppure pubblica il collector esistente in Azure."""

import argparse
from ipaddress import IPv4Address
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
from urllib.request import urlopen


ROOT = Path(__file__).resolve().parents[1]
SQL_FILES = ("dashboard_view.sql", "trip_history.sql", "performance_history.sql", "mobility.sql")
KEYS = (
    ("pgPassword", "collector-pg-runtime"),
    ("gatewayToken", "collector-gateway-token"),
    ("busoneContact", "collector-busone-contact"),
)


def az(*args):
    result = subprocess.run(
        ("az", *map(str, args), "--only-show-errors", "-o", "json"),
        capture_output=True, text=True, timeout=150,
    )
    if result.returncode:
        # Non includere parametri, log Azure o risposte che possono contenere segreti.
        code = re.search(r"\b(?:AuthorizationFailed|Forbidden|RoleAssignmentNotFound|ResourceNotFound|InvalidTemplateDeployment|DeploymentFailed|BadRequest)\b", result.stderr)
        operation = " ".join(args[:3])
        raise RuntimeError(f"Operazione Azure fallita ({operation}, {code[0] if code else result.returncode})")
    return json.loads(result.stdout) if result.stdout.strip() else None


def global_ip(value):
    address = IPv4Address(value)
    if not address.is_global:
        raise ValueError("È necessario un IPv4 pubblico")
    return str(address)


def firewall_uri(server, name):
    return f"https://management.azure.com{server}/firewallRules/{name}?api-version=2024-08-01"


def firewall_rule(server, name, address):
    body = json.dumps({"properties": {"startIpAddress": address, "endIpAddress": address}})
    return az("rest", "--method", "put", "--url", firewall_uri(server, name), "--body", body)


def apply_database(mode):
    import psycopg
    server = os.environ["PG_RESOURCE_ID"]
    name = "github-amts-" + os.environ["GITHUB_RUN_ID"] + "-" + os.environ["GITHUB_RUN_ATTEMPT"]
    with urlopen("https://api.ipify.org", timeout=10) as response:
        address = global_ip(response.read(64).decode().strip())
    password = az(
        "keyvault", "secret", "show", "--vault-name", os.environ["VAULT_NAME"],
        "--name", "dashboard-migrator", "--query", "value",
    )
    if not password:
        raise RuntimeError("Credenziale di migrazione non disponibile")
    firewall_rule(server, name, address)
    try:
        for attempt in range(12):
            try:
                connection = psycopg.connect(
                    host=server.rsplit("/", 1)[-1] + ".postgres.database.azure.com",
                    dbname="thingsboard", user="bus_dashboard_migrator", password=password,
                    sslmode="verify-full", sslrootcert="/etc/ssl/certs/ca-certificates.crt",
                    connect_timeout=6,
                )
                break
            except psycopg.OperationalError as error:
                if attempt == 11:
                    raise RuntimeError("Connessione del migratore PostgreSQL non disponibile") from error
                time.sleep(5)
        with connection:
            if mode == "reports":
                sys.path.insert(0, str(ROOT / "dashboard"))
                from daily_reports import prepare_reports
                from mobility import prepare_mobility
                prepare_reports(connection)
                prepare_mobility(connection)
                return
            connection.execute("SET LOCAL lock_timeout = '4s'")
            connection.execute("SET LOCAL statement_timeout = '30s'")
            if not connection.execute("SELECT pg_try_advisory_xact_lock(20895479)").fetchone()[0]:
                raise RuntimeError("Un'altra migrazione della dashboard è in corso")
            for name_sql in SQL_FILES:
                connection.execute((ROOT / "dashboard" / name_sql).read_text())
                print("SQL verificato:", name_sql, flush=True)
            if mode == "validate":
                connection.rollback()
                print("Validazione completata con rollback.", flush=True)
            else:
                print("Transazione SQL pronta per il commit.", flush=True)
    finally:
        az("rest", "--method", "delete", "--url", firewall_uri(server, name))
    if mode == "apply":
        print("Modifiche della dashboard applicate.", flush=True)


def apply_collector(mode):
    group = os.environ["AZURE_RESOURCE_GROUP"]
    name = os.environ["CONTAINER_GROUP"]
    server = os.environ["PG_RESOURCE_ID"]
    revision = os.environ["GITHUB_SHA"]
    deployment = "tesina-collector-" + os.environ["GITHUB_RUN_ID"] + "-" + os.environ["GITHUB_RUN_ATTEMPT"]
    current = az("container", "show", "-g", group, "-n", name,
                 "--query", "{state:instanceView.state,dns:ipAddress.dnsNameLabel,region:location,names:containers[].name}")
    if current["state"] != "Running" or set(current["names"]) != {"collector", "thingsboard", "https"} or not current["dns"]:
        raise RuntimeError("Il gruppo HTTPS attivo della tesina non corrisponde alla configurazione prevista")
    values = {
        "groupName": name, "location": current["region"], "thingsBoardDnsLabel": current["dns"],
        "pgHost": server.rsplit("/", 1)[-1] + ".postgres.database.azure.com",
        "collectorRevision": revision,
    }
    parameters = {key: {"value": value} for key, value in values.items()}
    for key, secret in KEYS:
        parameters[key] = {"reference": {"keyVault": {"id": os.environ["VAULT_RESOURCE_ID"]},
                                          "secretName": secret}}
    with tempfile.TemporaryDirectory() as work:
        payload = Path(work) / "parameters.json"
        payload.write_text(json.dumps({
            "$schema": "https://schema.management.azure.com/schemas/2019-04-01/deploymentParameters.json#",
            "contentVersion": "1.0.0.0",
            "parameters": parameters,
        }))
        args = ("-g", group, "-n", deployment,
                "--template-file", ROOT / "aci/containers.bicep", "--parameters", "@" + str(payload))
        az("deployment", "group", "validate", *args, "--query", "properties.provisioningState")
        if mode == "validate":
            print("Configurazione del collector validata su Azure.", flush=True)
            return
        az("deployment", "group", "create", *args, "--no-wait")
    for _ in range(38):
        logs = subprocess.run(
            ("az", "container", "logs", "-g", group, "-n", name, "--container-name", "collector", "--only-show-errors"),
            capture_output=True, text=True, timeout=25,
        ).stdout
        if f"Collector revision: {revision}" in logs:
            match = re.search(r"^Egress IPv4: ([0-9.]+)$", logs, re.M)
            if match:
                address = global_ip(match[1])
                rule = "egress-tesina-https"
                saved = az("rest", "--url", firewall_uri(server, rule))["properties"]
                if saved["startIpAddress"] != address or saved["endIpAddress"] != address:
                    firewall_rule(server, rule, address)
                if "Gateway MQTT connesso" in logs:
                    state = az("deployment", "group", "show", "-g", group, "-n", deployment,
                               "--query", "properties.provisioningState")
                    if state == "Succeeded":
                        print("Collector aggiornato e collegato a ThingsBoard. Revisione:", revision[:12], flush=True)
                        return
                    if state in {"Failed", "Canceled"}:
                        raise RuntimeError("La distribuzione Azure del collector non è riuscita")
        time.sleep(10)
    raise RuntimeError("Avvio della revisione e connessione MQTT non confermati nei log Azure")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("component", choices=("database", "collector"))
    parser.add_argument("mode", choices=("validate", "apply", "reports"))
    args = parser.parse_args()
    if args.mode == "reports" and args.component != "database":
        parser.error("I riepiloghi richiedono il database")
    action = apply_database if args.component == "database" else apply_collector
    action(args.mode)


if __name__ == "__main__":
    main()
