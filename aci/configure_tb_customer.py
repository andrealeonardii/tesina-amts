"""Esegue la configurazione Customer User nel gruppo ACI privato."""
import argparse
import base64
import json
import os
from pathlib import Path
import shlex

import pexpect

from deploy import ACI, RG, state
from preflight import AZ, azj

HERE = Path(__file__).resolve().parent


def create_customer(email, buses):
    sub = azj("account", "show")
    credentials = state(sub["id"])
    password = credentials["tenant"]
    payload = base64.b64encode((HERE / "thingsboard_customer.py").read_bytes()).decode()
    child = pexpect.spawn(AZ, ["container", "exec", "-g", RG, "-n", os.getenv("BUS_AZ_ACI", ACI), "--container-name",
                              "collector", "--exec-command", "/bin/sh"], encoding="utf-8", timeout=30)
    stage = "apertura shell"
    try:
        child.expect(r"(?m)[#$] ?$")
        child.sendline("stty -echo; f=$(mktemp) && trap 'rm -f -- \"$f\"' EXIT")
        for i in range(0, len(payload), 768):
            child.sendline(f"printf '%s' '{payload[i:i + 768]}' | base64 -d >> \"$f\"")
        cmd_args = [email, *buses]
        if credentials.get("tenant_username"):
            cmd_args.extend(["--tenant-email", credentials["tenant_username"]])
        command = shlex.join(cmd_args)
        stage = "avvio script"
        child.sendline(f'PYTHONPATH=/opt/tesina python -u "$f" {command}')
        child.expect_exact("Password tenant: ")
        child.sendline(password)
        stage = "lettura password"
        child.expect_exact("TB_CUSTOMER_INPUT_OK")
        stage = "login ThingsBoard"
        child.expect_exact("TB_CUSTOMER_LOGIN_OK")
        stage = "creazione cliente"
        child.expect_exact("TB_CUSTOMER_GROUP_OK")
        stage = "assegnazione dispositivi"
        child.expect_exact("TB_CUSTOMER_DEVICES_OK", timeout=90)
        stage = "creazione utente"
        child.expect_exact("TB_CUSTOMER_RESULT ")
        child.expect(r"\{[^\r\n]+\}")
        result = json.loads(child.match[0])
        child.sendline("exit")
        return result
    except pexpect.ExceptionPexpect as error:
        # Never include the raw terminal transcript, which can contain a private link.
        import re
        match = re.search(r"HTTP Error \d{3}|ModuleNotFoundError|SyntaxError|PermissionError|"
                          r"not found|JSONDecodeError|KeyError|IndexError|ValueError|TypeError|"
                          r"No such file or directory|invalid input", child.before or "")
        remote_error = re.search(r"TB_CUSTOMER_ERROR ([A-Za-z]+) (\d{0,3})", child.before or "")
        diagnostic = f" ({remote_error[1]} {remote_error[2]})" if remote_error else ""
        raise RuntimeError(f"Configurazione Customer User interrotta durante {stage}: {type(error).__name__}{diagnostic}"
                           + (f" ({match[0]})" if match else "")) from None
    finally:
        child.close(force=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("email")
    parser.add_argument("buses", nargs="+")
    args = parser.parse_args()
    os.umask(0o077)
    payload = create_customer(args.email, args.buses)
    path = Path.home() / ".local/state/tesina-iot-bus" / azj("account", "show")["id"] / "tb-customer.json"
    path.write_text(json.dumps(payload))
    print("Ruolo", payload["role"], "e autobus assegnati", len(payload["assigned"]))
