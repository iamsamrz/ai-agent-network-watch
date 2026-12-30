# Verification records

Dated test results and downloadable reports from earlier releases.

## Docker runs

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

## iPhone Safari

[Monitor](https://whyflagged.com/agent-network-watch/#incident-monitor) · [Timeline](https://whyflagged.com/agent-network-watch/#defense-preview) · [Policy Lab](https://whyflagged.com/agent-network-watch/#policy-lab)

Verified by Samar in Safari on a physical iPhone on December 28, 2026.

- Opening **Monitor**, **Timeline**, or **Policy Lab** from the README loaded
  the matching view with the menu closed and its name beside **Menu**.
- On all three views, tapping the view name opened the menu, and tapping
  outside closed it.
- With **Reduce Motion off**, opening and closing animated on all three views.
- With **Reduce Motion on**, opening and closing were instant on all three views.

## Pilot form

On December 29, 2026, a test enquiry submitted from the live form was sent
through Resend and confirmed in Samar’s Gmail inbox. The test reference
was `WF-PILOT-1229`.

A follow-up test on December 29, 2026 opened the pilot form from the README
link and submitted an enquiry on the live site. The message arrived in Samar’s
Gmail inbox with test reference `WF-README-1229-A`.
