# OpenTelemetry staging incident

The fictional inventory assistant recorded two tool calls in one trace. The
collector opened exactly one incident.

- `inventory.read` passed.
- `inventory.export` was blocked by the app and flagged as `TOOL_OUTSIDE_POLICY`.

## Why it was flagged

inventory.export is outside the tool allowlist for inventory-staging.

## What to check next

Ask the app owner whether this tool is needed. Keep it outside the allowlist until it is reviewed and approved.

## Verified webhook delivery

- **First delivery:** One `inventory.export` notification reached the authenticated
  staging receiver. It included the reason, next step, and a collector report
  link. The staging run opened the linked report successfully.
- **Duplicate replay:** Zero additional notifications.
- **Receiver outage:** One notification stayed queued while the receiver was unavailable.
- **After recovery:** The queued notification was delivered once, even when the
  first acknowledgement was lost.

Source: [step 8, Verify OpenTelemetry staging incidents on main](https://github.com/iamsamrz/ai-agent-network-watch/actions/runs/52485224465/job/162369403789#step:8:1).
GitHub may require sign-in to display the raw log.

## Verified acknowledgement

The fictional reviewer `staging-reviewer` acknowledged `inventory.export` at
**2026-12-29 15:05:28 UTC** in the private staging monitor. After a full dashboard
restart and an exact replay of the event, the monitor still showed one incident
with the original reviewer and timestamp.

The [passing acknowledgement regression test on main](https://github.com/iamsamrz/ai-agent-network-watch/actions/runs/52548492177/job/162584316021#step:4:1) checks that the
server records the reviewer and UTC time and that both values survive reopening
the collector and replaying the event. The timestamp above comes from the
separate staging browser test.
