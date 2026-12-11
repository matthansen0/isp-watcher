# ISP Watcher

Lightweight, self-hosted network checks and reports for Docker Compose.

## Screenshots

These screenshots use clearly labeled **example data**; they do not represent a
live network or ISP measurement.

![Network overview with example data](screenshots/overview.png)

![Filterable network-quality report with example data](screenshots/reports.png)

## Features

- ICMP, HTTP/HTTPS, DNS, and TCP checks with per-target intervals, timeouts, and
  retries.
- SQLite persistence, editable data retention, and a single-container deployment.
- Uptime and coverage report cards, downtime incidents, latency, and failed attempts.
- Multi-target, multi-metric graphs, custom date ranges, and CSV export.
- Local-versus-internet comparison hints. These are clues, not proof of an ISP fault.

## Quick start

Install Docker Engine and the Compose plugin, then clone and start the app:

```sh
git clone https://github.com/matthansen0/isp-watcher.git
cd isp-watcher
docker compose up -d --build
```

Open **http://localhost:8080** on the server. It listens on the loopback interface
by default. **There is no authentication**; do not expose the service to the public
internet. For LAN access, see [Deployment](docs/DEPLOYMENT.md).

Add your actual LAN gateway as a local target, then at least two independent
internet targets in **Admin**. For guidance, see [Getting started](docs/GETTING_STARTED.md).

## Documentation

- [Getting started and target setup](docs/GETTING_STARTED.md)
- [Deployment, security, and Compose integration](docs/DEPLOYMENT.md)
- [Measurements and report interpretation](docs/MEASUREMENTS.md)
- [Data retention, backups, and resource planning](docs/OPERATIONS.md)
- [Development and tests](docs/DEVELOPMENT.md)

The monitor measures the server/container's network path, not a work laptop's
Wi-Fi. See [Network perspective](docs/MEASUREMENTS.md#what-the-monitor-can-and-cannot-tell-you).

MIT licensed; see [LICENSE](LICENSE).
