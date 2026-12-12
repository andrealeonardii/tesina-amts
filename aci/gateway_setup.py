"""Configurazione locale alla rete del gruppo. Nessuna credenziale scritta nei log."""
import getpass
import json
import os
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlencode, urlparse
from urllib.request import Request, urlopen

BASE = "http://127.0.0.1:8080/api"
SYS = "sysadmin@thingsboard.org"
TENANT = "Tesina autobus Catania"
ADMIN = "admin@tesina-bus.invalid"
GATEWAY = "BusOne-AMTS"


def api(path, body=None, token=None):
    heads = {"Content-Type": "application/json"}
    if token:
        heads["X-Authorization"] = "Bearer " + token
    req = Request(BASE + path, headers=heads, data=None if body is None else json.dumps(body).encode())
    with urlopen(req, timeout=15) as res:
        data = res.read().decode()
        if not data:
            return {}
        try:
            return json.loads(data)
        except ValueError:
            return data


def login(email, pw):
    return api("/auth/login", {"username": email, "password": pw})["token"]


def setup(admin_pw, tenant_pw, gateway_token):
    if min(map(len, (admin_pw, tenant_pw, gateway_token))) < 20:
        raise ValueError("Usare segreti distinti con almeno 20 caratteri")
    try:
        adm = login(SYS, admin_pw)
    except HTTPError as err:
        if err.code != 401: raise
        initial = os.environ.get("TB_INITIAL_SYSTEM_PASSWORD") or getpass.getpass("Password iniziale ThingsBoard: ")
        adm = login(SYS, initial)
        api("/auth/changePassword", {"currentPassword": initial, "newPassword": admin_pw}, adm)
        adm = login(SYS, admin_pw)
    tenants = api("/tenants?" + urlencode(dict(pageSize=20, page=0, textSearch=TENANT)),token=adm)["data"]
    tenant = next((t for t in tenants if t['title']==TENANT),None)
    if tenant is None:
        tenant = api("/tenant", {"title": TENANT}, adm)
    tid = tenant["id"]["id"]
    users = api(f"/tenant/{tid}/users?pageSize=50&page=0",token=adm)["data"]
    user = next((u for u in users if u['email']==ADMIN),None)
    if user is None:
        user = api("/user?sendActivationMail=false", {"email": ADMIN, "authority": "TENANT_ADMIN","tenantId":tenant["id"]}, adm)
    try:
        tok = login(ADMIN, tenant_pw)
    except HTTPError as err:
        if err.code not in (401,403): raise
        link = api("/user/"+user['id']['id']+"/activationLink", token=adm)
        activation = parse_qs(urlparse(link).query)["activateToken"][0]
        api("/noauth/activate", {"activateToken":activation, "password":tenant_pw})
        tok = login(ADMIN, tenant_pw)
    try:
        dev = api("/tenant/devices?" + urlencode({"deviceName":GATEWAY}),token=tok)
    except HTTPError as err:
        if err.code!=404: raise
        dev = api("/device?" + urlencode({"accessToken":gateway_token}), {"name":GATEWAY, "type":"default","additionalInfo":{"gateway":True}},tok)
    cred = api("/device/"+dev['id']['id']+"/credentials",token=tok)
    if not dev.get("additionalInfo",{}).get("gateway") or cred["credentialsId"]!=gateway_token:
        raise ValueError("Gateway esistente con configurazione diversa")
    return tok


if __name__=="__main__":
    setup(getpass.getpass("Password amministratore: "),getpass.getpass("Password tenant: "),os.environ["TB_GATEWAY_TOKEN"])
    print("Tenant e gateway verificati.")
