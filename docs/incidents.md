# Incidents, review and reminders

Review alerts, record decisions, connect alerts to dependency advisories and send reminders. Run commands from the repository root.

## Agent Action Monitor

[Replay a staging tool incident](https://whyflagged.com/agent-network-watch/#agent-action-monitor)
or run the staging sample from a source checkout:

```sh
python -m pip install opentelemetry-sdk==1.39.1
python -m examples.staging_otel
```

The [verified OpenTelemetry and webhook log on `main`](https://github.com/iamsamrz/ai-agent-network-watch/actions/runs/52485224465/job/162369403789#step:8:1)
shows one `inventory.export` notification, zero duplicate notifications, and
one delivery after recovery. Read the [public incident report](otel-staging-incident.md)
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

## Private Incident Monitor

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

### Staging reminder for recurring exports

The [passing reminder regression test on `main`](https://github.com/iamsamrz/ai-agent-network-watch/actions/runs/52559151336/job/162621436589#step:4:1) verifies the
five-minute deadline, cancellation after acknowledgement, and duplicate-free
recovery. See the [public reminder results](otel-staging-incident.md#verified-five-minute-reminder).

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
[public reminder delivery history](otel-staging-incident.md#verified-reminder-delivery-history).

The [passing private reminder link regression test on `main`](https://github.com/iamsamrz/ai-agent-network-watch/actions/runs/52565699937/job/162644241109#step:4:1) verifies
authenticated access to the exact recurring alert and confirms acknowledgement
leaves the original incident resolved and the reminder delivered. See the
[public verification results](otel-staging-incident.md#verified-private-reminder-link).

When reminders are enabled, the private Incident Monitor shows each recurring
export alert’s deadline and last recorded attempt in UTC. **Waiting** means no
delivery was attempted. **Cancelled** means acknowledgement stopped further
attempts. **Retrying** means an attempt received no successful response.
**Delivered** means the receiver acknowledged delivery. Earlier deliveries
recorded before reminder history was added may have no recorded attempt time.

### Slack staging pilot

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

## Correlate a dependency advisory with a collector alert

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
