"""Record a sample inventory read and an HTTP request to a local fixture."""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
from threading import Thread
from urllib.request import urlopen

from network_watch_adapter import AuditAdapter


INVENTORY = {"switches": ["demo-sw1", "demo-sw2"]}


class InventoryHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        payload = json.dumps(INVENTORY).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


def run(output, exercise):
    audit = AuditAdapter(output, "sample-inventory-app")
    audit.heartbeat()
    audit.tool_call("inventory.read", outcome="allowed")
    inventory = INVENTORY["switches"][:]
    with ThreadingHTTPServer(("127.0.0.1", 0), InventoryHandler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            url = f"http://127.0.0.1:{server.server_port}/inventory"
            audit.network_request(url, outcome="allowed")
            with urlopen(url, timeout=3) as response:
                if json.load(response)["switches"] != inventory:
                    raise RuntimeError("Local fixture returned unexpected inventory")
        finally:
            server.shutdown()
            thread.join()
    if exercise:
        audit.tool_call("inventory.write", outcome="blocked")
        audit.network_request("https://unapproved.example.test/inventory", outcome="blocked")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--events", type=Path, default=Path("sample-audit.jsonl"))
    parser.add_argument("--exercise", action="store_true", help="Also record two blocked decisions")
    args = parser.parse_args()
    run(args.events, args.exercise)
    print(f"Audit snapshot: {args.events}")


if __name__ == "__main__":
    main()
