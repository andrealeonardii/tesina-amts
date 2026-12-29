"""Crea e pubblica il pacchetto della dashboard senza credenziali persistenti."""

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import quote
from urllib.request import Request, urlopen
from zipfile import ZIP_DEFLATED, ZipFile

HERE = Path(__file__).resolve().parent
APP_FILES = (
    "app.py", "service_metrics.py", "optimization.py", "fleet.py", "history.py", "gtfs_report.py", "performance.py",
    "gtfs.json", "shapes.json", "schedule.json.gz", "vehicle_catalog.json", "requirements.txt",
)
WEB_FILES = (
    "app.js", "collaudo.html", "collaudo.js", "index.html",
    "mobilita.html", "mobilita.js", "optimization.js", "mobilita.css", "prestazioni.html", "prestazioni.js", "sample.js", "style.css",
)


def build_package(output, vendor=None, revision=None):
    if vendor is not None and not (vendor / "flask" / "__init__.py").is_file():
        raise ValueError("Dipendenze precompilate assenti dalla cartella vendor")
    if revision and not re.fullmatch(r"[a-f0-9]{40}", revision):
        raise ValueError("Commit Git non valido")
    with ZipFile(output, "w", compression=ZIP_DEFLATED) as package:
        for name in (*APP_FILES, *(f"web/{name}" for name in WEB_FILES)):
            package.write(HERE / name, name)
        # Precalcolo per giorno di servizio con la versione GTFS del pacchetto.
        from service_metrics import calendar, coverage
        for day in calendar():
            scheduled = coverage(day)
            compact = {key:value for key,value in scheduled.items() if key not in ("stops","shapes")}
            package.writestr(f"service-days/{day}.json",json.dumps(compact,separators=(",",":")))
        if vendor is not None:
            for file in sorted(vendor.rglob("*")):
                relative = file.relative_to(vendor)
                if (file.is_file() and not file.is_symlink() and "__pycache__" not in relative.parts
                        and relative.parts[0] != "bin"):
                    package.write(file, Path("vendor") / relative)
        if revision:
            package.writestr("deployment-revision.txt", revision + "\n")


def publish_prebuilt(package, app, group, az_bin="az"):
    if not app or not re.fullmatch(r"[a-z0-9-]+", app) or not group:
        raise ValueError("Indicare nome App Service e resource group")
    token = subprocess.run(
        [az_bin, "account", "get-access-token", "--query", "accessToken", "-o", "tsv", "--only-show-errors"],
        check=True, capture_output=True, text=True, timeout=30,
    ).stdout.strip()
    if not token:
        raise RuntimeError("Azure non ha restituito un token di deploy")
    base = f"https://{app}.scm.azurewebsites.net/api"
    headers = {"Authorization": "Bearer " + token}
    upload = Request(
        base + "/zip/site/wwwroot/",
        data=package.read_bytes(),
        method="PUT",
        headers={**headers, "Content-Type": "application/zip"},
    )
    with urlopen(upload, timeout=120) as response:
        print(f"Pacchetto dashboard caricato (HTTP {response.status}).", flush=True)
    subprocess.run(
        [az_bin, "webapp", "restart", "-g", group, "-n", app, "-o", "none", "--only-show-errors"],
        check=True, timeout=90,
    )
    with ZipFile(package) as bundle:
        name = "deployment-revision.txt"
        if name in bundle.namelist():
            check = Request(base + "/vfs/site/wwwroot/" + quote(name), headers=headers)
            with urlopen(check, timeout=30) as response:
                if response.read(64) != bundle.read(name):
                    raise RuntimeError("Il commit pubblicato su App Service non coincide con il pacchetto")
            print("Revisione verificata su App Service.", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    build = commands.add_parser("build")
    build.add_argument("package", type=Path)
    build.add_argument("--vendor", type=Path, required=True)
    build.add_argument("--revision", required=True)
    publish = commands.add_parser("publish")
    publish.add_argument("package", type=Path)
    publish.add_argument("--app", required=True)
    publish.add_argument("--group", required=True)
    args = parser.parse_args()
    if args.command == "build":
        build_package(args.package, args.vendor, args.revision)
    else:
        publish_prebuilt(args.package, args.app, args.group, os.getenv("AZ_BIN", "az"))


if __name__ == "__main__":
    main()
