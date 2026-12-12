"""Lettura privata da ACI usando la sessione Azure CLI dell'operatore."""
import base64
import os
from pathlib import Path
import re
import subprocess
import tempfile

import pexpect

HERE = Path(__file__).resolve().parent


def read_azure():
    with tempfile.TemporaryDirectory() as directory:
        subprocess.run(["javac", "-source", "8", "-target", "8", "-d", directory,
                        str(HERE / "FleetRead.java")], check=True, capture_output=True, timeout=15)
        payload = base64.b64encode((Path(directory) / "FleetRead.class").read_bytes()).decode()
    child = pexpect.spawn(os.getenv("AZ_BIN", "az"), [
        "container", "exec", "-g", os.getenv("BUS_AZ_GROUP", "rg-tesina-bus-aci"),
        "-n", os.getenv("BUS_AZ_ACI", "aci-tesina-bus"),
        "--container-name", "thingsboard", "--exec-command", "/bin/sh",
    ], encoding="utf-8", timeout=15)
    try:
        # Keep individual terminal lines below the canonical TTY limit.
        child.expect(r"(?m)[#$] ?$")
        child.sendline("stty -echo; d=$(mktemp -d) && trap 'rm -rf -- \"$d\"' EXIT")
        for i in range(0, len(payload), 768):
            child.sendline(f"printf '%s' '{payload[i:i + 768]}' >> \"$d/class.b64\"")
        child.sendline('base64 -d "$d/class.b64" > "$d/FleetRead.class" && java -Xmx40m -cp "$d" FleetRead; exit')
        child.expect(r"FLEET_BEGIN\r?\n")
        child.expect(r"FLEET_END\r?\n")
        encoded = re.sub(r"\s+", "", child.before)
        return base64.b64decode(encoded, validate=True).decode()
    finally:
        child.close(force=True)


if __name__ == "__main__":
    print(read_azure(), end="")
