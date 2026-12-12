"""Avvio della dashboard nell'ambiente Compose, con sola identità simulata."""

from pathlib import Path
import sys

import psycopg
from flask import request

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "dashboard"))
import app as backend


def connect_demo():
    return psycopg.connect(
        host="db",
        dbname="amts_dev",
        user="bus_dashboard_reader",
        options="-c default_transaction_read_only=on -c statement_timeout=6000",
        connect_timeout=3,
    )


backend.connect_readonly = connect_demo


@backend.app.after_request
def mark_demo(response):
    if request.path == "/api/fleet" and response.status_code == 200 and response.is_json:
        data = response.get_json()
        data["synthetic"] = True
        response.set_data(backend.app.json.dumps(data))
    return response


def application(environ, start_response):
    environ["HTTP_X_MS_CLIENT_PRINCIPAL_ID"] = "local-development"
    return backend.app(environ, start_response)
