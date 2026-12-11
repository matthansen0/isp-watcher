# Operations

## Persistent data and backups

Configuration, retention settings, and results are stored in
`/data/watcher.sqlite3` inside the `isp-watcher-data` Docker named volume.
Container recreation and ordinary `docker compose down` preserve the volume.
`docker compose down -v` deletes it.

For a simple consistent backup, stop the service and back up the entire volume,
including any SQLite WAL files. Do not copy only the main database while checks
are writing. A bind-mounted host directory must be writable by UID/GID `10001`.

## Retention and resources

Result retention defaults to 30 days and is configurable from 1 to 365 days in
the web interface. Cleanup runs hourly. Deleted pages are reused, so the database
file may not shrink; shrinking it requires an offline SQLite `VACUUM` after backup.

Disk usage depends on target count, interval, attempts, and retention. Start with
4-6 targets at 10-15 seconds and 1-2 attempts, then tune. Eight targets at
10 seconds can create roughly two million results per month; attempt details can
consume substantial disk. Reports stream database rows instead of loading all
raw history in memory, but longer ranges still require CPU and disk time. Avoid
100 targets at 5-second intervals with year-long retention on small machines.
Compose resource limits are conservative defaults, not hardware guarantees.

Keep the Ubuntu server's clock synchronized with NTP. Missing samples due to
downtime, disabled checks, overload, or restarts show as reduced report coverage.

## Health and troubleshooting

- `/api/health` reports application and scheduler health. Docker Compose also
  configures a health check. An unhealthy status alone does not restart a running
  container; the restart policy acts if its process exits.
- Check service logs with `docker compose logs -f isp-watcher`.
- Only one Uvicorn worker and one running monitor per database are supported;
  every process starts its own scheduler.
- ICMP checks require Linux `iputils-ping`. The production image includes it and
  uses unprivileged ping sockets in the container's network namespace.
- If a report shows no recent samples, confirm the target is enabled, inspect
  the latest error/attempt details, and check container health and system time.
