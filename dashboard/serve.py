"""Anteprima locale della dashboard con collegamento privato alla flotta Azure."""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import threading
import time
from urllib.parse import urlsplit

from fleet import snapshot

WEB = Path(__file__).with_name("web")
ASSETS = {"/": ("index.html", "text/html"), "/style.css": ("style.css", "text/css"),
          "/app.js": ("app.js", "text/javascript"), "/sample.js": ("sample.js", "text/javascript")}

lock = threading.Lock()
cache = None
attempted = 0


class Dashboard(BaseHTTPRequestHandler):
    def send(self, code, content, mime):
        self.send_response(code)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")
        self.end_headers()
        self.wfile.write(content)

    def do_GET(self):
        path = urlsplit(self.path).path
        if path in ASSETS:
            name, mime = ASSETS[path]
            return self.send(200, (WEB / name).read_bytes(), mime)
        if path != "/api/fleet":
            return self.send_error(404)
        global cache, attempted
        with lock:
            if time.monotonic() - attempted >= 25 or not attempted:
                attempted = time.monotonic()
                try:
                    from azure_read import read_azure
                    cache = snapshot(read_azure())
                except Exception as error:
                    print("Lettura Azure non disponibile", type(error).__name__, flush=True)
                    cache = None
            payload = cache
        if payload is None:
            return self.send(503, b'{"error":"Lettura Azure non disponibile"}', "application/json")
        return self.send(200, json.dumps(payload, ensure_ascii=False).encode(), "application/json")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8766)
    args = parser.parse_args()
    with ThreadingHTTPServer(("127.0.0.1", args.port), Dashboard) as server:
        print(f"http://127.0.0.1:{args.port}", flush=True)
        server.serve_forever()
