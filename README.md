# WhyFlagged

<img src="docs/assets/whyflagged-logo.png" alt="WhyFlagged logo" width="261" />

**See what your AI did, why it was flagged, and what to check next.**

WhyFlagged is a self-hosted monitor for AI applications. Your app reports its
tool calls, network destinations and guardrail decisions. WhyFlagged compares
them with the list you approved for that app and records anything outside it.
It is built for utility, manufacturing and managed service provider (MSP)
security teams.

**WhyFlagged observes and alerts. It does not block.** Your app or gateway does
the blocking.

[Try the demo](https://whyflagged.com/agent-network-watch/#live-demo) · [Discuss a pilot](https://whyflagged.com/agent-network-watch/#pilot) · [Documentation](#documentation)

On December 30, 2026, a live pilot enquiry from whyflagged.com reached the Gmail inbox after the Vercel production redeploy. Test reference: `WF-DOMAIN-1230-B`. A second test submitted through this public README’s **Discuss a pilot** link also reached the Gmail inbox. Test reference: `WF-README-1230-C`.

![Collector timeline with four sample events, two of them flagged: a tool outside policy and a destination outside policy](docs/assets/collector-timeline.png)

*The collector timeline showing events from two fictional sample apps.*

## What it does

- **Flags actions outside the approved list**, app by app, and explains which rule was broken.
- **Tests rule changes first.** Policy Lab replays saved events against proposed rules and shows which alerts would appear, clear or stay the same.
- **Queues events during a collector outage.** The Python adapter stores events locally, up to a limit, and retries without creating duplicates.
- **Leaves sensitive content out.** The collector stores only the hostname from web addresses and discards optional context such as headers and arguments.
- **Supports review.** Export incidents as Markdown or JSON, acknowledge and resolve them, and use the included Prometheus alert rules.

## Run with Docker

```sh
docker run --rm -p 127.0.0.1:8765:8765 ghcr.io/iamsamrz/ai-agent-network-watch:latest
```

Open http://127.0.0.1:8765, pick an option under **Language example**, then
select **Run language example**. The image includes the shell, Java JDK, C++
and C compilers, and Flex. It runs on Linux AMD64 and ARM64. Use the loopback
port mapping shown above for the local dashboard.

To see the collector timeline above with sample apps, follow the
[Compose quickstart](docs/collector.md#live-collector-with-docker-compose).

## Install

Requires Python 3.9 or newer and has no runtime dependencies. Download the
`.whl` from [GitHub Releases](https://github.com/iamsamrz/ai-agent-network-watch/releases/latest),
then install it in your virtual environment. The archive on the same release
page contains the fictional sample files in `examples/`.

```sh
python -m pip install ./ai_agent_network_watch-1.11.0-py3-none-any.whl
ai-agent-network-watch --help
```

## Before you deploy

- WhyFlagged sees only what your app reports. It does not inspect network traffic.
- The dashboard is for the collector machine only. There is no multi-user authorization or tenant isolation.
- Apps on other machines need the TLS proxy in the [remote collector guide](docs/remote-collector.md). Test it in staging first.
- Read [Production security](docs/production-security.md) for secrets, backups and resource limits.

## Documentation

| Guide | Covers |
| --- | --- |
| [Collector](docs/collector.md) | Compose quickstart, Policy Lab, connecting apps, queueing, tokens, retention, Prometheus and Grafana |
| [Incidents](docs/incidents.md) | Agent Action Monitor, private review, reminders, Slack, dependency advisories |
| [Local dashboard and snapshots](docs/snapshots.md) | Monitoring from a local file, and Python, shell, Java, C++ and Lex/Flex examples |
| [Remote collector](docs/remote-collector.md) | Receiving events from other machines over TLS |
| [Production security](docs/production-security.md) | Settings and checks before deployment |
| [iPhone app](ios/README.md) | Xcode setup and results on a physical iPhone |
| [Verification records](docs/verification.md) | Dated test results and reports |

### Private Incident Monitor

Require sign-in, acknowledge and resolve incidents, and send reminders. See the
[setup steps](docs/incidents.md#private-incident-monitor).

## Run the tests

```sh
python3 -m unittest discover -s tests -v
```

GitHub Actions runs the same suite on pushes and pull requests with Python 3.9, 3.14 and 3.15.

Changes to `main` require both Python test jobs and the coverage check. The
coverage job traces the monitor and its CLI subprocesses, and requires at least
95% combined line and branch coverage. To run the same check locally with
Python 3.14:

```sh
python -m pip install coverage==7.15.4
python -m coverage run -m unittest discover -s tests -v
python -m coverage report
```
