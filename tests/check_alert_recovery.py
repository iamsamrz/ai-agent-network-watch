"""Verify Alertmanager webhooks for a real pause and recovery in Compose."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Event, Thread
import time
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from examples.collector_demo import emit_healthy


def read(url):
    with urlopen(url, timeout=3) as response:
        return json.load(response)


def await_value(check, description, seconds=90):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            if check():
                return
        except OSError:
            pass
        time.sleep(0.5)
    raise AssertionError(f"Timed out waiting for {description}")


@contextmanager
def producer(app, token):
    stop = Event()
    errors = []

    def loop():
        while not stop.is_set():
            try:
                result = emit_healthy(app, token)
                assert result["finding"] is None
            except Exception as error:
                errors.append(error)
                return
            stop.wait(2)

    thread = Thread(target=loop)
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join()
    if errors:
        raise errors[0]


def main():
    inventory = "inventory-app"
    review = "change-review-app"
    tokens = {app: secrets.token_urlsafe(32) for app in (inventory, review)}
    env = dict(os.environ, WATCH_COLLECTOR_TOKENS=json.dumps(tokens))
    project = "watch-alerts-" + secrets.token_hex(4)

    def compose(*args):
        subprocess.run(["docker", "compose", "-p", project, "--profile", "observability", *args],
                       cwd=ROOT, env=env, check=True)

    def notifications():
        return read("http://127.0.0.1:8766/notifications")

    with TemporaryDirectory() as directory:
        policy = json.loads((ROOT / "examples/collector-policy.json").read_text())
        policy[inventory]["heartbeat_seconds"] = 12
        policy[review]["heartbeat_seconds"] = 12
        path = Path(directory) / "policy.json"
        path.write_text(json.dumps(policy))
        env["WATCH_POLICY"] = str(path)
        try:
            image_mode = "--no-build" if env.get("WATCH_VERIFY_PUBLISHED_IMAGE") == "1" else "--build"
            compose("up", "-d", image_mode, "watch")
            await_value(lambda: read("http://127.0.0.1:8765/api/collector/timeline")["enabled"], "collector")
            with producer(review, tokens[review]):
                with producer(inventory, tokens[inventory]):
                    compose("up", "-d", "--no-build", "--no-deps", "prometheus", "alertmanager", "alert-receiver")
                    compose("exec", "-T", "prometheus", "promtool", "check", "rules", "/etc/prometheus/alerts.yml")
                    compose("exec", "-T", "alertmanager", "amtool", "check-config", "/etc/alertmanager/alertmanager.yml")
                    await_value(lambda: notifications() == [], "empty receiver")
                    # Keep both apps active through multiple evaluations before pausing inventory.
                    time.sleep(15)
                    assert notifications() == []
                await_value(lambda: len(notifications()) >= 1, "inventory stale notification")
                firing, = notifications()
                assert (firing["alert"], firing["app"], firing["status"]) == (
                    "CollectorAppStale", inventory, "firing",
                )
                assert firing["dashboard"].endswith("?viewPanel=3")
                time.sleep(10)
                assert notifications() == [firing]
                with producer(inventory, tokens[inventory]):
                    await_value(lambda: len(notifications()) >= 2, "inventory recovery notification")
                    still_firing, recovered = notifications()
                    assert still_firing == firing
                    assert recovered == dict(firing, status="resolved")
                    time.sleep(10)
                    observed = notifications()
                    assert observed == [firing, recovered]
                    report_directory = env.get("WATCH_ALERT_REPORT_DIRECTORY")
                    if report_directory:
                        destination = Path(report_directory)
                        destination.mkdir(parents=True, exist_ok=True)
                        (destination / "alert-recovery.json").write_text(
                            json.dumps(observed, indent=2) + "\n", encoding="utf-8"
                        )
            print("Verified one inventory stale alert, one recovery for the same episode, "
                  "and zero change-review alerts.")
        except Exception:
            compose("logs", "--tail", "35")
            raise
        finally:
            compose("down", "--volumes")


if __name__ == "__main__":
    main()
