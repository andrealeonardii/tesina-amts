"""Keep the AMTS /32 rule current and emit Azure Monitor events on transitions."""
import json
import os
import re
import time
from urllib.request import Request, urlopen

from production import az, firewall_rule, firewall_uri, global_ip

RULE = "egress-tesina-https"
STATES = ("busone-fermo", "raccolta-ferma", "verifica-fallita", "ripristino")
MAX_AGE = 600


def logs(container):
    group = os.environ["AZURE_RESOURCE_GROUP"]
    name = os.environ["CONTAINER_GROUP"]
    resource = os.environ["PG_RESOURCE_ID"].split("/providers/")[0]
    if resource.rsplit("/", 1)[-1].lower() != group.lower():
        raise ValueError("Gruppo Azure incoerente")
    url = (f"https://management.azure.com{resource}/providers/Microsoft.ContainerInstance/"
           f"containerGroups/{name}/containers/{container}/logs?api-version=2023-05-01&tail=1000")
    return az("rest", "--url", url)["content"]


def recent_sample(log, label, now):
    matches = re.findall(rf"^{label} (\d+) ([0-9.]+)\s*$", log, re.M)
    if matches:
        timestamp, value = matches[-1]
        if -30 <= now - int(timestamp) <= 480:
            return value
    return None


def reconcile(address):
    server = os.environ["PG_RESOURCE_ID"]
    ip = global_ip(address)
    uri = firewall_uri(server, RULE)
    current = az("rest", "--url", uri)["properties"]
    if current["startIpAddress"] != current["endIpAddress"]:
        raise RuntimeError("Regola diversa da un IP singolo")
    if current["startIpAddress"] == ip:
        return False
    firewall_rule(server, RULE, ip)
    for _ in range(12):
        saved = az("rest", "--url", uri)["properties"]
        if saved["startIpAddress"] == saved["endIpAddress"] == ip:
            return True
        time.sleep(5)
    raise RuntimeError("Aggiornamento firewall non confermato")


def source_status():
    req = Request("https://proxy.busone.app/amts/status.json", headers={
        "X-BusOne-Use": "nonprofit",
        "X-BusOne-Client": "Tesina IoT Catania https://github.com/andrealeonardii/tesina-amts",
        "User-Agent": "TesinaIoT-Catania/1.0",
    })
    with urlopen(req, timeout=12) as response:
        return json.load(response)


def classify(now, gps, source, mqtt_down):
    if mqtt_down or gps is None:
        return "raccolta-ferma"
    if -30 <= now - int(gps) <= MAX_AGE:
        return "ripristino"
    if source is None:
        return "verifica-fallita"
    health = source["health"]
    feed = source["feeds"]["vehicle_positions"]
    if feed["count"] > 0 and now - feed["timestamp"] <= MAX_AGE:
        return "raccolta-ferma"
    if health.get("expected_trips") == 0:
        return None
    if health.get("state") == "stalled" or health.get("expected_trips", 0) > 0:
        return "busone-fermo"
    return "verifica-fallita"


def check():
    group_state = az("container", "show", "-g", os.environ["AZURE_RESOURCE_GROUP"],
                     "-n", os.environ["CONTAINER_GROUP"], "--query", "provisioningState")
    if group_state == "Creating":
        print("Aggiornamento dei container in corso.")
        return None
    collector = logs("collector")
    ip = recent_sample(collector, "AMTS_EGRESS", time.time())
    if not ip:
        return "verifica-fallita"
    changed = reconcile(ip)
    print("Firewall aggiornato." if changed else "Firewall allineato.", flush=True)
    if changed:
        # Wait for the database connection and the next sample after a restart.
        time.sleep(150)
        collector = logs("collector")
    tb = logs("thingsboard")
    now = int(time.time())
    gps = recent_sample(tb, "AMTS_GPS", now)
    if gps:
        print("Età ultimo punto GPS in secondi:", now - int(gps))
    last_ok = max(collector.rfind("Gateway MQTT connesso"), collector.rfind("Nuove posizioni confermate"))
    mqtt_down = collector.rfind("MQTT non disponibile") > last_ok
    try:
        source = source_status()
    except (OSError, ValueError):
        source = None
    return classify(now, gps, source, mqtt_down)


def notify(state):
    if state is None:
        print("Stato precedente conservato.")
        return
    group = os.environ["AZURE_RESOURCE_GROUP"]
    history = az("deployment", "group", "list", "-g", group, "--query",
                 "[?properties.provisioningState=='Succeeded'].[properties.timestamp,name]")
    events = [(ts, name) for ts, name in history if name in {"amts-" + s for s in STATES}]
    previous = max(events)[1] if events else None
    print("Stato AMTS:", state)
    if previous == "amts-" + state or (not previous and state == "ripristino"):
        return
    # A named, incremental ARM deployment records the transition without changing resources.
    # Azure Monitor matches the deployment ID and sends the corresponding email.
    scope = os.environ["PG_RESOURCE_ID"].split("/providers/")[0]
    url = (f"https://management.azure.com{scope}/providers/Microsoft.Resources/"
           f"deployments/amts-{state}?api-version=2022-09-01")
    template = {"$schema": "https://schema.management.azure.com/schemas/2019-04-01/deploymentTemplate.json#",
                "contentVersion": "1.0.0.0", "resources": [],
                "outputs": {"run": {"type": "string", "value": os.environ["GITHUB_RUN_ID"]}}}
    body = {"properties": {"mode": "Incremental", "template": template}}
    az("rest", "--method", "put", "--url", url, "--body", json.dumps(body))
    for _ in range(12):
        if az("rest", "--url", url)["properties"]["provisioningState"] == "Succeeded":
            print("Transizione registrata in Azure Monitor.")
            return
        time.sleep(5)
    raise RuntimeError("Transizione non confermata")


if __name__ == "__main__":
    try:
        status = check()
    except Exception as error:
        print("Errore di verifica:", type(error).__name__)
        notify("verifica-fallita")
        raise SystemExit(1)
    notify(status)
