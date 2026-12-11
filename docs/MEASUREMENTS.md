# Measurements and interpretation

The monitor provides observations of the server/container's network path. It
cannot prove the root cause of a failure or directly measure a different device's
network path.

## Interpreting checks

- A failed local gateway check means to investigate the local path or target first.
- If a local check passes while multiple independent internet targets fail, the
  WAN/router/ISP path may be involved. The container host, upstream equipment,
  filtering, and the targets themselves can also cause that pattern.
- If DNS alone fails, investigate the configured resolver and DNS path.
- If only one target or protocol fails, investigate that destination, protocol,
  or network filtering before concluding the connection is down.
- If there is no fresh baseline, the diagnosis indicates insufficient data.

These are hints—not proof or a specific ISP-hop attribution. ICMP may be blocked
or rate-limited even while regular traffic works.

## Check behavior

- **Interval:** 5 seconds to 24 hours, measured after the preceding check completes.
  At most eight checks run concurrently. Excess due checks wait for a worker.
  Restarts do not trigger catch-up bursts; slow checks reduce sample frequency.
- **Attempts:** one to four sequential attempts, all recorded. A check is up if
  **any** attempt passes. Failed attempts (%) is not packet loss for HTTP, DNS,
  or TCP; those failures have protocol-specific meanings.
- **Latency:** mean of successful attempts only. ICMP uses reply RTT. DNS measures
  resolver query time; TCP includes hostname lookup and connect. HTTP includes
  client/connect/TLS and time to the final response headers. HTTP follows up to
  five redirects, verifies TLS certificates, ignores proxy environment variables,
  and does not download the response body. Default expected final status is 200.
  Latencies across different check types are not directly interchangeable.
- **Timeout:** configured per attempt/network operation (0.1-10 seconds). OS
  hostname resolution, redirects, and multiple socket operations can exceed that
  duration. Use literal IPs for critical gateway/TCP/ICMP checks where possible.

## Reports and statistics

- **Downtime:** each observation's state carries forward until the next sample,
  capped at twice that observation's configured interval. Longer gaps are unknown,
  never implicitly up or down. A failed sample is timestamped when the check
  completes; the true outage boundary is only known to sample resolution. Very
  short blips can fall between checks.
- **Uptime:** known up time / observed time—not total wall-clock time. Always read
  **coverage** alongside uptime. Incidents are split by observation gaps and clipped
  to the requested reporting window. Ongoing incidents end at their known coverage
  boundary. Incident counts and duration statistics include all incidents; the
  detail list shows up to 200 per target to bound response size.
- **Latency:** average and P95 use successful check averages; P95 is rounded to
  the nearest millisecond. Jitter is mean absolute latency change between
  consecutive successful checks, excluding failed checks and unknown gaps. This
  is a latency-variation indicator, not RTP or video-call jitter.
- **Graph/export:** the UI uses up to 300 buckets per target; the API supports
  10-1000. Success/failure percentages are per-sample bucket averages, not
  time-weighted uptime; use report cards for uptime. Blank buckets stay blank.
  The graph's left axis is milliseconds and its right axis is percentages. Hover
  points to inspect values and sample counts. Reports are snapshots; select
  **Apply range** to rerun an edited range.

## What the monitor can and cannot tell you

A wired server cannot test a laptop's Wi-Fi signal or wireless link. If meetings
blip but the server sees no failures, investigate the laptop, AP/Wi-Fi path, VPN,
and meeting provider. Directly comparing that device requires a probe running on
the device or on the same wireless path; distributed probes are not implemented.

An AP can respond to management pings even if wireless forwarding is unstable,
or fail to respond while forwarding works. Compare multiple independent targets,
protocols, and the timing of the actual interruption.
