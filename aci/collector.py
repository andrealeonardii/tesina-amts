"""BusOne AMTS → ThingsBoard MQTT. La data di ricezione non sostituisce il fix GPS."""
from ipaddress import IPv4Address
import json
import logging
import math
import os
import time
from urllib.request import Request, urlopen

FEED = "https://proxy.busone.app/amts/gtfs-rt/vehicle-positions.json"
MAX_BYTES = 8_000_000
log = logging.getLogger("collector")


def fixes(feed, now):
    if not isinstance(feed, dict) or not isinstance(feed.get("entity"), list):
        raise ValueError("Formato GTFS-RT inatteso")
    for entity in feed["entity"]:
        if not isinstance(entity, dict):
            continue
        try:
            v = entity["vehicle"]
            bus = v["vehicle"]["id"]
            pos = v["position"]
            lat, lon = float(pos["latitude"]), float(pos["longitude"])
            ts = int(v["timestamp"])
            if not isinstance(bus, str) or not bus.strip() or len(bus) > 160:
                continue
            if (not -90 <= lat <= 90 or not -180 <= lon <= 180 or
                    not 0 <= now - ts <= 120):
                continue
            vals = {"latitude": lat, "longitude": lon}
            for k in ("trip_id", "route_id"):
                value = (v.get("trip") or {}).get(k)
                if value:
                    vals[k] = str(value)
            for k in ("current_status", "stop_id"):
                if v.get(k):
                    vals[k] = str(v[k])
            for k in ("speed", "bearing"):
                if isinstance(pos.get(k), (int, float)) and math.isfinite(pos[k]):
                    vals[k] = pos[k]
            yield "AMTS-" + bus, {"ts": ts * 1000, "values": vals}
        except (KeyError, ValueError, TypeError, AttributeError, OverflowError):
            continue


def collect(feed, now, latest, connected, publish):
    sent = 0
    for name, point in fixes(feed, now):
        if point["ts"] <= latest.get(name, 0):
            continue
        if name not in connected:
            publish("v1/gateway/connect", {"device": name})
            connected.add(name)
        publish("v1/gateway/telemetry", {name: [point]})
        latest[name] = point["ts"]  # Avanza solo dopo PUBACK QoS 1.
        sent += 1
    return sent


def read_feed(contact):
    req = Request(FEED, headers={"X-BusOne-Use": "nonprofit",
                  "X-BusOne-Client": "Tesina IoT flotta Catania; " + contact,
                  "User-Agent": "TesinaIoT-Catania/1.0", "Accept": "application/json"})
    with urlopen(req, timeout=10) as res:
        raw = res.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("Feed troppo grande")
    return json.loads(raw)


def report_egress():
    """Give the external watchdog a fresh IP even while MQTT is unreachable."""
    while True:
        try:
            addresses = set()
            for url in ("https://api.ipify.org", "https://checkip.amazonaws.com"):
                with urlopen(url, timeout=8) as response:
                    addresses.add(IPv4Address(response.read(64).decode().strip()))
            if len(addresses) == 1:
                address = addresses.pop()
                if address.is_global:
                    print("AMTS_EGRESS", int(time.time()), address, flush=True)
        except (OSError, ValueError):
            log.warning("Controllo IP in uscita non disponibile")
        time.sleep(120)


def run():
    from threading import Event, Thread
    import paho.mqtt.client as mqtt
    from urllib.error import HTTPError

    token = os.environ["TB_GATEWAY_TOKEN"]
    contact = os.environ["BUSONE_CONTACT"]
    if not token.strip() or not contact.strip() or any(ord(c) < 32 for c in contact):
        raise ValueError("Controllare le variabili del collector")
    period = max(5, int(os.getenv("POLL_SECONDS", "10")))
    host = os.getenv("MQTT_HOST", "127.0.0.1")
    Thread(target=report_egress, daemon=True).start()
    latest = {}
    while True:
        ready, lost = Event(), Event()
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="busone-amts")
        client.username_pw_set(token)
        def on_connect(c, u, f, reason, props):
            if not reason.is_failure:
                ready.set()
        client.on_connect = on_connect
        client.on_disconnect = lambda *a: lost.set()
        try:
            client.connect(host, 1883, 45)
            client.loop_start()
            if not ready.wait(10):
                raise ConnectionError("Connessione MQTT non accettata")
            connected = set()
            def publish(topic, data):
                info = client.publish(topic, json.dumps(data, allow_nan=False), qos=1)
                info.wait_for_publish(timeout=8)
                if not info.is_published():
                    raise ConnectionError("PUBACK mancante")
            log.info("Gateway MQTT connesso")
            while not lost.is_set():
                start = time.monotonic()
                delay = period
                try:
                    feed = read_feed(contact)
                except (OSError, ValueError) as err:
                    if isinstance(err, HTTPError) and err.code == 429:
                        retry = err.headers.get("Retry-After", "")
                        delay = max(period, int(retry) if retry.isdigit() else 60)
                    log.warning("Feed non disponibile (%s)", type(err).__name__)
                else:
                    n = collect(feed, time.time(), latest, connected, publish)
                    log.info("Nuove posizioni confermate via MQTT: %d", n)
                lost.wait(max(0, delay - (time.monotonic() - start)))
        except (OSError, ValueError, RuntimeError) as err:
            log.warning("MQTT non disponibile (%s)", type(err).__name__)
        finally:
            client.disconnect()
            client.loop_stop()
        time.sleep(5)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    run()
