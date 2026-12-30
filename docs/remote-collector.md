# Receive events from other machines

By default the collector accepts events only from apps on the same machine. This
optional setup adds a TLS proxy so apps on other machines can send events too.

- Apps connect to one port, 8443, over HTTPS. The app machine always opens the connection.
- The proxy refuses any machine without a certificate you trust. The collector then checks the app's own token.
- That port accepts events only. The dashboard stays on `127.0.0.1` of the collector machine.

You need Docker Compose and `openssl` on the collector machine, and a hostname for the collector that app machines can resolve. The examples use
`collector.example.internal` and an app machine called `inventory-host`.

## 1. Create or supply certificates

### Without your own certificate authority

Run this on a trusted machine, with one name for each app machine:

```sh
sh remote/make-certs.sh certs collector.example.internal inventory-host
```

| Folder | Where it goes |
| --- | --- |
| `certs/proxy` | Stays on the collector machine |
| `certs/apps/inventory-host` | Copy to that app machine over a secure channel, then delete it here |
| `certs/authority` | Keep offline. Anyone with `ca.key` can create trusted certificates |

Run the same command with another name to add a machine later. Existing
certificates are never overwritten. Do not commit the `certs` folder.

### With your own certificate authority

Create a folder with these three PEM files:

| File | Contents |
| --- | --- |
| `collector.pem` | Certificate for the collector hostname, followed by any intermediates |
| `collector.key` | Its private key, without a passphrase |
| `client-ca.pem` | The authority that issues your app machine certificates |

The collector certificate needs the hostname as a subject alternative name and the
server authentication usage. App certificates need the client authentication usage.
Python 3.13 and later also require subject and authority key identifiers.

**Every certificate issued by the authority in `client-ca.pem` can connect to the
proxy.** Use an authority dedicated to WhyFlagged, not one that covers your whole
organisation. The app token is still checked, but it would be the only thing left
separating your apps from every other certificate holder.

## 2. Start the collector and proxy

Set the collector tokens and policy as in the [Compose quickstart](collector.md#live-collector-with-docker-compose),
then run:

```sh
export WATCH_INTAKE_HOST=collector.example.internal
export WATCH_REMOTE_LISTEN=192.0.2.10          # this machine's address on the app network
export WATCH_PROXY_CERTS="$PWD/certs/proxy"
export WATCH_PROXY_USER="$(id -u):$(id -g)"    # must be able to read collector.key
docker compose -f compose.yaml -f compose.remote.yaml up --build -d watch proxy
```

Listen on one specific address, not `0.0.0.0`. Allow TCP 8443 to it only from the
app machines. Docker can bypass some host firewalls, so enforce this on a network
firewall as well.

To combine this with the [production settings](production-security.md), add
`-f compose.production.yaml` before `-f compose.remote.yaml`.

## 3. Connect an app

On the app machine, using its own copied folder and token:

```python
import os
from network_watch_adapter import HTTPAuditAdapter

audit = HTTPAuditAdapter(
    "inventory-remote.sqlite3", "inventory-app", os.environ["INVENTORY_TOKEN"],
    collector_url="https://collector.example.internal:8443",
    ca_file="collector-ca.pem", client_cert="client.pem", client_key="client.key",
)
audit.tool_call("inventory.read", outcome="allowed")
result = audit.flush()
print(result.acknowledged, result.pending, result.failure)
```

`1 0 None` means the event arrived. Call `flush()` regularly from a worker, as
described in the [collector guide](collector.md#queue-audit-events-from-python).

## If events do not arrive

They stay queued on the app machine while you fix the problem.

| What you see | Likely cause |
| --- | --- |
| `failure` is `network` | Wrong address, a firewall, or the proxy is stopped |
| `failure` is `tls` | An expired or untrusted certificate, a hostname that does not match, or a wrong clock |
| `failure` is `server` | The collector is stopped, or `WATCH_INTAKE_HOST` differs from the hostname in the app's URL |
| `DeliveryRejectedError` 401 | Wrong app token, or an app that is not in the policy |
| `DeliveryRejectedError` 422 | The app machine's clock is more than five minutes ahead |

## Renew certificates

Certificates from `make-certs.sh` last one year, and its authority lasts five.
**Nothing warns you before they expire**, so set a reminder. This prints a warning if a
certificate has less than 30 days left:

```sh
openssl x509 -checkend 2592000 -noout -in client.pem
```

To renew, move the old certificate and key aside, run `make-certs.sh` again with the
same names, and install the new files. Apps pick them up on their next flush. After
renewing the collector certificate, run:

```sh
docker compose -f compose.yaml -f compose.remote.yaml restart proxy
```

## Replace an app token

An app can have two active tokens during a planned change. Follow
[Replace an app token](collector.md#replace-an-app-token), and recreate the collector with:

```sh
docker compose -f compose.yaml -f compose.remote.yaml up -d watch
```

## Remove an app machine

Certificates cannot be revoked one at a time. If a machine is lost or compromised,
replace the token for every app it ran outright and recreate the collector, which stops
it from sending events. Do not keep the old token alongside the new one in this case. To stop it connecting at all, create a new authority in a new folder
and reissue the certificates for the machines you keep.

## Limits

- Any trusted machine that has an app's token can send events as that app.
- One collector serves one organisation. There is no separation between customers.
- Only the Python HTTP adapter supports remote collectors.
- The dashboard cannot be opened from other machines.
- Keep the proxy image up to date, because it faces the network.
