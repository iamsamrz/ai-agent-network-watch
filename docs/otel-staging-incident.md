# OpenTelemetry staging incident

The fictional inventory assistant recorded two tool calls in one trace. The
collector opened exactly one incident.

- `inventory.read` passed.
- `inventory.export` was blocked by the app and flagged as `TOOL_OUTSIDE_POLICY`.

## Why it was flagged

inventory.export is outside the tool allowlist for inventory-staging.

## What to check next

Ask the app owner whether this tool is needed. Keep it outside the allowlist until it is reviewed and approved.

Source: [verified OpenTelemetry staging check on main](https://github.com/iamsamrz/ai-agent-network-watch/actions/runs/52481362685/job/162356471881#step:8:1).
GitHub may require sign-in to display the raw log.
