"""Prepara il nuovo gruppo ACI con ingresso HTTPS per ThingsBoard."""
import argparse
import ipaddress
import json
import os
import re
import subprocess
import tempfile
import time
from urllib.request import urlopen

from deploy import RG, arm, az, state
from preflight import AZ, REGION, azj

NEW_GROUP = "aci-tesina-bus-https"
OLD_GROUP = "aci-tesina-bus"
DNS = os.getenv("BUS_THINGSBOARD_DNS_LABEL")


def status(name):
    return azj("container", "show", "-g", RG, "-n", name)


def log(name, container):
    process = subprocess.run([AZ, "container", "logs", "-g", RG, "-n", name, "--container-name", container,
                              "--only-show-errors"], capture_output=True, text=True, timeout=15)
    return process.stdout if not process.returncode else ""


def allow_egress(pg_id, group, rule):
    for _ in range(45):
        match = re.search(r"^Egress IPv4: ([0-9.]+)$", log(group, "collector"), re.M)
        if match:
            ip = ipaddress.IPv4Address(match[1])
            if not ip.is_global:
                raise RuntimeError("Indirizzo di uscita inatteso")
            with tempfile.NamedTemporaryFile(mode="w", suffix=".json") as body:
                json.dump({"properties": {"startIpAddress": str(ip), "endIpAddress": str(ip)}}, body)
                body.flush()
                az("rest", "--method", "put", "--url",
                   f"https://management.azure.com{pg_id}/firewallRules/{rule}?api-version=2024-08-01",
                   "--body", "@" + body.name)
            return
        time.sleep(6)
    raise RuntimeError("Indirizzo di uscita del nuovo gruppo non disponibile")


def stop(group):
    az("container", "stop", "-g", RG, "-n", group)
    for _ in range(30):
        if status(group)["instanceView"]["state"] in {"Stopped", "Terminated"}:
            return
        time.sleep(3)
    raise RuntimeError(f"Arresto di {group} non confermato")


def cutover(config, pg_id):
    stop(OLD_GROUP)
    print("Gruppo precedente arrestato. Avvio il sostituto.", flush=True)
    try:
        arm("containers", config, background=True, deployment_name="tesina-containers-https")
        for _ in range(30):
            resources = azj("container", "list", "-g", RG)
            if any(row["name"] == NEW_GROUP for row in resources):
                break
            deployment = azj("deployment", "group", "show", "-g", RG, "-n", "tesina-containers-https")
            if deployment["properties"]["provisioningState"] == "Failed":
                raise RuntimeError("Azure ha rifiutato il deployment del nuovo gruppo")
            time.sleep(3)
        else:
            raise RuntimeError("Nuovo gruppo non creato")
        allow_egress(pg_id, NEW_GROUP, "egress-tesina-https")
        print("Uscita del nuovo gruppo configurata. Verifico raccolta e HTTPS.", flush=True)
        for _ in range(65):
            running = re.search(r"Nuove posizioni confermate via MQTT: [1-9]", log(NEW_GROUP, "collector"))
            if running:
                app_url = f"https://{DNS}.{REGION}.azurecontainer.io"
                try:
                    with urlopen(app_url + "/api/noauth/userPasswordPolicy", timeout=8) as response:
                        if "minimumLength" in json.load(response):
                            print(f"Telemetria e HTTPS verificati su {app_url}", flush=True)
                            return
                except (OSError, ValueError):
                    pass
            time.sleep(5)
        raise RuntimeError("Non ho confermato sia HTTPS sia la ripresa della telemetria")
    except Exception:
        resources = azj("container", "list", "-g", RG)
        if any(row["name"] == NEW_GROUP for row in resources):
            stop(NEW_GROUP)
        az("container", "start", "-g", RG, "-n", OLD_GROUP)
        allow_egress(pg_id, OLD_GROUP, "egress-tesina")
        print("Ripristinato il gruppo di raccolta precedente.", flush=True)
        raise


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--migrate", action="store_true")
    args = parser.parse_args()
    if not DNS or not os.getenv("BUSONE_CONTACT"):
        parser.error("Impostare BUS_THINGSBOARD_DNS_LABEL e BUSONE_CONTACT")
    sub = azj("account", "show")
    if sub["name"] != "Azure for Students" or sub["state"] != "Enabled":
        raise RuntimeError("Usare la sottoscrizione studenti della tesina")
    existing = azj("postgres", "flexible-server", "list", "-g", RG)
    if len(existing) != 1 or existing[0]["state"] != "Ready":
        raise RuntimeError("Il database della tesina non è pronto")
    secrets = state(sub["id"])
    config = {
        "groupName": NEW_GROUP, "thingsBoardDnsLabel": DNS,
        "location": REGION, "pgHost": existing[0]["fullyQualifiedDomainName"],
        "pgPassword": secrets["pg_runtime"], "gatewayToken": secrets["gateway"],
        "busoneContact": os.environ["BUSONE_CONTACT"],
    }
    arm("containers", config, validation=True, deployment_name="tesina-containers-https")
    print("Configurazione HTTPS convalidata.", flush=True)
    if args.migrate:
        if status(OLD_GROUP)["instanceView"]["state"] != "Running":
            raise RuntimeError("Il gruppo da sostituire non è in esecuzione")
        if any(row["name"] == NEW_GROUP for row in azj("container", "list", "-g", RG)):
            raise RuntimeError("Verificare il gruppo HTTPS già presente prima di riprovare")
        cutover(config, existing[0]["id"])
