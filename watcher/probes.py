import platform
import re
import socket
import subprocess
import time

import dns.exception
import dns.resolver
import httpx

from watcher.models import Target


def probe_once(target: Target) -> dict:
    started = time.perf_counter()
    details = {}
    success = False
    error = None
    try:
        if target.kind == "icmp":
            windows = platform.system() == "Windows"
            command = (
                ["ping", "-n", "1", "-w", str(int(target.timeout_seconds * 1000)), target.address]
                if windows
                else ["ping", "-n", "-c", "1", "-W", str(target.timeout_seconds), target.address]
            )
            result = subprocess.run(
                command,
                capture_output=True,
                text=True,
                timeout=target.timeout_seconds + 1,
                check=False,
            )
            output = result.stdout + result.stderr
            match = re.search(r"time[=<]\s*([\d.]+)\s*ms", output, re.IGNORECASE)
            # Windows ping can exit zero after an ICMP "destination unreachable".
            success = result.returncode == 0 and match is not None
            details = {"reply_ms": float(match[1]) if match else None}
            if not success:
                error = output.strip()[-500:] or "No ICMP echo reply"
        elif target.kind == "http":
            with httpx.Client(
                timeout=target.timeout_seconds,
                follow_redirects=True,
                max_redirects=5,
                trust_env=False,
                headers={"User-Agent": "isp-watcher/0.1"},
            ) as client:
                with client.stream("GET", target.address) as response:
                    details = {"status_code": response.status_code, "url": str(response.url)}
                    success = response.status_code == target.expected_status
                    if not success:
                        error = f"Expected HTTP {target.expected_status}, got {response.status_code}"
        elif target.kind == "dns":
            resolver = dns.resolver.Resolver(configure=False)
            resolver.nameservers = [target.address]
            resolver.port = target.port or 53
            answer = resolver.resolve(
                target.dns_name,
                target.dns_type,
                lifetime=target.timeout_seconds,
                search=False,
            )
            details = {"answers": [str(item)[:512] for item in answer][:20], "ttl": answer.rrset.ttl}
            success = True
        else:
            with socket.create_connection(
                (target.address, target.port), timeout=target.timeout_seconds
            ):
                success = True
            details = {"port": target.port}
    except (OSError, subprocess.SubprocessError, httpx.HTTPError, dns.exception.DNSException) as exc:
        error = f"{type(exc).__name__}: {exc}"[:500]
    elapsed = round((time.perf_counter() - started) * 1000, 3)
    return {
        "success": success,
        "latency_ms": details.get("reply_ms", elapsed) if success else None,
        "duration_ms": elapsed,
        "error": error,
        "details": details,
    }


def run_check(target: Target) -> dict:
    started = time.perf_counter()
    attempts = [probe_once(target) for _ in range(target.attempts)]
    successful = [item["latency_ms"] for item in attempts if item["success"]]
    return {
        "success": bool(successful),
        "latency_ms": round(sum(successful) / len(successful), 3) if successful else None,
        "loss_percent": round(100 * (len(attempts) - len(successful)) / len(attempts), 2),
        "duration_ms": round((time.perf_counter() - started) * 1000, 3),
        "error": next((item["error"] for item in reversed(attempts) if item["error"]), None),
        "attempts": attempts,
    }
