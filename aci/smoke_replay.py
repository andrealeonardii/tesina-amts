"""Test isolato in loopback. Accetta un campione salvato. Nessun polling di BusOne."""
import json
import os
import sys
import time
from pathlib import Path
from threading import Event
from urllib.error import URLError
from urllib.parse import urlencode

import paho.mqtt.client as mqtt
from collector import collect
from gateway_setup import api, setup

for attempt in range(90):
    try:
        # Stato dell'applicazione e non solo della porta TCP.
        policy=api('/noauth/userPasswordPolicy')
        if isinstance(policy,dict) and 'minimumLength' in policy:
            break
        time.sleep(2)
    except (OSError,URLError):
        time.sleep(2)
else:
    raise SystemExit("ThingsBoard non ha completato l'avvio")
s=json.loads(Path(sys.argv[2]).read_text())
tenant=setup(s['system'],s['tenant'],s['gateway'])
c=mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,client_id='collaudo-tesina')
c.username_pw_set(s['gateway']); connected=Event()
def on_connect(client, userdata, flags, code, properties):
    if not code.is_failure: connected.set()
c.on_connect=on_connect
c.connect('127.0.0.1',1883);c.loop_start()
if not connected.wait(10): raise RuntimeError("Login MQTT rifiutato")
def publish(topic,data):
    msg=c.publish(topic,json.dumps(data),qos=1)
    msg.wait_for_publish(8)
    if not msg.is_published(): raise RuntimeError("Manca PUBACK")
try:
    feed=json.loads(Path(sys.argv[1]).read_text())
    fix_clock=int(feed['header']['timestamp'])
    marks={}; attached=set()
    n=collect(feed,fix_clock,marks,attached,publish)
    duplicates=collect(feed,fix_clock,marks,attached,publish)
    assert n>0 and duplicates==0
    sample=next(iter(marks))
    for _ in range(30):
        dev=api('/tenant/devices?'+urlencode({'deviceName':sample}),token=tenant)
        hist=api('/plugins/telemetry/DEVICE/'+dev['id']['id']+'/values/timeseries?keys=latitude,longitude',token=tenant)
        if all(hist.get(k) and hist[k][0]['ts']==marks[sample] for k in ('latitude','longitude')):
            print(f"{n} fix confermati via MQTT, {duplicates} ripubblicati; timestamp GPS di {sample} verificato via API ThingsBoard.")
            break
        time.sleep(1)
    else:
        raise RuntimeError("Coordinate non verificate dal database tramite ThingsBoard")
finally:
    c.disconnect();c.loop_stop()
