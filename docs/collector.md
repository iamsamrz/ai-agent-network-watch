# Collector

Run the collector, connect an app and control what it stores. Run commands from the repository root.

## Live collector with Docker Compose

From a source checkout with Docker Compose and Python 3, generate distinct
local credentials for the two fictional apps and start the dashboard:

```sh
export WATCH_COLLECTOR_TOKENS="$(python3 -c 'import json, secrets; print(json.dumps({app: secrets.token_urlsafe(32) for app in ("inventory-app", "change-review-app")}))')"
docker compose up --build -d
python3 examples/collector_demo.py
```

To run the published v1.10.0 image from a checkout of the matching release
tag, use the same credentials and run the following commands in that checkout:

```sh
export WATCH_IMAGE=ghcr.io/iamsamrz/ai-agent-network-watch:v1.10.0
docker compose --profile observability up --no-build -d
python3 examples/collector_demo.py
```

Open http://127.0.0.1:8765 and select **Collector timeline**. The demo records
two within-policy events and two blocked out-of-policy events. Each alert has
Markdown and JSON downloads that include the related events for its app and
request ID. The sample apps send audit metadata to localhost. They do not
invoke the named tools or contact the logged destinations.

The named `watch-data` volume holds the SQLite database. Run
`docker compose restart watch` and reload the dashboard to see the same
events and exports. Keep the volume when removing or replacing the
container. `docker compose down --volumes` deletes the saved data.

## Try Policy Lab

After running the two sample apps, open **Policy Lab**, select **Load sample
proposal**, then **Compare policies**. Choose an app and a UTC receipt-time
range to review older retained events. **From** includes its boundary and
**To** excludes it. Leave the time fields blank to use the full retention window.
If more than 10,000 events match, narrow the app or time range.
The fictional proposal shows one new, one cleared, and one unchanged alert:

- **New:** `inventory.read` would be outside the proposed tool policy.
- **Cleared:** The previously flagged inventory destination is allowed by the proposal.
- **Unchanged:** `change.apply` is outside both policies.

The app's original recorded outcome stays separate from the replay result.
To try your own proposal, copy the active policy into the editor and change
its rules. Use the same app names. **Download review JSON** saves the
selected filters, both policies, and all new, cleared, and unchanged findings
from that comparison. The dashboard previews up to 100 findings per category.
Comparing policies does not apply the proposal or rewrite saved events and
incidents.

## Connect an app

Set `WATCH_POLICY` to your policy file before starting Compose. Set
`WATCH_COLLECTOR_TOKENS` to a JSON object mapping every policy app to its
own bearer token. Give each producer only its own token. POST a single
`application/json` event to `http://127.0.0.1:8765/api/collector/events`
with the header `Authorization: Bearer <app-token>`.

```json
{
  "version": 1,
  "app": "inventory-app",
  "event_id": "event-001",
  "request_id": "request-001",
  "kind": "tool_call",
  "target": "inventory.read",
  "outcome": "allowed"
}
```

Supported event kinds are `tool_call`, `egress`, and `guardrail`. Send a
tool name or hostname as the target. Send non-sensitive metadata in the required fields. See [Sensitive fields and retention](#sensitive-fields-and-retention). The collector records server receipt time.
Reuse an event ID for retries of the same event and a request ID to group
related events. New events return HTTP 201 and exact retries return HTTP
200 without duplicating the timeline. A conflicting reuse returns HTTP 422.

The collector records policy findings separately from the application's
reported outcome. Its findings are historical records, so an allowed
event does not erase an earlier alert. The legacy snapshot monitor still
tracks alert opens and clears. The collector view shows the latest 100
events and the local database retains earlier events until they expire. Dashboard and report
reads are local, and the Compose port is published on loopback.

## Queue audit events from Python

`HTTPAuditAdapter` records audit metadata to a local SQLite queue before
attempting delivery over HTTP. Use a private queue file per app and collector.
Keep the parent directory available and call `flush()` periodically from a
worker so the application can keep recording while the collector is down.

```python
import os
from network_watch_adapter import HTTPAuditAdapter

audit = HTTPAuditAdapter("inventory-queue.sqlite3", "inventory-app", os.environ["INVENTORY_TOKEN"])
event_id = audit.tool_call("inventory.read", outcome="allowed", request_id="handover-42")
audit.network_request("https://inventory.example.invalid/path", outcome="allowed",
                      request_id="handover-42")
result = audit.flush()
print(result.acknowledged, result.pending)
```

Each event ID and its payload are saved once and reused after failures and
process restarts. The collector's acknowledgment removes the event from the
queue. If a response is lost after the collector commits, a retry uses the
same ID and the collector returns the existing record while it is retained.
Network errors, HTTP 408, 429, and server errors get up to three attempts per
event per flush by default. An exhausted retry leaves the oldest event
queued for the next flush. Other HTTP rejections raise
`DeliveryRejectedError` and keep the rejected event and later events queued.
When the queue reaches its configured limit, new writes raise
`QueueFullError` and preserve queued events. Bearer tokens and full network
URLs are excluded from the queue.

### Send events to another machine

Plain HTTP works only with a collector on `127.0.0.1`. To reach a collector on
another machine, use an `https://` URL. This needs a TLS proxy in front of the
collector's [event-only intake port](#event-only-intake-port). The
[remote collector guide](remote-collector.md) sets one up with Docker
Compose and creates the certificates.

```python
audit = HTTPAuditAdapter(
    "inventory-remote.sqlite3", "inventory-app", os.environ["INVENTORY_TOKEN"],
    collector_url="https://collector.example.internal:8443",
    ca_file="collector-ca.pem", client_cert="inventory.pem", client_key="inventory.key",
)
```

The adapter requires TLS 1.2 or later and always checks the collector's
certificate and hostname. There is no option to turn this off. `ca_file`
replaces the system's trusted authorities; leave it out to use them.
`client_cert` and `client_key` prove which machine is sending, and the key must
not need a passphrase, so restrict who can read it. The files are read on every
flush, so renewed certificates need no restart. Python 3.13 and later check
certificates more strictly and also require key identifier extensions.

`result.failure` says why a flush stopped early. The events stay queued:

| Value | Meaning |
| --- | --- |
| `"network"` | The collector could not be reached, or the link dropped |
| `"tls"` | A certificate or other TLS problem, on either side |
| `"server"` | The collector or proxy answered with an error or an unexpected reply |

A proxy that refuses the app's certificate can show as `"tls"` or `"network"`.
A wrong app token raises `DeliveryRejectedError` with status 401. A queue file
belongs to one collector address, so start a new file when moving an app to
another collector, after flushing the old one.

To try the two fictional apps, install the package from this checkout in an
active virtual environment and use the same credentials as the Compose
quickstart. Stop the collector, then enqueue events from both apps:

```sh
python -m pip install .
docker compose stop watch
python examples/queued_collector_demo.py --app inventory-app --queue inventory-queue.sqlite3
python examples/queued_collector_demo.py --app change-review-app --queue change-review-queue.sqlite3
```

Each app reports two pending events. Start the collector and wait for the
dashboard to respond, then drain the same queue files:

```sh
docker compose start watch
python examples/queued_collector_demo.py --app inventory-app --queue inventory-queue.sqlite3 --flush-only
python examples/queued_collector_demo.py --app change-review-app --queue change-review-queue.sqlite3 --flush-only
```

The collector timeline shows the four saved decisions. Running the two
flush-only commands again leaves the same events in the timeline.

## Replace an app token

An app can have two active tokens while you replace one, so it never has to stop
sending. List the new and old tokens for that app:

```json
{"inventory-app": ["<new token>", "<old token>"], "change-review-app": "<token>"}
```

1. Add the new token next to the old one in `WATCH_COLLECTOR_TOKENS`, or in the
   file named by `WATCH_COLLECTOR_TOKENS_FILE`, and restart the collector. With
   Compose, `docker compose up -d watch` recreates it with the new value.
2. Restart the app with the new token. Queue files do not contain tokens, so
   queued events are sent with the new one.
3. Remove the old token and restart the collector again.

Events queue in the Python HTTP adapter while the collector restarts. An app that
still uses the old token after step 3 gets HTTP 401 and keeps its events queued
until it has the new one. **If a token was exposed, skip the overlap:** replace it
outright, because the old token works for as long as it is listed.

## Event-only intake port

`--intake-port` opens a second port that accepts `POST /api/collector/events`
and returns 404 for everything else, including the dashboard. It is off by
default and prepares the collector to receive events from other machines:

```sh
ai-agent-network-watch dashboard --collector-policy examples/collector-policy.json \
  --intake-port 8768 --intake-host collector.example.internal
```

Apps must address the collector by the `--intake-host` name and still need
their own token. **The port uses plain HTTP, so never expose it directly to a
network.** It listens on `127.0.0.1` and needs a TLS proxy in front of it. With
`--container-network` it listens on the container network, so do not publish it.
The [remote collector guide](remote-collector.md) covers the full setup.

Events can carry a `sent_at` time up to five minutes ahead of the collector's
clock, so a small clock difference does not hold up an app's queue. Later times
are rejected with HTTP 422.

## Sensitive fields and retention

Collector events can include an optional `context` object. The collector
discards the entire object before writing to SQLite or returning a response.
Use it for optional structured fields such as headers, tokens, arguments,
cookies, or payloads. For HTTP(S) egress targets, the collector extracts and
stores only the hostname. The username, password, port, path, query, and
fragment are discarded. The stored metadata, including app name, event
and request IDs, and tool name, must use non-sensitive identifiers. Use
synthetic secrets when testing the app.

The collector retains event rows and incident exports for **30 days** by
default, measured from server receipt. Set
`WATCH_COLLECTOR_RETENTION_SECONDS` before starting or recreating Compose,
or pass `--collector-retention-seconds` to the dashboard CLI. The accepted
range is one second through 365 days. The collector prunes expired rows at
startup and at least every 30 seconds while running. Expired incident URLs
return 404, and retries are deduplicated while the original event is retained.
Aggregate event and alert counters remain available for rate calculations.

These controls apply to the HTTP collector database and the exports it
generates. Keep the configured policy, producer logs, external backups,
and existing exports under their own retention and access controls.

## Prometheus and Grafana

With the collector credentials from the Compose quickstart set, start
the optional observability profile and send the sample events:

```sh
docker compose --profile observability up --build -d
python3 examples/collector_demo.py
```

Open the [local Grafana dashboard](http://127.0.0.1:3000/d/agent-watch-collector)
to see four panels. Grafana is a local, anonymous Viewer and Prometheus
is reachable only on the Compose network. Scrapes run every five seconds.

- **Event lag:** Time between the producer's optional ISO 8601 `sent_at`
  and collector receipt. Producers need synchronized clocks. Events without
  that field still work and have no lag sample.
- **Dropped events:** Requests rejected by the collector, grouped by
  malformed input, unauthorized credentials, invalid event, or unavailable
  storage. Retries can succeed later. The counter resets when the collector
  restarts.
- **Stale apps:** An app is stale until its first accepted event, and again
  when its last receipt is older than its policy's `heartbeat_seconds`.
- **Alert rate:** Findings per minute per app over a one-minute window.
  The collector counts each unique accepted event once. Policy Lab replays
  do not add to this count.

The collector exposes raw metrics at `http://127.0.0.1:8765/metrics`.
SQLite retains accepted-event and alert totals, and the `watch-metrics`
volume retains Prometheus samples.

### Alerting and recovery

The optional observability profile includes Alertmanager and a local
webhook receiver. It sends notifications for stale apps, sustained scrape
failures, and a sustained rejected-event rate above 12 per minute. Stale
apps must stay stale through a 10-second evaluation window.

After starting Compose, run one sample producer per terminal using the
same collector credentials:

```sh
python3 examples/collector_demo.py --heartbeat-app inventory-app
python3 examples/collector_demo.py --heartbeat-app change-review-app
```

Open the [local notification feed](http://127.0.0.1:8766/notifications).
Stop only the inventory producer with **Ctrl+C**. After its policy's
120-second staleness threshold and the rule evaluation delay, the receiver
records a `firing` notification. Restart that producer to see the matching
`resolved` notification. Leave change review running throughout.

The receiver is a loopback demo with an in-memory history of the last
200 notifications. Repeated deliveries for a retained alert episode
do not add duplicate entries. Configure downstream routing in
`observability/alertmanager.yml` for deployments that need durable or
external notifications.
