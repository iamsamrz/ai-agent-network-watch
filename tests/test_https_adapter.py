from contextlib import closing, contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import shutil
import socket
import sqlite3
import ssl
import subprocess
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from unittest.mock import patch

from network_watch_adapter import DeliveryRejectedError, DeliveryResult, HTTPAuditAdapter
from network_watch_dashboard import IntakeHandler
from network_watch_dashboard.collector import Collector

APP, TOKEN = "inventory-staging", "s" * 32
POLICY = {APP: {"tools": ["inventory.read"], "egress_hosts": [], "heartbeat_seconds": 60}}


class KeepAliveProxy(BaseHTTPRequestHandler):
    """Acknowledge events over one reused connection, as a TLS proxy would."""

    protocol_version = "HTTP/1.1"

    def do_POST(self):
        self.server.clients.add(self.client_address)
        event = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        status, extra = self.server.answers.pop(0) if self.server.answers else (201, b"")
        body = json.dumps({"event_id": event["event_id"]}).encode() + extra
        self.send_response(status)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Location", "https://elsewhere.example/")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


@unittest.skipUnless(shutil.which("openssl"), "needs the openssl command to issue test certificates")
class HTTPSAdapterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        directory = TemporaryDirectory()
        cls.addClassCleanup(directory.cleanup)
        cls.certs = Path(directory.name)
        for authority in ("ca", "other-ca"):
            cls.openssl("req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2", "-subj", f"/CN={authority}",
                        "-addext", "keyUsage=critical,keyCertSign,cRLSign",
                        "-keyout", f"{authority}.key", "-out", f"{authority}.pem")
        cls.issue("server", "ca", "subjectAltName=DNS:localhost")
        cls.issue("wrong-name", "ca", "subjectAltName=DNS:collector.example")
        cls.issue("client", "ca", "extendedKeyUsage=clientAuth")
        cls.issue("untrusted-client", "other-ca", "extendedKeyUsage=clientAuth")
        cls.openssl("rsa", "-aes256", "-passout", "pass:secret", "-in", "client.key", "-out", "locked.key")

    @classmethod
    def openssl(cls, *arguments):
        subprocess.run(["openssl", *arguments], cwd=cls.certs, check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    @classmethod
    def issue(cls, name, authority, extension):
        # Python 3.13 and later also require the key identifiers.
        (cls.certs / f"{name}.ext").write_text(
            f"{extension}\nsubjectKeyIdentifier=hash\nauthorityKeyIdentifier=keyid\n")
        cls.openssl("req", "-newkey", "rsa:2048", "-nodes", "-subj", f"/CN={name}",
                    "-keyout", f"{name}.key", "-out", f"{name}.csr")
        cls.openssl("x509", "-req", "-days", "2", "-in", f"{name}.csr", "-CA", f"{authority}.pem",
                    "-CAkey", f"{authority}.key", "-CAcreateserial", "-extfile", f"{name}.ext", "-out", f"{name}.pem")

    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.collector = Collector(self.directory / "collector.db", POLICY, {APP: TOKEN})

    @contextmanager
    def serve(self, handler=IntakeHandler, *, port=0, name="server", maximum=None):
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(self.certs / f"{name}.pem", self.certs / f"{name}.key")
        context.load_verify_locations(self.certs / "ca.pem")
        context.verify_mode = ssl.CERT_REQUIRED
        if maximum:
            context.minimum_version, context.maximum_version = ssl.TLSVersion.MINIMUM_SUPPORTED, maximum
            context.set_ciphers("ALL:@SECLEVEL=0")

        class Server(ThreadingHTTPServer):
            def finish_request(self, request, client_address):
                with context.wrap_socket(request, server_side=True) as secure:
                    super().finish_request(secure, client_address)

            def handle_error(self, request, client_address):
                pass

        with Server(("127.0.0.1", port), handler) as server:
            server.collector, server.intake_host = self.collector, "localhost"
            server.clients, server.answers = set(), []
            worker = Thread(target=server.serve_forever)
            worker.start()
            try:
                yield server
            finally:
                server.shutdown()
                worker.join()

    def adapter(self, port, *, client="client", ca="ca", token=TOKEN, queue="queue.db", **options):
        if client:
            options.setdefault("client_cert", self.certs / f"{client}.pem")
            options.setdefault("client_key", self.certs / f"{client}.key")
        return HTTPAuditAdapter(self.directory / queue, APP, token, collector_url=f"https://localhost:{port}",
                                ca_file=self.certs / f"{ca}.pem", retry_delay=0, **options)

    def stored(self):
        return [event["event_id"] for event in reversed(self.collector.timeline())]

    def test_events_reach_the_intake_port_once_across_an_outage(self):
        with self.serve() as server:
            port = server.server_port
            adapter = self.adapter(port)
            sent = [adapter.tool_call("inventory.read", outcome="allowed")]
            result = adapter.flush()
            self.assertEqual((result, result.failure), (DeliveryResult(1, 0), None))
        sent += [adapter.tool_call("inventory.export", outcome="blocked") for _ in range(3)]
        result = adapter.flush()
        self.assertEqual((result, result.failure), (DeliveryResult(0, 3), "network"))
        with self.serve(port=port):
            self.assertEqual(self.adapter(port).flush(), DeliveryResult(3, 0))
        self.assertEqual(self.stored(), sent)

    def test_untrusted_collectors_never_receive_the_token(self):
        for name, ca in (("wrong-name", "ca"), ("server", "other-ca")):
            with self.subTest(certificate=name, trusted=ca), self.serve(KeepAliveProxy, name=name) as server:
                adapter = self.adapter(server.server_port, ca=ca, queue=f"{name}.db")
                adapter.guardrail("demo.guard", outcome="blocked")
                with patch("network_watch_adapter.sleep") as delay:
                    result = adapter.flush()
                self.assertEqual((result, result.failure), (DeliveryResult(0, 1), "tls"))
                delay.assert_not_called()
                self.assertEqual(server.clients, set())

    def test_collector_refuses_missing_or_untrusted_client_certificates(self):
        for client in (None, "untrusted-client"):
            with self.subTest(client=client), self.serve() as server:
                adapter = self.adapter(server.server_port, client=client, queue=f"{client}.db")
                adapter.guardrail("demo.guard", outcome="blocked")
                result = adapter.flush()
                self.assertEqual(result, DeliveryResult(0, 1))
                self.assertIn(result.failure, ("tls", "network"))
        self.assertEqual(self.stored(), [])

    def test_old_tls_versions_are_refused(self):
        with self.serve(maximum=ssl.TLSVersion.TLSv1_1) as server:
            adapter = self.adapter(server.server_port)
            adapter.guardrail("demo.guard", outcome="blocked")
            self.assertEqual(adapter.flush().failure, "tls")
        self.assertEqual(self.adapter(server.server_port)._tls_context().minimum_version, ssl.TLSVersion.TLSv1_2)

    def test_wrong_token_and_redirects_are_reported_not_followed(self):
        with self.serve() as server:
            adapter = self.adapter(server.server_port, token="x" * 32)
            adapter.guardrail("demo.guard", outcome="blocked")
            with self.assertRaises(DeliveryRejectedError) as rejected:
                adapter.flush()
            self.assertEqual(rejected.exception.status, 401)
        with self.serve(KeepAliveProxy) as server:
            adapter = self.adapter(server.server_port, queue="redirect.db")
            adapter.guardrail("demo.guard", outcome="blocked")
            server.answers = [(307, b"")]
            with self.assertRaises(DeliveryRejectedError) as rejected:
                adapter.flush()
            self.assertEqual((rejected.exception.status, adapter.pending_count()), (307, 1))

    def test_one_connection_carries_a_flush_and_recovers_from_errors(self):
        with self.serve(KeepAliveProxy) as server:
            adapter = self.adapter(server.server_port)
            for _ in range(20):
                adapter.guardrail("demo.guard", outcome="blocked")
            self.assertEqual(adapter.flush(), DeliveryResult(20, 0))
            self.assertEqual(len(server.clients), 1)

            for _ in range(3):
                adapter.guardrail("demo.guard", outcome="blocked")
            server.answers = [(503, b""), (201, b" " * 20_000 + b"x")]
            with patch("network_watch_adapter.sleep") as delay:
                self.assertEqual(adapter.flush(), DeliveryResult(3, 0))
            self.assertEqual(delay.call_count, 1)  # Only the 503 needs a retry.

            adapter.guardrail("demo.guard", outcome="blocked")
            server.answers = [(503, b"")] * 3
            result = adapter.flush()
            self.assertEqual((result, result.failure), (DeliveryResult(0, 1), "server"))

    def test_renewed_certificates_are_used_without_a_restart(self):
        certificate, key = self.directory / "client.pem", self.directory / "client.key"

        def install(name):
            shutil.copy(self.certs / f"{name}.pem", certificate)
            shutil.copy(self.certs / f"{name}.key", key)

        install("untrusted-client")
        with self.serve() as server:
            adapter = self.adapter(server.server_port, client_cert=certificate, client_key=key)
            adapter.guardrail("demo.guard", outcome="blocked")
            self.assertEqual(adapter.flush(), DeliveryResult(0, 1))
            certificate.unlink()
            result = adapter.flush()
            self.assertEqual((result, result.failure), (DeliveryResult(0, 1), "tls"))
            install("client")
            self.assertEqual(adapter.flush(), DeliveryResult(1, 0))

    def test_link_dropped_during_the_handshake_is_a_network_failure(self):
        with closing(socket.create_server(("127.0.0.1", 0))) as listener:
            def drop():
                for _ in range(3):
                    listener.accept()[0].close()

            worker = Thread(target=drop, daemon=True)
            worker.start()
            adapter = self.adapter(listener.getsockname()[1])
            adapter.guardrail("demo.guard", outcome="blocked")
            self.assertEqual(adapter.flush().failure, "network")
            worker.join(timeout=5)

    def test_addresses_certificates_and_queue_owner_are_validated(self):
        def build(url, queue="options.db", **options):
            return HTTPAuditAdapter(self.directory / queue, APP, TOKEN, collector_url=url, **options)

        for url in ("http://collector.example:8765", "http://localhost:8765", "https://", "https://user@localhost",
                    "https://localhost/path", "https://localhost?x=1", "https://localhost:0", "https://localhost:99999",
                    "https://bad_host", "https://[::1]:8443", "ftp://localhost", None):
            with self.subTest(url=url), self.assertRaises(ValueError):
                build(url)
        client = {"client_cert": self.certs / "client.pem", "client_key": self.certs / "client.key"}
        for options in ({"client_cert": client["client_cert"]}, {"client_key": client["client_key"]},
                        {"ca_file": self.certs / "missing.pem"},
                        {**client, "client_key": self.certs / "server.key"},
                        {**client, "client_key": self.certs / "locked.key"}):
            with self.subTest(options=options), self.assertRaises(ValueError):
                build("https://localhost", **options)
        with self.assertRaises(ValueError):
            build("http://127.0.0.1:8765", ca_file=self.certs / "ca.pem")
        self.assertFalse((self.directory / "options.db").exists())

        self.assertEqual((build("https://LOCALHOST").host, build("https://localhost:443/").port), ("localhost", 443))
        build("http://127.0.0.1:443", queue="local.db")
        for url, queue in (("https://collector.example", "options.db"), ("https://localhost:8443", "options.db"),
                           ("http://127.0.0.1:443", "options.db"), ("https://localhost", "local.db")):
            with self.subTest(url=url, queue=queue), self.assertRaises(ValueError):
                build(url, queue=queue)
        with closing(sqlite3.connect(self.directory / "local.db")) as db:
            self.assertEqual(db.execute("SELECT app, port FROM queue_owner").fetchone(), (APP, 443))
