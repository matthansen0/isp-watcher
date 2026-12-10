# ISP Watcher

A lightweight, single-container network quality monitor with a bundled web UI,
SQLite storage, and no authentication or cloud dependencies. Designed for Docker
Compose on an Ubuntu server. No database server, frontend build, or CDN required.

## What it does

- **Overview:** per-target uptime report cards (24 hours by default), incident
  counts, average downtime, average latency, failed-attempt rate, and data coverage.
- **Checks:** ICMP echo, HTTP/HTTPS, DNS queries against a specific resolver, and TCP
  connects. Each target has its own interval, timeout, attempt count, and network scope.
- **Reports:** custom date ranges; multiple targets, check types, and metrics on the
  same interactive SVG graph; downtime timelines; CSV export of graph buckets.
- **Details:** recent checks include every attempt, errors, HTTP status, DNS answers
  and TTL, or ICMP reply latency.
- **Storage:** persistent SQLite with WAL, hourly retention cleanup (30 days by
  default, configurable from 1 to 365), eight concurrent checks, no overlapping checks
  for the same target, and at most 100 configured targets.
- **Diagnosis hints:** correlate fresh local and internet checks. The monitor never
  claims that a set of failed checks proves an ISP fault.

## Quick start on Ubuntu

Install Docker Engine and the Docker Compose plugin, then in this directory:

```sh
docker compose up -d --build
docker compose logs -f isp-watcher
```

Open **http://localhost:8080** on the server. By default the published port only
listens on the server's loopback interface. For access from your trusted LAN:

```sh
ISP_WATCHER_BIND=192.168.1.10 docker compose up -d --build
```

Replace `192.168.1.10` with your **server's** LAN IP. You can also put
`ISP_WATCHER_BIND=192.168.1.10` and `ISP_WATCHER_PORT=8080` in a Compose `.env`
file. Protect that port using your host/network firewall. Docker-published ports
can bypass ordinary UFW rules; use Docker-aware firewall rules rather than relying
on UFW alone. Do not expose this service directly to the internet.

The container runs as UID/GID `10001`, with a read-only root filesystem, all Linux
capabilities dropped, no privilege escalation, bounded logs, a 256 MiB memory limit,
and a persistent named volume mounted at `/data`. Compose enables unprivileged ping
sockets in the container's network namespace. It does **not** use privileged mode,
the Docker socket, host mounts, or `NET_ADMIN`.

The container health check verifies the web API and monitoring scheduler.
An unhealthy flag does not itself restart a running container; Docker's restart
policy applies when the process exits.

### Sharing an existing Compose project

Copy the `isp-watcher` service and `isp-watcher-data` volume declaration from
[compose.yml](compose.yml) into your existing Compose file. Set `build` to the
path containing this repository, for example:

```yaml
services:
  isp-watcher:
    build: ./isp-watcher
    # Keep the remaining service settings from compose.yml.

volumes:
  isp-watcher-data:
```

There are no dependencies on other services and no fixed `container_name`. Change
the **published** port if 8080 is already in use; the internal port remains 8080.
If a reverse proxy in the same project provides access, remove `ports` and point
the proxy to `http://isp-watcher:8080`. Preserve the original Host header and use
same-origin proxying; cross-origin configuration writes are rejected.

**No authentication is intentional.** Anyone who can reach the UI/API can view
results, delete history, and make the server probe arbitrary reachable addresses.
Use a trusted LAN, VPN, SSH tunnel, or an authenticated reverse proxy. Browser
cross-origin protections are not a substitute for access control.

### Network perspective

The default bridge network is appropriate for outbound unicast probes and works
alongside other Compose services. Docker/NAT and the server's NIC are part of the
observed path. Broadcast discovery, Wi-Fi signal readings, and layer-2 diagnostics
are not included.

**A wired server cannot test your laptop's wireless link.** If video meetings
blip but the server sees no failures, investigate the laptop, its Wi-Fi/AP path,
VPN, and the meeting provider. You would need an additional probe on that device
or the same wireless path to directly compare it; remote probe collection is not
implemented in this version.

Optional **Linux host networking** removes the bridge/NAT path. Replace the
service's `ports` and `sysctls` entries with:

```yaml
network_mode: host
user: "0:0"
cap_add:
  - NET_RAW
```

Keep `cap_drop: [ALL]`. In this optional mode, root with only `NET_RAW` lets ping
work without changing host-wide ping socket sysctls. The server binds directly to
**all host interfaces on port 8080**, and the Compose published-port variables no
longer apply. Restrict access with a firewall/reverse proxy and ensure that port
is free. Host networking reduces isolation; prefer the default bridge setup.

## Configure a useful baseline

No sample targets are added or contacted automatically. Open **Admin** and add:

| Name | Type | Scope | Address | Suggested interval |
| --- | --- | --- | --- | --- |
| LAN gateway | ICMP | Local | Your actual router IP, e.g. `192.168.1.1` | 5-10 s |
| Access point | ICMP | Local | Your AP's management IP | 10 s |
| Public destination A | ICMP | Internet | `1.1.1.1` | 10 s |
| Public destination B | HTTP | Internet | `https://example.com` | 15 s |
| DNS resolver | DNS | Internet | `9.9.9.9`; query `example.com` / `A` | 15 s |

These are examples, not endorsements or guaranteed probe endpoints. Confirm
that you are allowed to probe the destinations. Use two genuinely independent
internet destinations; two checks against the same provider are not independent.
Docker's default gateway is not necessarily your physical LAN gateway.

Interpretation:

- **Local failure:** investigate the LAN, router, or failing device first.
- **Local passes, multiple internet checks fail:** suspect the WAN/router/ISP path,
  but upstream equipment, filtering, or the container host can also be responsible.
- **Only DNS fails:** investigate the configured resolver and DNS path.
- **Only one destination/protocol fails:** investigate that destination, filtering,
  or protocol rather than declaring the entire connection down.
- **No fresh baseline:** diagnosis explicitly reports insufficient data.

ICMP can be blocked or rate-limited. An AP's management interface may fail while
forwarding works, or respond while a laptop's Wi-Fi is unstable. Compare multiple
check types and the timing of your actual meeting trouble.

## Measurement semantics

- **Interval:** 5 seconds to 24 hours, measured after the previous check finishes.
  At most eight checks run concurrently. Excess due checks wait for a worker.
  No catch-up flood is sent after restarts; long checks can reduce sample frequency.
- **Attempts:** 1-4 sequential attempts per check, all recorded. A check is up if
  **any** attempt passes. Failed attempts (%) is not a full network packet-loss
  measurement: HTTP, DNS, and TCP failures have application/protocol meanings.
- **Latency:** mean of successful attempts only. ICMP uses reply RTT. DNS measures
  resolver query time; TCP includes hostname lookup and connect; HTTP includes
  client/connect/TLS and time to final response headers. HTTP follows up to five
  redirects, verifies TLS certificates, ignores proxy environment variables, and
  does not download the response body. Default expected final status is 200.
  These latencies are not directly interchangeable.
- **Timeout:** configured per attempt/network operation (0.1-10 seconds). OS
  hostname resolution, HTTP redirects, and multiple socket operations can exceed
  that duration. Use literal IPs for critical gateway/TCP/ICMP checks where possible.
- **Downtime:** each observation's state carries forward until the next sample,
  capped at twice that observation's configured interval. Everything beyond that
  is **unknown**, never automatically up or down. A failed sample is timestamped
  when the check completes; actual outage boundaries are only known to sample
  resolution. Shorter-than-interval blips can be missed.
- **Uptime:** time up / known observed time, not total wall-clock time. Always read
  **coverage** alongside it. Gaps split incidents; incident durations are clipped
  to the requested reporting window, including any known state just before it.
  Ongoing incidents end at the last known observation's coverage boundary.
  Incident counts and duration statistics include all incidents; the detail list
  shows the first 200 per target to bound response size. Narrow the window to see more.
- **Statistics:** average and P95 latency use successful check averages; P95 is
  rounded to the nearest millisecond. Jitter is mean absolute latency change
  between consecutive successful checks, excluding failed checks and unknown gaps.
  This is a latency-variation indicator, not RTP/video jitter.
- **Graph/export:** up to 300 buckets per target in the UI (API supports 10-1000).
  Success and failed-attempt percentages are sample-based averages within buckets,
  not time-weighted uptime; use report cards for uptime. Blank buckets stay blank.
  Left axis is ms; right axis is %. Hover points for values and sample counts.
  Reports are snapshots; use **Apply range** to rerun an edited range. The overview
  and latest observations refresh every 10 seconds.
- **History integrity:** editing name, interval, timeout, attempt count, or enabled
  state preserves history. Protocol, address, scope and protocol options cannot be
  changed on an existing target; disable it and add a new target instead.
  Deleting a target permanently deletes its results.

## Storage, backup, and resources

Configuration, retention settings, and results live in `/data/watcher.sqlite3`.
The named volume survives container recreation and `docker compose down`.
**`docker compose down -v` deletes it.** For a consistent simple backup, stop this
service and back up its volume including any SQLite WAL files; do not copy only
the database while checks are writing. If using a bind mount instead, ensure the
directory is writable by UID/GID 10001.

Storage grows with target count, frequency, attempts, and retention. Start with
4-6 targets at 10-15 seconds and 1-2 attempts, then tune. Eight targets at 10 seconds
can produce roughly two million results per month; attempt details can consume
substantial disk. Reports stream database rows instead of loading all raw history
into memory, but large ranges still take CPU and disk time. Avoid 100 targets at
5-second intervals with year-long retention on small machines. The Compose resource
limits are conservative defaults, not measured hardware guarantees.

Cleanup deletes old results hourly; space is reused, so the file does not
necessarily shrink. Shrinking it requires an offline SQLite `VACUUM` after backup.
The host should have correct time/NTP. Missing samples during downtime, disabled
checks, overload, or restarts are visible as reduced coverage.

## Local development and tests

For an isolated Linux environment, open this repository using VS Code's **Dev
Containers: Reopen in Container** command. The included
[dev container](.devcontainer/devcontainer.json) installs the locked dependencies
and uses its own Linux virtual-environment volume, separate from a host `.venv`.
Docker Engine/Compose must be available to VS Code (for a WSL Docker Engine, open
the repository in a WSL VS Code window first). The development web port is 8081
on the host, separate from production's 8080.

Without reopening VS Code, you can also run the same development container:

```sh
docker compose -f .devcontainer/compose.yml run --rm dev uv run --frozen pytest
docker compose -f .devcontainer/compose.yml run --rm --service-ports dev \
  uv run --frozen uvicorn watcher.app:app --host 0.0.0.0 --port 8080 --workers 1
```

For native development:

Requires Python 3.12+ and [uv](https://docs.astral.sh/uv/). On Linux install
`iputils-ping` for ICMP checks.

```sh
uv sync --frozen --group dev
uv run pytest
uv run uvicorn watcher.app:app --host 127.0.0.1 --port 8080 --workers 1
```

Run **one Uvicorn worker and one container per database**; each process starts its
own scheduler. Set `ISP_WATCHER_DB` to change the database path (default:
`data/watcher.sqlite3`). The frontend is plain HTML/CSS/JavaScript served locally.
API documentation is available at `/docs`, with `/api/health` for health checks.

The tests cover reporting gaps and boundaries, persistence/retention, configuration
validation, partial attempts, scheduler behavior, browser-write protections, and
real local HTTP/TCP/DNS probes. They do not contact public probe destinations.

## Not included

Alerts, speed tests, traceroute, distributed agents, meeting-client telemetry, and
automatic attribution to a specific ISP hop are intentionally outside this initial
version. A bandwidth-heavy speed test can itself disrupt meetings; lightweight
frequent checks are a better starting point.

MIT licensed; see [LICENSE](LICENSE).