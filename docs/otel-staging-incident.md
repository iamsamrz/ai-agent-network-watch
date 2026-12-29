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

## Verified resolution

In the private staging browser test, `staging-reviewer` resolved the original
`inventory.export` incident at **2026-12-29 15:16:36 UTC**. The reviewer recorded
that the inventory assistant needed lookup access only and attached a newer
collector event showing the same export action was still blocked.

- **Exact replay:** After a dashboard restart, replaying the original event
  preserved its resolution and linked blocked-event evidence.
- **Fresh attempt:** A new event ID opened a separate
  `TOOL_OUTSIDE_POLICY` alert for `inventory.export`.

The [passing resolution regression test on main](https://github.com/iamsamrz/ai-agent-network-watch/actions/runs/52550555194/job/162591442423#step:4:1) verifies that reopening
the collector and replaying the original event preserves the stored resolution
and evidence and that a fresh attempt opens a separate alert. The exact
timestamp above comes from the staging browser test.

## Verified recurrence

- **Exact retry:** Zero additional recurrences, including a retry of the fresh alert.
- **Fresh matching attempt:** A new `inventory.export` event opened one new alert
  linked to the prior resolution and its blocked-event evidence. The prior
  incident stayed resolved, and the new alert remained open for review.
- **Different app or tool:** Each opened a separate alert without linking to
  the prior resolution.

The [passing recurrence regression test on main](https://github.com/iamsamrz/ai-agent-network-watch/actions/runs/52553499719/job/162601709498#step:4:1) verified these cases
and confirmed that the link to the prior resolution survived reopening the collector.

## Verified five-minute reminder

The [passing reminder regression test on main](https://github.com/iamsamrz/ai-agent-network-watch/actions/runs/52559151336/job/162621436589#step:4:1) used a simulated clock
and an authenticated staging webhook to verify the recurring
`inventory.export` alert.

- **At five minutes:** One webhook notification was recorded for the
  unacknowledged alert. Nothing was sent before the deadline. The notification
  included the reviewer, prior decision, and private report and evidence links.
- **Acknowledged in time:** Acknowledgement before the deadline cancelled
  delivery. Zero reminders were sent.
- **Retries and restarts:** An exact event retry kept the original deadline.
  After a simulated lost webhook response, the receiver retained one
  notification. A later restart made no additional delivery attempt.

## Verified reminder delivery history

The [passing reminder-history regression test on main](https://github.com/iamsamrz/ai-agent-network-watch/actions/runs/52563184393/job/162635508960#step:4:1) checked the
private timeline with an authenticated staging receiver and a simulated clock.

- **Cancelled:** Acknowledgement stopped delivery. No last attempt was recorded.
- **Retrying:** The receiver was unavailable. The last attempt was recorded at
  the five-minute deadline.
- **Delivered after retry:** The original deadline stayed unchanged. The last
  attempt updated to the successful recovery attempt two simulated seconds later.

The receiver recorded exactly one reminder despite a lost response and an exact
event retry. A later restart made no additional delivery attempt.

## Verified private reminder link

The staging reminder contained a private link to the recurring
`inventory.export` alert. Signed-out access required sign-in. After signing in,
`staging-reviewer` landed on the exact alert even after 101 newer events had
pushed it out of the recent timeline. The page showed the prior decision,
blocked-event evidence, and reminder status.

Acknowledging the recurring alert left the original incident **Resolved** and
the reminder **Delivered**. The [passing private reminder link regression test on main](https://github.com/iamsamrz/ai-agent-network-watch/actions/runs/52565699937/job/162644241109#step:4:1)
verifies the access controls, exact incident lookup, and unchanged statuses.
The staging browser test verified the reviewer interaction.
