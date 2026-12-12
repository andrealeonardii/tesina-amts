"""Verifica in sola lettura la sottoscrizione, i vincoli regionali e la quota disponibile."""
import json
import os
import subprocess
import sys

AZ = os.getenv("AZ_BIN", "az")
REGION = os.getenv("BUS_REGION", "spaincentral")


def azj(*args):
    out=subprocess.check_output([AZ,*args,"--only-show-errors","-o","json"],text=True)
    return json.loads(out)


def check():
    sub=azj("account","show")
    if sub["state"]!="Enabled" or sub["name"]!="Azure for Students":
        raise RuntimeError("La sottoscrizione corrente non corrisponde al piano studenti verificato")
    scope="/subscriptions/"+sub["id"]
    root="https://management.azure.com"+scope
    assignment=azj("rest","--url",root+"/providers/Microsoft.Authorization/policyAssignments/sys.regionrestriction?api-version=2023-04-01")
    allowed=assignment["properties"]["parameters"]["listOfAllowedLocations"]["value"]
    if REGION not in allowed: raise RuntimeError("Regione non autorizzata: "+REGION)
    for provider in ("Microsoft.ContainerInstance","Microsoft.DBforPostgreSQL"):
        state=azj("provider","show","--namespace",provider)["registrationState"]
        print(provider,state,flush=True)
    usage=azj("rest","--url",root+f"/providers/Microsoft.ContainerInstance/locations/{REGION}/usages?api-version=2023-05-01")["value"]
    matched=False
    for row in usage:
        name=row["name"]["value"]
        if name.lower().replace(" ","") in {"containergroups","cores","standardcores","standardcontainergroups"}:
            matched=True
            print(name,row["currentValue"],"/",row["limit"],flush=True)
            if row["currentValue"]>=row["limit"]: raise RuntimeError("Quota insufficiente: "+name)
    if not matched: raise RuntimeError("Nessuna quota ACI riconosciuta nella risposta: "+str([r["name"] for r in usage]))
    # La risposta è gerarchica. Confrontare con il nome esatto, esclusi SKU più grandi.
    cap=azj("postgres","flexible-server","list-skus","--location",REGION)
    if '"standard_b1ms"' not in json.dumps(cap).lower() and '"b1ms"' not in json.dumps(cap).lower():
        raise RuntimeError("SKU PostgreSQL B1ms non trovato nella regione")
    print("Preflight superato. Nessuna risorsa creata.",flush=True)
    return sub

if __name__=="__main__":
    try: check()
    except (subprocess.CalledProcessError, RuntimeError) as err:
        print("Verifica incompleta:",err,file=sys.stderr);sys.exit(1)
