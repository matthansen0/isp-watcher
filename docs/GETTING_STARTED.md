# Getting started

The dashboard starts empty: no targets are added or contacted automatically.
Open **Admin** in the web UI to configure checks. For a useful baseline, monitor
the local path and more than one independent internet destination.

## Suggested starting targets

These examples are starting points, not required destinations or endorsements.
Check that you are allowed to probe the targets you choose.

| Name | Type | Scope | Address / options | Interval |
| --- | --- | --- | --- | --- |
| LAN gateway | ICMP | Local network | Your router's LAN IP, e.g. `192.168.1.1` | 5-10 s |
| Access point | ICMP | Local network | AP management IP, if available | 10 s |
| Public destination A | ICMP | Internet | For example, `1.1.1.1` | 10 s |
| Public destination B | HTTP | Internet | For example, `https://example.com` | 15 s |
| DNS resolver | DNS | Internet | Resolver IP, e.g. `9.9.9.9`; query `example.com` / `A` | 15 s |

Use the **actual gateway for the physical LAN**, not the Docker bridge gateway.
Two targets on the same provider or destination are not independent.

## Reading the dashboard

- **At a glance:** per-target observed uptime, incident count, average downtime,
  average latency, failed attempts, and data coverage.
- **Latest observations:** current status and click-through details for recent
  attempts, response information, and errors.
- **Reports:** select a date range, multiple targets, check types, and metrics.
  Graphs can combine latency, successful checks, and failed attempts. Export the
  selected time range and targets as CSV.
- **Admin:** add, edit, disable, or delete targets; set result retention.

To investigate a video-meeting interruption, compare the gateway and multiple
internet checks during the same time range. Add a DNS check if name resolution is
suspect. Monitor an AP's management IP if useful, but a successful ping to the AP
doesn't establish that a laptop's Wi-Fi is reliable.

See [Measurements](MEASUREMENTS.md) for what the report statistics mean and
[Deployment](DEPLOYMENT.md) for how to reach the interface safely.
