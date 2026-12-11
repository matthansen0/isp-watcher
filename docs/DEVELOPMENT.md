# Development

## VS Code Dev Container

Open this repository in a VS Code WSL window and run **Dev Containers: Reopen in
Container**. Docker Engine/Compose must be available to VS Code. Dependencies are
installed from the checked-in lockfile, and the Linux virtual environment uses a
separate Docker volume rather than the host `.venv`. The development web port is
8081 on the host.

Without reopening VS Code:

```sh
docker compose -f .devcontainer/compose.yml run --rm dev uv run --frozen pytest
docker compose -f .devcontainer/compose.yml run --rm --service-ports dev \
  uv run --frozen uvicorn watcher.app:app --host 0.0.0.0 --port 8080 --workers 1
```

## Native development

Requires Python 3.12+ and [uv](https://docs.astral.sh/uv/). On Linux, install
`iputils-ping` for ICMP checks.

```sh
uv sync --frozen --group dev
uv run pytest
uv run uvicorn watcher.app:app --host 127.0.0.1 --port 8080 --workers 1
```

Set `ISP_WATCHER_DB` to override the default `data/watcher.sqlite3` database path.
The plain HTML/CSS/JavaScript frontend needs no separate build step. API docs are
available at `/docs`.

Tests cover reporting gaps and boundaries, persistence and retention, configuration
validation, partial attempts, scheduler behavior, browser-write protections, and
local HTTP/TCP/DNS probes. They do not contact public probe destinations.

## Scope

Alerts, speed tests, traceroute, distributed agents, meeting-client telemetry, and
automatic attribution to a specific ISP hop are not included. Bandwidth-heavy
speed tests can themselves disrupt meetings; lightweight frequent checks are a
better starting point.
