import math
from collections import Counter
from collections.abc import Iterable
from itertools import chain, pairwise

from watcher.storage import Store


def summarize(rows: Iterable[dict], start: float, end: float, points: int = 300) -> dict:
    width = (end - start) / points
    buckets = {}
    uptime = downtime = 0.0
    incidents = []
    incident_count = 0
    longest_downtime = 0.0
    incident_seconds = 0.0
    active_start = active_end = None
    previous_latency = None
    jitter_total = 0.0
    jitter_count = 0
    latency_histogram = Counter()
    latency_total = 0.0
    latency_count = 0
    previous_timestamp = None
    previous_interval = None
    loss_total = 0.0
    sample_count = 0

    def finish_incident():
        nonlocal incident_count, longest_downtime, incident_seconds
        seconds = active_end - active_start
        incident_count += 1
        incident_seconds += seconds
        longest_downtime = max(longest_downtime, seconds)
        if len(incidents) < 200:
            incidents.append({
                "start": active_start, "end": active_end, "duration_seconds": round(seconds, 3)
            })

    for row, following in pairwise(chain(rows, [None])):
        timestamp = row["timestamp"]
        next_time = following["timestamp"] if following else end
        left = max(start, timestamp)
        right = min(end, next_time, timestamp + 2 * row["interval_seconds"])
        if right > left:
            if row["success"]:
                uptime += right - left
            else:
                downtime += right - left
            if not row["success"]:
                if active_start is not None and left <= active_end + 0.001:
                    active_end = right
                else:
                    if active_start is not None:
                        finish_incident()
                    active_start, active_end = left, right
            elif active_start is not None:
                finish_incident()
                active_start = active_end = None
        if timestamp < start:
            continue
        sample_count += 1
        loss_total += row["loss_percent"]
        bucket_id = min(points - 1, int((timestamp - start) / width))
        bucket = buckets.setdefault(bucket_id, {"count": 0, "up": 0, "latency_total": 0.0, "latency_count": 0, "loss": 0.0})
        bucket["count"] += 1
        bucket["up"] += int(row["success"])
        bucket["loss"] += row["loss_percent"]
        if row["latency_ms"] is not None:
            latency = row["latency_ms"]
            latency_histogram[round(latency)] += 1
            latency_total += latency
            latency_count += 1
            bucket["latency_total"] += latency
            bucket["latency_count"] += 1
            if (
                previous_latency is not None
                and timestamp - previous_timestamp <= 2 * previous_interval
            ):
                jitter_total += abs(latency - previous_latency)
                jitter_count += 1
            previous_latency = latency
        else:
            previous_latency = None
        previous_timestamp = timestamp
        previous_interval = row["interval_seconds"]
    if active_start is not None:
        finish_incident()
    observed = uptime + downtime
    p95_latency = None
    cumulative = 0
    for latency, count in sorted(latency_histogram.items()):
        cumulative += count
        if cumulative >= math.ceil(0.95 * latency_count):
            p95_latency = latency
            break
    return {
        "samples": sample_count,
        "uptime_percent": round(100 * uptime / observed, 3) if observed else None,
        "coverage_percent": round(100 * observed / (end - start), 3),
        "downtime_seconds": round(downtime, 3),
        "unknown_seconds": round(max(0, end - start - observed), 3),
        "incident_count": incident_count,
        "incidents_omitted": max(0, incident_count - len(incidents)),
        "average_downtime_seconds": round(incident_seconds / incident_count, 3) if incident_count else 0,
        "longest_downtime_seconds": round(longest_downtime, 3),
        "average_latency_ms": round(latency_total / latency_count, 3) if latency_count else None,
        "p95_latency_ms": p95_latency,
        "jitter_ms": round(jitter_total / jitter_count, 3) if jitter_count else None,
        "average_loss_percent": round(loss_total / sample_count, 3) if sample_count else None,
        "incidents": incidents,
        "series": [
            {
                "timestamp": start + (bucket_id + 0.5) * width,
                "success_percent": round(100 * bucket["up"] / bucket["count"], 3),
                "latency_ms": round(bucket["latency_total"] / bucket["latency_count"], 3)
                if bucket["latency_count"] else None,
                "loss_percent": round(bucket["loss"] / bucket["count"], 3),
                "samples": bucket["count"],
            }
            for bucket_id, bucket in sorted(buckets.items())
        ],
    }


def build_report(store: Store, targets: list[dict], start: float, end: float, points: int) -> dict:
    return {
        "start": start,
        "end": end,
        "points": points,
        "targets": [
            {"target": target, **summarize(store.report_rows(target["id"], start, end), start, end, points)}
            for target in targets
        ],
    }


def diagnosis(targets: list[dict], latest: dict[int, dict], now: float) -> dict:
    groups = {"local": [], "internet": []}
    for target in targets:
        result = latest.get(target["id"])
        if (
            target["enabled"] and target["scope"] in groups and result
            and now - result["timestamp"] <= 2 * target["interval_seconds"]
        ):
            groups[target["scope"]].append(result["success"])
    local, internet = groups["local"], groups["internet"]
    if local and not all(local):
        code = "local"
        message = "A local target is failing. Investigate the LAN, gateway, or that device first."
    elif local and all(local) and len(internet) >= 2 and not any(internet):
        code = "upstream"
        message = "Local checks pass while multiple internet targets fail. Suspect the WAN/router/ISP path."
    elif internet and not all(internet):
        code = "partial"
        message = "Some internet checks fail. This may be a destination, protocol, DNS, or upstream issue."
    elif local and len(internet) >= 2 and all(internet):
        code = "healthy"
        message = "The monitored local and internet paths are responding."
    else:
        code = "insufficient"
        message = "Add an enabled local gateway target and at least two independent internet targets."
    return {
        "code": code, "message": message,
        "local_observations": len(local), "internet_observations": len(internet),
        "caveat": "This is a hint, not proof. Only the container's path is measured, not your laptop's Wi-Fi.",
    }
