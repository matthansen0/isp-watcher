# Deployment

## Ubuntu and Docker Compose

Install Docker Engine and the Docker Compose plugin. Clone the repository to the
server and start the service:

```sh
gh auth login --hostname github.com --git-protocol https --web
gh auth setup-git --hostname github.com
gh repo clone matthansen0/isp-watcher
cd isp-watcher
docker compose up -d --build
```

GitHub CLI uses a one-time web sign-in, so you don't need to create or paste a
personal access token. If `gh` is unavailable, install it from
[cli.github.com](https://cli.github.com/), or authenticate Git using your
organization's approved method. The repository can be public or private; after
making it public, cloning no longer requires authentication.

Open **http://localhost:8080** on the server. For updates:

```sh
cd isp-watcher
git pull
docker compose up -d --build
```

The database is stored in the `isp-watcher-data` named volume. `docker compose
down` preserves it; `docker compose down -v` **deletes it**.

## LAN access

To listen on the Ubuntu server's LAN address, create a `.env` file next to the
Compose file:

```dotenv
ISP_WATCHER_BIND=192.168.1.10
ISP_WATCHER_PORT=8080
```

Replace `192.168.1.10` with the server's IP. Restart with `docker compose up -d`.
Allow access only from trusted devices using host and network firewall rules.
Docker-published ports may bypass ordinary UFW rules; use Docker-aware firewall
rules instead of relying on UFW alone. Do not expose this service directly to the
internet.

## Security

**Authentication is intentionally not implemented.** Anyone who can reach the
interface or API can inspect results, change configuration, delete history, and
make the server connect to reachable destinations. Keep it on a trusted network
or VPN, use an SSH tunnel, or put it behind an authenticated reverse proxy.
Cross-origin browser protections are not authentication.

The default image runs as UID/GID `10001` with a read-only root filesystem, all
Linux capabilities dropped, privilege escalation disabled, bounded logs, a
256 MiB memory limit, and a persistent `/data` volume. Compose configures
unprivileged ping sockets; the service needs neither privileged mode nor
`NET_ADMIN`, Docker socket access, or host mounts.

## Existing Compose project

Copy the `isp-watcher` service and `isp-watcher-data` volume declaration from
[compose.yml](../compose.yml) into the existing project. Set `build` to the path
of this repository, for example:

```yaml
services:
  isp-watcher:
    build: ./isp-watcher
    # Keep the remaining service settings from compose.yml.

volumes:
  isp-watcher-data:
```

There are no dependencies on other services and no fixed `container_name`.
Change the **published** host port if 8080 is already in use; the internal port
remains 8080. Or, if the reverse proxy is on the same Compose network, remove
`ports` and proxy to `http://isp-watcher:8080`. Preserve the original Host header
and use same-origin proxying; cross-origin configuration writes are rejected.

## Network modes

The default bridge network is suitable for outbound unicast probes and Compose
integration. Docker/NAT and the server NIC are part of the measured path.
Broadcast discovery and layer-2 diagnostics are not included.

Optional Linux **host networking** removes the bridge/NAT path. Replace the
service's `ports` and `sysctls` entries with:

```yaml
network_mode: host
user: "0:0"
cap_add:
  - NET_RAW
```

Keep `cap_drop: [ALL]`. In this mode, the container binds directly to all host
interfaces on port 8080; published-port variables no longer apply. Restrict
access with a firewall/reverse proxy and make sure the port is free. Host
networking reduces isolation; prefer the default bridge setup.

## Dev container

Open the repository in a VS Code WSL window, then use **Dev Containers: Reopen in
Container**. The included [.devcontainer](../.devcontainer/devcontainer.json)
installs the locked dependencies in an isolated Linux environment. Docker
Engine/Compose must be available to VS Code. The development web port is 8081
on the host, separate from the production default of 8080.
