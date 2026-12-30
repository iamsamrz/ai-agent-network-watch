# WhyFlagged

<img src="docs/assets/whyflagged-logo.png" alt="WhyFlagged logo" width="261" />

**See what your AI did, why it was flagged, and what to check next.**

[Run the WhyFlagged demo](https://whyflagged.com/agent-network-watch/#live-demo) · [Try the live WhyFlagged walkthrough](https://whyflagged.com/agent-network-watch/#walkthrough) to see why a stock lookup can be allowed while an outside website connection still needs review.

[Website approved](https://whyflagged.com/agent-network-watch/?scenario=approved#live-demo) · [Website unapproved](https://whyflagged.com/agent-network-watch/?scenario=unapproved#live-demo)

Monitor tool use, network destinations, guardrail decisions, and telemetry health for AI applications. The fictional red-team replay is a set of audit records. The blue-team monitor compares them with a per-application policy and emits JSON alerts. It never sends network traffic or executes a recorded tool call.

## Pilot enquiry

[Discuss a WhyFlagged pilot](https://whyflagged.com/agent-network-watch/#pilot)
to tell us about your organisation and what you’d like to test.

On December 29, 2026, a test enquiry submitted from the live form was sent
through Resend and confirmed in Samar’s Gmail inbox. The test reference
was `WF-PILOT-1229`.

A follow-up test on December 29, 2026 opened the pilot form from the README
link and submitted an enquiry on the live site. The message arrived in Samar’s
Gmail inbox with test reference `WF-README-1229-A`.

## iPhone app

[WhyFlagged for iPhone and Xcode setup](ios/README.md) includes instructions for running the SwiftUI app and results from both demo scenarios on a physical iPhone.

## iPhone Safari verification

[Monitor](https://whyflagged.com/agent-network-watch/#incident-monitor) · [Timeline](https://whyflagged.com/agent-network-watch/#defense-preview) · [Policy Lab](https://whyflagged.com/agent-network-watch/#policy-lab)

Verified by Samar in Safari on a physical iPhone on December 28, 2026.

- Opening **Monitor**, **Timeline**, or **Policy Lab** from this README loaded
  the matching view with the menu closed and its name beside **Menu**.
- On all three views, tapping the view name opened the menu, and tapping
  outside closed it.
- With **Reduce Motion off**, opening and closing animated on all three views.
- With **Reduce Motion on**, opening and closing were instant on all three views.

## Install

Requires Python 3.9 or newer and has no runtime dependencies. Download the
`.whl` from [GitHub Releases](https://github.com/iamsamrz/ai-agent-network-watch/releases/latest),
then install it in your virtual environment. The archive on the same release
page contains the fictional sample files in `examples/`.

```sh
python -m pip install ./ai_agent_network_watch-1.10.0-py3-none-any.whl
ai-agent-network-watch --help
```

## Run with Docker

```sh
docker run --rm -p 127.0.0.1:8765:8765 ghcr.io/iamsamrz/ai-agent-network-watch:latest
```

Open http://127.0.0.1:8765, pick an option under **Language example**, then
select **Run language example**. The image includes the shell, Java JDK, C++
and C compilers, and Flex. It runs on Linux AMD64 and ARM64. Use the loopback
port mapping shown above for the local dashboard.

Download the Markdown reports from the [verified Docker run](https://github.com/iamsamrz/ai-agent-network-watch/actions/runs/52046874029).
Each ZIP contains the Linux shell, Java, C++, and Lex/Flex reports.

- [AMD64 Markdown reports (ZIP)](https://www.samzemeer.com/reports/agent-network-watch/markdown-amd64.zip)
- [ARM64 Markdown reports (ZIP)](https://www.samzemeer.com/reports/agent-network-watch/markdown-arm64.zip)

The [verified v1.7.0 two-app demo](https://github.com/iamsamrz/ai-agent-network-watch/actions/runs/52051077819)
also produced Markdown and JSON incident reports for both apps:

- [AMD64 two-app incident reports (ZIP)](https://www.samzemeer.com/reports/agent-network-watch/v1.7.0/two-app-amd64.zip)
- [ARM64 two-app incident reports (ZIP)](https://www.samzemeer.com/reports/agent-network-watch/v1.7.0/two-app-arm64.zip)

The [verified v1.8.0 alert and recovery run](https://github.com/iamsamrz/ai-agent-network-watch/actions/runs/52054507899)
recorded one stale alert for the inventory app and one matching recovery:

- [AMD64 v1.8.0 alert and recovery report (ZIP)](https://www.samzemeer.com/reports/agent-network-watch/v1.8.0/alert-recovery-amd64.zip)
- [ARM64 v1.8.0 alert and recovery report (ZIP)](https://www.samzemeer.com/reports/agent-network-watch/v1.8.0/alert-recovery-arm64.zip)

The [verified v1.9.0 queue recovery run](https://github.com/iamsamrz/ai-agent-network-watch/actions/runs/52057472639)
recorded all four queued events exactly once after the Docker collector restarted:

- [AMD64 v1.9.0 queue recovery report (ZIP)](https://www.samzemeer.com/reports/agent-network-watch/v1.9.0/queue-recovery-amd64.zip)
- [ARM64 v1.9.0 queue recovery report (ZIP)](https://www.samzemeer.com/reports/agent-network-watch/v1.9.0/queue-recovery-arm64.zip)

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

### Try Policy Lab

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

### Connect an app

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
tool name or hostname as the target. Send non-sensitive metadata in the required fields. See the redaction rules below. The collector records server receipt time.
Reuse an event ID for retries of the same event and a request ID to group
related events. New events return HTTP 201 and exact retries return HTTP
200 without duplicating the timeline. A conflicting reuse returns HTTP 422.

The collector records policy findings separately from the application's
reported outcome. Its findings are historical records, so an allowed
event does not erase an earlier alert. The legacy snapshot monitor still
tracks alert opens and clears. The collector view shows the latest 100
events and the local database retains earlier events until they expire. Dashboard and report
reads are local, and the Compose port is published on loopback.

### Agent Action Monitor

[Replay a staging tool incident](https://whyflagged.com/agent-network-watch/#agent-action-monitor)
or run the staging sample from a source checkout:

```sh
python -m pip install opentelemetry-sdk==1.39.1
python -m examples.staging_otel
```

The [verified OpenTelemetry and webhook log on `main`](https://github.com/iamsamrz/ai-agent-network-watch/actions/runs/52485224465/job/162369403789#step:8:1)
shows one `inventory.export` notification, zero duplicate notifications, and
one delivery after recovery. Read the [public incident report](docs/otel-staging-incident.md)
without signing in. The [passing acknowledgement regression test on `main`](https://github.com/iamsamrz/ai-agent-network-watch/actions/runs/52548492177/job/162584316021#step:4:1)
checks that the reviewer and UTC timestamp survive reopening the collector
and replaying the same event.

The [passing resolution regression test on `main`](https://github.com/iamsamrz/ai-agent-network-watch/actions/runs/52550555194/job/162591442423#step:4:1)
checks that an exact replay preserves the resolution and its evidence, while
a fresh export attempt opens a separate alert.

The [passing recurrence regression test on `main`](https://github.com/iamsamrz/ai-agent-network-watch/actions/runs/52553499719/job/162601709498#step:4:1)
checks that exact retries add no recurrences, a fresh matching alert links to
the prior resolution, and different apps or tools stay separate.

The sample starts an isolated loopback collector. An OpenTelemetry SDK exporter
forwards the tool name, reported outcome, and trace ID through the authenticated
audit adapter. The collector records two actions on the same trace. It finds
`inventory.read` within policy and opens one incident for `inventory.export`,
which the sample app reports as blocked. The incident explains which allowlist
rule was violated and what to check with the app owner. Tool arguments stay
outside the audit queue and collector. The sample uses SDK spans and a dedicated
exporter for this metadata. The collector keeps its existing audit protocol.

The staging replay also sends the incident reason, next step, and local report
link to a bearer-authenticated loopback webhook. The SQLite outbox keeps pending
notifications across restarts and uses the collector event ID as the delivery
key. The staging receiver rejects missing credentials and deduplicates retries
using that key. The replay checks normal delivery, duplicate enqueue, receiver
outage, and a lost acknowledgement during recovery. The public monitor shows
those verified outcomes using fictional data and links to the public incident
report.

### Queue audit events from Python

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

#### Send events to another machine

Plain HTTP works only with a collector on `127.0.0.1`. To reach a collector on
another machine, use an `https://` URL. This needs a TLS proxy in front of the
collector's [event-only intake port](#event-only-intake-port). The
[remote collector guide](docs/remote-collector.md) sets one up with Docker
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

### Replace an app token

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

### Event-only intake port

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
The [remote collector guide](docs/remote-collector.md) covers the full setup.

Events can carry a `sent_at` time up to five minutes ahead of the collector's
clock, so a small clock difference does not hold up an app's queue. Later times
are rejected with HTTP 422.

### Sensitive fields and retention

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

## Local dashboard

```sh
ai-agent-network-watch dashboard
```

Open http://127.0.0.1:8765 in your browser. Select **Run red-team replay** to
open four alerts and **Run healthy replay** to clear them. **Play full sequence**
runs healthy, red-team, and healthy in order. **Download Markdown report**
exports the currently displayed replay. You can also use
`python3 watch.py dashboard` from a source checkout or set a different port
with `dashboard --port 9000`.

The dashboard stays on loopback. By default it shows only the bundled fictional
replays. To monitor your own audit snapshots and keep incident history, run:

```sh
ai-agent-network-watch dashboard --policy policy.json --events current-events.jsonl \
  --db watch-incidents.sqlite3 --interval 5
```

In **Live incident history**, the dashboard shows the most recent incidents,
with active ones first, and provides a Markdown download per incident. The
server checks snapshots even when the browser is closed. Use the same database
and input paths on restart to reopen the same history. Replays do not create
live incidents. Keep the SQLite file private because it contains application
names, findings, and timestamps.

Publish bounded snapshots atomically. A valid snapshot that no longer contains
a finding clears its incident. An invalid or unavailable snapshot preserves the
last state and displays a telemetry error. If you want JSON alerts on stdout,
use the CLI's `--watch` mode below.

## Connect a Python application

Record your app's decisions at the point where it authorizes tool calls or
network requests. The adapter records metadata and leaves execution and
enforcement to your app.

```python
from network_watch_adapter import AuditAdapter

audit = AuditAdapter("current-events.jsonl", "my-assistant")
audit.heartbeat()  # Refresh periodically, even when the app is idle.
audit.tool_call("inventory.read", outcome="allowed")
audit.network_request("https://inventory.example.test/v1/items", outcome="allowed")
```

Use the same application name in your policy and start the dashboard with
`--policy` and `--events` as shown above. The adapter publishes atomically and
keeps up to 500 decision records from the last 300 seconds by default. Schedule
heartbeats faster than the policy timeout. Each heartbeat republishes the
snapshot and removes expired records. Use one adapter instance per snapshot.
Starting a new adapter instance begins a new audit window when it first
publishes, while the dashboard's SQLite history persists.

Network records contain only the hostname and decision, with no request
paths, credentials, headers, or bodies. Tool records contain the name and
decision. Mark a failed decision as blocked only if your app actually denied
it. The audit decision does not represent the eventual HTTP or tool response.

### Run the sample app

Install the wheel, then run these from the source archive directory:

```sh
python examples/adapter_sample.py --exercise --events sample-audit.jsonl
ai-agent-network-watch dashboard --policy examples/adapter-policy.json \
  --events sample-audit.jsonl --db sample-incidents.sqlite3
```

The sample reads fictional inventory and makes an allowed request to its own
loopback fixture. Exercise mode also records a blocked write and a blocked
request to a fictional external host. Only the local request is sent.
**Live incident history** should show two alerts. In another terminal, rerun
the sample without `--exercise` to publish the healthy snapshot and clear them.

## Connect Linux scripts, Java, C++, or Lex/Flex

The installed `record` command reads newline-delimited JSON from stdin, adds
the configured app name and current UTC timestamps, and publishes the same
bounded snapshots as the Python adapter. One producer process should own each
output snapshot. Records use these exact shapes:

```jsonl
{"kind":"heartbeat"}
{"kind":"tool_call","name":"inventory.read","outcome":"allowed"}
{"kind":"egress","url":"https://inventory.example.test/items","outcome":"allowed"}
```

For long-running producers, flush each record and send a periodic heartbeat.
The recorder exits with status 2 on invalid input and keeps the last snapshot
successfully written. Network events store only the destination hostname.

In the dashboard, choose **Language example** and select **Run language
example**. The local dashboard runs the chosen bundled example and shows its
two expected findings in the replay panels, with an optional Markdown download.
Install the tools for the options you want to run: `sh` for Linux shell,
`javac` and `java` for Java, `c++` for C++, and `flex` and `cc` for Lex/Flex.
Each run uses an isolated temporary directory and fictional audit inputs.

The source archive includes four producers in `examples/multilanguage/`. From
that directory, choose a sample and pipe it into the recorder. The examples
emit fictional metadata.

```sh
# Linux / POSIX shell
sh emit.sh | ai-agent-network-watch record --app audit-demo --events audit.jsonl

# Java (JDK 8 or newer)
javac AuditDemo.java
java -cp . AuditDemo | ai-agent-network-watch record --app audit-demo --events audit.jsonl

# C++ (C++17 compiler)
c++ -std=c++17 audit_demo.cpp -o audit-cpp
./audit-cpp | ai-agent-network-watch record --app audit-demo --events audit.jsonl

# Lex/Flex (Flex and a C compiler)
flex -o audit_lex.c audit_lex.l
cc audit_lex.c -o audit-lex
./audit-lex < decisions.txt > decisions.jsonl
ai-agent-network-watch record --app audit-demo --events audit.jsonl < decisions.jsonl
```

Start the dashboard with the sample policy and look for two alerts in **Live
incident history**, one for the blocked tool and one for the blocked destination.
Run it soon after producing the snapshot so the demo heartbeat is still fresh.

```sh
ai-agent-network-watch dashboard --policy policy.json --events audit.jsonl --db incidents.sqlite3
```

## Try it

From the directory containing `examples/`, run both replays. In a source
checkout, `python3 watch.py` also works in place of the installed command.

```sh
ai-agent-network-watch --policy examples/policy.json --events examples/healthy.jsonl --at 2026-01-01T12:00:10Z
ai-agent-network-watch --policy examples/policy.json --events examples/red-team-replay.jsonl --at 2026-01-01T12:00:10Z --report replay.md
```

The healthy replay exits 0. The red-team replay exits 3 and reports an allowed write outside policy, a blocked external destination, a guardrail block, and a stale heartbeat. The optional Markdown report lists the findings and recorded outcomes. Invalid data exits 2.

## Continuous monitoring

```sh
ai-agent-network-watch --policy policy.json --events current-events.jsonl --watch 5
```

Use your application gateway, tool runtime, or network proxy to produce JSON Lines in the sample format. Record app identity and allowed or blocked outcomes at the source. Write heartbeats even when an application is idle. The monitor uses exact tool names and exact hostnames, and reloads the event snapshot every polling interval. Publish bounded snapshots with an atomic file replacement. Keep the latest heartbeat for each app and the audit events you want to keep under review. Removing an event can clear its finding, so archive events separately for investigation.

The watcher emits one record when a finding opens and another when it clears. On a malformed or unavailable snapshot it reports the error on stderr, retains the last findings, and retries. Keep the input and policy files writable only by trusted producers. The prototype trusts reported identity, destination, timestamp, and outcome. It does not inspect raw prompts, verify log provenance, or enforce policy.

## Run the tests

```sh
python3 -m unittest discover -s tests -v
```

GitHub Actions runs the same suite on pushes and pull requests with Python 3.9 and 3.14.

Changes to `main` require both Python test jobs and the coverage check. The
coverage job traces the monitor and its CLI subprocesses, and requires at least
95% combined line and branch coverage. To run the same check locally with
Python 3.14:

```sh
python -m pip install coverage==7.15.4
python -m coverage run -m unittest discover -s tests -v
python -m coverage report
```

### Correlate a dependency advisory with a collector alert

Supply PR review metadata and the ID of a saved collector alert. The command
reads the public GitHub Advisory Database and the dashboard's loopback incident
endpoint, then prints a JSON timeline. Use the collector's displayed port.

```bash
ai-agent-network-watch incident-timeline \
  --review examples/incident-review.json --collector-port 8765 --incident-id 1
```

The example describes fictional PR #42 and references a real public advisory.
To reproduce it, record a fictional staging alert for `inventory-app` with
`sent_at` set to `2026-01-15T09:12:00Z` and substitute its returned incident ID.
For your own data, set `reviewed_at` to the time the PR dependency was reviewed.
The command requires matching service names and an alert observed within 24
hours after the review. The relationship is always `unconfirmed`, and the
report lists the advisory's version ranges for a reviewer to check against the
deployed version.

To refresh the incident from the local dashboard, start it with both
`--collector-policy examples/collector-policy.json` and
`--incident-review examples/incident-review.json`. Set the collector tokens
as described in the collector setup. Click **Refresh incident** to fetch the
current GitHub advisory and read all retained findings for the reviewed service
in the 24-hour review window. The same incident can gain new alerts without
changing its **Unconfirmed** relationship.

### Private Incident Monitor

Start a fresh loopback dashboard with `--private-monitor` to require sign-in
for the dashboard, incident exports and other read APIs. The collector's event
submission endpoint continues to use per-application bearer tokens.

1. Set `WHYFLAGGED_MONITOR_PASSWORD` in the dashboard process environment to a
   unique password of at least 24 characters. Configure `WATCH_COLLECTOR_TOKENS`
   as in the collector setup.
2. Run `ai-agent-network-watch dashboard --private-monitor --collector-policy examples/collector-policy.json`.
3. Open the displayed loopback URL and sign in with the configured username
   (default `monitor`) and password.
   Select **Incident Monitor**. It checks the collector every two seconds and
   shows policy alerts by default. Turn off **Alerts only** to see recent events.

In the **Private Incident Monitor**, sign in and select **Acknowledge incident**.
WhyFlagged records the first acknowledgement with the signed-in account name
and server UTC time. The record follows the incident’s retention period and
survives collector restarts and exact event retries. Set
`WHYFLAGGED_MONITOR_USERNAME` to a named reviewer account for staging. The
default sign-in name is `monitor`, and a shared account is attributed to that
account name.

To resolve an acknowledged incident, enter a reason and the ID of a newer
collector event showing the same action blocked for the same app and policy
finding. The private monitor records the first resolution, reviewer, UTC time,
and a link to the evidence. A retry using the original event ID leaves the
resolution intact. A new event ID can create a separate open alert.

When a fresh alert matches an earlier resolution for the same app, action
kind, target, and finding, the private monitor shows **This happened again**
with the prior decision and its evidence. It links to the latest matching
resolution before the event time, using server receipt time when no event
time is supplied. Exact retries add no recurrence, alerts for different
apps or tools stay separate, and the new incident stays open for review.

Private mode is intended for the machine running the collector. The public
WhyFlagged demo uses sample data. When using an existing collector, stop its
previous dashboard process before starting private mode with the same database.

#### Staging reminder for recurring exports

The [passing reminder regression test on `main`](https://github.com/iamsamrz/ai-agent-network-watch/actions/runs/52559151336/job/162621436589#step:4:1) verifies the
five-minute deadline, cancellation after acknowledgement, and duplicate-free
recovery. See the [public reminder results](docs/otel-staging-incident.md#verified-five-minute-reminder).

Run the private monitor with a fixed port and set
`WHYFLAGGED_REMINDER_WEBHOOK_PORT` and `WHYFLAGGED_REMINDER_WEBHOOK_TOKEN`
(a separate 32–256 character bearer token). WhyFlagged posts to `/incidents`
on the configured loopback receiver. After five minutes from collector receipt,
an unacknowledged recurring `inventory.export` alert becomes eligible for one
reminder. Acknowledgement before delivery cancels it. The reminder includes the
configured reviewer account, prior decision, and private report and evidence links.
Open the reminder’s `incident_url` on the collector host and sign in to review
and acknowledge the exact alert, even after it leaves the recent timeline.
Acknowledging it leaves the prior resolution and any Delivered reminder intact.

Restart with the same database to keep the original deadline and delivery
receipt. The receiver must persist and deduplicate the supplied
`Idempotency-Key` before acknowledging delivery so a lost HTTP response
cannot create a second notification.

The [passing reminder-history regression test on `main`](https://github.com/iamsamrz/ai-agent-network-watch/actions/runs/52563184393/job/162635508960#step:4:1) verifies the
deadline, last attempt, cancellation, and delivery after recovery. See the
[public reminder delivery history](docs/otel-staging-incident.md#verified-reminder-delivery-history).

The [passing private reminder link regression test on `main`](https://github.com/iamsamrz/ai-agent-network-watch/actions/runs/52565699937/job/162644241109#step:4:1) verifies
authenticated access to the exact recurring alert and confirms acknowledgement
leaves the original incident resolved and the reminder delivered. See the
[public verification results](docs/otel-staging-incident.md#verified-private-reminder-link).

When reminders are enabled, the private Incident Monitor shows each recurring
export alert’s deadline and last recorded attempt in UTC. **Waiting** means no
delivery was attempted. **Cancelled** means acknowledgement stopped further
attempts. **Retrying** means an attempt received no successful response.
**Delivered** means the receiver acknowledged delivery. Earlier deliveries
recorded before reminder history was added may have no recorded attempt time.

#### Slack staging pilot

On the collector host, configure a channel-scoped Slack incoming webhook as
`WHYFLAGGED_SLACK_WEBHOOK_URL` in the relay process environment. Use the same
`WHYFLAGGED_REMINDER_WEBHOOK_TOKEN` and port configured on the private monitor.
Keep the relay database on persistent storage and preserve it on restart.

```sh
python -m examples.slack_pilot_receiver --port 8767 --db slack-pilot-delivery.sqlite3
```

Use a fictional staging alert and open its private link on the collector host.
The relay records Slack confirmation before returning success to WhyFlagged.
A repeat of a confirmed message ID returns success without sending another
Slack message. If the relay cannot connect to Slack, or Slack rejects the
message with an error, WhyFlagged retries about every five seconds until it is
delivered or acknowledged. If the outcome is uncertain, such as a timeout after
sending or a 502 or 504 gateway error, the relay leaves the message unconfirmed
and does not repost it. Check the staging channel for the reminder ID before
taking any manual recovery action. The relay database is readable only by its
owner.
