"""Replay a fictional inventory assistant into a real local collector."""
from argparse import ArgumentParser
from contextlib import contextmanager
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
from secrets import token_urlsafe
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.request import Request, urlopen

from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor, SpanExporter, SpanExportResult

from examples.check_staging_handoff import verify_handoff
from network_watch_adapter import HTTPAuditAdapter
from network_watch_dashboard import DashboardHandler
from network_watch_dashboard.collector import Collector

APP = "inventory-staging"
POLICY = {APP: {"tools": ["inventory.read"], "egress_hosts": [], "heartbeat_seconds": 120}}


class AuditSpanExporter(SpanExporter):
    """Forward only explicitly marked tool decisions and their trace IDs."""

    def __init__(self, adapter):
        self.adapter = adapter

    def export(self, spans):
        for span in spans:
            attributes = span.attributes or {}
            if attributes.get("gen_ai.operation.name") != "execute_tool":
                continue
            outcome = attributes.get("whyflagged.tool.outcome")
            if outcome not in ("allowed", "blocked"):
                continue
            self.adapter.tool_call(
                attributes["gen_ai.tool.name"], outcome=outcome,
                request_id=f"{span.context.trace_id:032x}",
            )
        return SpanExportResult.SUCCESS


def run_sample(adapter):
    with closing_tracer() as provider:
        provider.add_span_processor(SimpleSpanProcessor(AuditSpanExporter(adapter)))
        tracer = provider.get_tracer(APP)
        with tracer.start_as_current_span("inventory assistant"):
            for tool, outcome in (("inventory.read", "allowed"), ("inventory.export", "blocked")):
                with tracer.start_as_current_span("execute_tool", attributes={
                    "gen_ai.operation.name": "execute_tool",
                    "gen_ai.tool.name": tool,
                    "whyflagged.tool.outcome": outcome,
                    "gen_ai.tool.call.arguments": "fictional-private-value",
                }):
                    pass
    result = adapter.flush()
    if result.acknowledged != 2 or result.pending:
        raise RuntimeError(f"Expected delivery of both sample actions, got {result}")


@contextmanager
def closing_tracer():
    provider = TracerProvider()
    try:
        yield provider
    finally:
        provider.shutdown()


def get_json(url):
    with urlopen(url, timeout=5) as response:
        return json.load(response)


def verify_demo():
    token = token_urlsafe(32)
    with TemporaryDirectory() as directory, ThreadingHTTPServer(("127.0.0.1", 0), DashboardHandler) as server:
        path = Path(directory)
        server.collector = Collector(path / "audit.db", POLICY, {APP: token})
        worker = Thread(target=server.serve_forever)
        worker.start()
        try:
            url = f"http://127.0.0.1:{server.server_port}"
            run_sample(HTTPAuditAdapter(path / "queue.db", APP, token, collector_url=url))
            events = get_json(url + "/api/collector/timeline")["events"]
            (incident,) = [event for event in events if event["finding"]]
            report_url = url + f"/api/collector/incidents/{incident['id']}.json"
            report = get_json(report_url)
            first, second = report["timeline"]
            assert first["finding"] is None and first["target"] == "inventory.read"
            assert second["finding"] == "TOOL_OUTSIDE_POLICY" and second["target"] == "inventory.export"
            assert first["request_id"] == second["request_id"]
            assert report["reason"] and report["next_step"]
            assert b"fictional-private-value" not in (path / "audit.db").read_bytes()
            assert b"fictional-private-value" not in (path / "queue.db").read_bytes()
            replay = {key: incident[key] for key in (
                "app", "event_id", "request_id", "kind", "target", "outcome", "sent_at",
            )}
            request = Request(url + "/api/collector/events", json.dumps({"version": 1, **replay}).encode(),
                              {"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
            with urlopen(request, timeout=5) as response:
                assert response.status == 200 and json.load(response)["id"] == incident["id"]
            assert get_json(url + "/api/collector/timeline")["events"] == events
            handoff = verify_handoff(path / "handoff.db", report, report_url)
        finally:
            server.shutdown()
            worker.join()
    return {
        "app": APP,
        "handoff": handoff,
        "actions": [{key: row[key] for key in ("target", "outcome", "finding")} for row in report["timeline"]],
        "reason": report["reason"],
        "next_step": report["next_step"],
    }


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="Save the verified public replay fixture")
    args = parser.parse_args()
    payload = json.dumps(verify_demo(), indent=2) + "\n"
    if args.output:
        args.output.write_text(payload, encoding="utf-8")
    else:
        print(payload, end="")
