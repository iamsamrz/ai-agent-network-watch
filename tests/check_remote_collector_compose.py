"""Send events through the real TLS proxy and confirm what it refuses."""
from http.client import HTTPException, HTTPSConnection
import json
import os
from pathlib import Path
import secrets
import socket
import ssl
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from network_watch_adapter import DeliveryRejectedError, DeliveryResult, HTTPAuditAdapter

APP = "inventory-app"
HOST = "localhost"
EVENTS = "/api/collector/events"


def make_certs(folder, *names):
    subprocess.run(["sh", str(ROOT / "remote/make-certs.sh"), str(folder), HOST, *names], check=True)


def expired_certificate(folder, name):
    """Reissue an app certificate that is already past its end date."""
    authority, app = folder / "authority", folder / "apps" / name
    request = subprocess.run(["openssl", "req", "-new", "-key", str(app / "client.key"), "-subj", f"/CN={name}"],
                             check=True, stdout=subprocess.PIPE).stdout
    extensions = folder / "expired.ext"
    extensions.write_text("extendedKeyUsage=clientAuth\n")
    subprocess.run(["openssl", "x509", "-req", "-days", "0", "-CA", str(authority / "ca.pem"),
                    "-CAkey", str(authority / "ca.key"), "-set_serial", "7", "-extfile", str(extensions),
                    "-out", str(app / "client.pem")], input=request, check=True, stderr=subprocess.DEVNULL)
    time.sleep(2)


def verify(certs, other_certs, queues, token, port, stored, stop, start):
    """Run every check. stop and start take "proxy" or "watch"."""

    def adapter(queue, *, folder=certs, app="app-one", ca=certs, app_token=token, host=HOST, client=True):
        files = folder / "apps" / app
        return HTTPAuditAdapter(
            queues / f"{queue}.db", APP, app_token, collector_url=f"https://{host}:{port}", retry_delay=0,
            ca_file=ca / "authority/ca.pem", client_cert=files / "client.pem" if client else None,
            client_key=files / "client.key" if client else None)

    def request(method, path, body=None, **headers):
        context = ssl.create_default_context(cafile=str(certs / "authority/ca.pem"))
        context.load_cert_chain(certs / "apps/app-one/client.pem", certs / "apps/app-one/client.key")
        client = HTTPSConnection(HOST, port, timeout=10, context=context)
        try:
            client.request(method, path, body, headers)
            response = client.getresponse()
            return response.status, response.read()
        finally:
            client.close()

    main_queue = adapter("main")
    deadline = time.monotonic() + 45
    expected = [main_queue.tool_call("inventory.read", outcome="allowed")]
    while main_queue.flush().acknowledged != 1:
        assert time.monotonic() < deadline, "The proxy did not become ready"
        time.sleep(0.5)
    second = adapter("second", app="app-two")
    expected.append(second.tool_call("inventory.export", outcome="blocked"))
    assert second.flush() == DeliveryResult(1, 0)
    assert stored() == expected

    # Machines without a current, trusted certificate never reach the collector.
    expired_certificate(certs, "app-expired")
    for label, options in {
        "missing": {"client": False},
        "untrusted": {"folder": other_certs, "app": "app-other"},
        "expired": {"app": "app-expired"},
    }.items():
        refused = adapter(label, **options)
        refused.tool_call("inventory.export", outcome="blocked")
        result = refused.flush()
        assert result == DeliveryResult(0, 1) and result.failure in ("tls", "network"), (label, result)
        print(f"Refused a {label} client certificate, reported as {result.failure}")

    # Apps never send to a collector they cannot verify.
    for label, options in {"wrong-host": {"host": "127.0.0.1"}, "wrong-ca": {"ca": other_certs}}.items():
        wary = adapter(label, **options)
        wary.tool_call("inventory.export", outcome="blocked")
        result = wary.flush()
        assert result == DeliveryResult(0, 1) and result.failure == "tls", (label, result)

    stranger = adapter("wrong-token", app_token="x" * 32)
    stranger.tool_call("inventory.export", outcome="blocked")
    try:
        stranger.flush()
    except DeliveryRejectedError as error:
        assert error.status == 401
    else:
        raise AssertionError("A wrong app token was accepted")

    # A trusted certificate opens nothing but event intake.
    for path in ("/", "/dashboard.js", "/metrics", "/api/collector/timeline", "/api/collector/incidents/1.json",
                 EVENTS, "/api/../metrics", "//metrics"):
        assert request("GET", path)[0] == 404, path
    for path in ("/api/collector/incidents/1/acknowledge", "/api/collector/policy-lab", "/api/language/shell"):
        assert request("POST", path, "{}")[0] == 404, path
    status, body = request("POST", EVENTS, "x" * 5000, **{"Content-Type": "application/json"})
    assert status in (400, 413), status
    try:
        status, body = request("GET", "/api/collector/timeline", Host="127.0.0.1:8765")
    except HTTPException:
        pass
    else:
        assert status != 200 or not body, (status, body)
    assert stored() == expected

    # Each queued event arrives once after the proxy, then the collector, comes back.
    for service, failure in (("proxy", "network"), ("watch", "server")):
        stop(service)
        expected += [main_queue.tool_call("inventory.export", outcome="blocked") for _ in range(3)]
        result = main_queue.flush()
        assert result == DeliveryResult(0, 3) and result.failure == failure, (service, result)
        start(service)
        deadline = time.monotonic() + 45
        while main_queue.flush().pending:
            assert time.monotonic() < deadline, f"Delivery did not recover after {service} restarted"
            time.sleep(0.5)
        assert stored() == expected
    print("Remote events were encrypted, checked against certificates and tokens, and delivered once each.")


def main():
    token = secrets.token_urlsafe(32)
    project = "watch-remote-" + secrets.token_hex(4)
    with TemporaryDirectory() as directory:
        root = Path(directory)
        certs, other_certs = root / "certs", root / "other"
        make_certs(certs, "app-one", "app-two", "app-expired")
        make_certs(other_certs, "app-other")
        environment = dict(
            os.environ, WATCH_INTAKE_HOST=HOST, WATCH_REMOTE_LISTEN="127.0.0.1",
            WATCH_PROXY_CERTS=str(certs / "proxy"), WATCH_PROXY_USER=f"{os.getuid()}:{os.getgid()}",
            WATCH_POLICY=str(ROOT / "examples/collector-policy.json"),
            WATCH_COLLECTOR_TOKENS=json.dumps({APP: token, "change-review-app": secrets.token_urlsafe(32)}))

        def compose(*arguments):
            subprocess.run(["docker", "compose", "-p", project, "-f", "compose.yaml", "-f", "compose.remote.yaml",
                            *arguments], cwd=ROOT, env=environment, check=True)

        def stored():
            deadline = time.monotonic() + 30
            while True:
                try:
                    with urlopen("http://127.0.0.1:8765/api/collector/timeline", timeout=3) as response:
                        return [event["event_id"] for event in reversed(json.load(response)["events"])]
                except OSError:
                    if time.monotonic() > deadline:
                        raise
                    time.sleep(0.5)

        try:
            compose("up", "--build", "-d", "watch", "proxy")
            try:
                socket.create_connection(("127.0.0.1", 8768), timeout=2).close()
            except OSError:
                pass
            else:
                raise AssertionError("The plain HTTP intake port is published")
            verify(certs, other_certs, root, token, 8443, stored,
                   lambda service: compose("stop", service), lambda service: compose("start", service))

            # Follow the documented token replacement while the proxy keeps running.
            replacement = secrets.token_urlsafe(32)
            tokens = json.loads(environment["WATCH_COLLECTOR_TOKENS"])
            expected = stored()
            for accepted, app_token in (([replacement, token], token), ([replacement, token], replacement),
                                        (replacement, replacement)):
                environment["WATCH_COLLECTOR_TOKENS"] = json.dumps({**tokens, APP: accepted})
                compose("up", "-d", "watch")
                app = HTTPAuditAdapter(
                    root / "main.db", APP, app_token, collector_url=f"https://{HOST}:8443", retry_delay=0,
                    ca_file=certs / "authority/ca.pem", client_cert=certs / "apps/app-one/client.pem",
                    client_key=certs / "apps/app-one/client.key")
                expected.append(app.tool_call("inventory.read", outcome="allowed"))
                deadline = time.monotonic() + 45
                while app.flush().pending:
                    assert time.monotonic() < deadline, "Delivery did not recover after a token change"
                    time.sleep(0.5)
                assert stored() == expected
            stale = HTTPAuditAdapter(
                root / "stale.db", APP, token, collector_url=f"https://{HOST}:8443", retry_delay=0,
                ca_file=certs / "authority/ca.pem", client_cert=certs / "apps/app-one/client.pem",
                client_key=certs / "apps/app-one/client.key")
            stale.tool_call("inventory.read", outcome="allowed")
            try:
                stale.flush()
            except DeliveryRejectedError as error:
                assert error.status == 401
            else:
                raise AssertionError("The replaced token still works")
            print("Replaced an app token without losing events; the old token no longer works.")
        except BaseException:
            compose("logs", "--no-color", "--tail", "60")
            raise
        finally:
            compose("down", "--volumes")


if __name__ == "__main__":
    main()
