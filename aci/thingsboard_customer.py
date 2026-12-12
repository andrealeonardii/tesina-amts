"""Crea l'utente di consultazione ThingsBoard nel tenant della tesina."""
import argparse
import getpass
import json
from urllib.parse import urlencode

from gateway_setup import ADMIN, api, login

TITLE = "Demo AMTS"


def prepare(email, buses, tenant_email=ADMIN):
    password = getpass.getpass("Password tenant: ")
    print("TB_CUSTOMER_INPUT_OK", flush=True)
    token = login(tenant_email, password)
    print("TB_CUSTOMER_LOGIN_OK", flush=True)
    query = "/customers?" + urlencode({"pageSize": 20, "page": 0, "textSearch": TITLE})
    matches = api(query, token=token)["data"]
    customer = next((item for item in matches if item["title"] == TITLE), None)
    if customer is None:
        customer = api("/customer", {"title": TITLE}, token)
    print("TB_CUSTOMER_GROUP_OK", flush=True)
    customer_id = customer["id"]["id"]
    assigned = []
    for name in buses:
        dev = api("/tenant/devices?" + urlencode({"deviceName": name}), token=token)
        dev_id = dev["id"]["id"]
        owner = (dev.get("customerId") or {}).get("id")
        if owner == customer_id:
            assigned.append(name)
        elif owner is None or owner == "13814000-1dd2-11b2-8080-808080808080":
            api(f"/customer/{customer_id}/device/{dev_id}", {}, token)
            assigned.append(name)
    users = api(f"/customer/{customer_id}/users?pageSize=50&page=0", token=token)["data"]
    print("TB_CUSTOMER_DEVICES_OK", flush=True)
    user = next((item for item in users if item["email"].casefold() == email.casefold()), None)
    if user is None:
        user = api("/user?sendActivationMail=false", {
            "email": email, "authority": "CUSTOMER_USER", "customerId": customer["id"],
        }, token)
    uid = user["id"]["id"]
    activation = api(f"/user/{uid}/activationLink", token=token) if not (user.get("additionalInfo") or {}).get("userCredentialsEnabled") else None
    print("TB_CUSTOMER_RESULT " + json.dumps({"assigned": assigned, "role": user["authority"],
                                              "activation": activation}, ensure_ascii=True))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("email")
    parser.add_argument("buses", nargs="+")
    parser.add_argument("--tenant-email", default=ADMIN)
    args = parser.parse_args()
    try:
        prepare(args.email, args.buses, args.tenant_email)
    except Exception as error:
        print("TB_CUSTOMER_ERROR " + type(error).__name__ + " " + str(getattr(error, "code", "")), flush=True)
        raise
