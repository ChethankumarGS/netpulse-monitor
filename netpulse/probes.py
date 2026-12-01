"""TCP and HTTP probes. Each returns a plain dict so results can go straight to JSON."""
from __future__ import annotations

import json
import shutil
import socket
import statistics
import subprocess
import time
import urllib.error
import urllib.request


def _summary(times: list[float], sent: int) -> dict:
    ok = len(times)
    return {
        "sent": sent,
        "ok": ok,
        "loss_pct": round(100.0 * (sent - ok) / sent, 1),
        "min_ms": round(min(times), 3) if times else None,
        "avg_ms": round(statistics.fmean(times), 3) if times else None,
        "max_ms": round(max(times), 3) if times else None,
    }


def tcp_probe(host: str, port: int, count: int = 3, timeout: float = 1.0) -> dict:
    """Open `count` TCP connections and report latency and loss (connections that failed)."""
    times: list[float] = []
    for _ in range(count):
        start = time.perf_counter()
        try:
            with socket.create_connection((host, port), timeout=timeout):
                times.append((time.perf_counter() - start) * 1000)
        except OSError:
            pass
    return _summary(times, count)


def native_tcp_probe(host: str, port: int, count: int = 3, timeout: float = 1.0, binary: str | None = None) -> dict | None:
    """Run the C++ probe (probe/tcp_probe.cpp) when it is built; None when it is not available."""
    path = binary or shutil.which("netpulse-probe")
    if not path:
        return None
    try:
        out = subprocess.run(
            [path, host, str(port), str(count), str(int(timeout * 1000))],
            capture_output=True, text=True, timeout=count * timeout + 5, check=False,
        )
        return json.loads(out.stdout)
    except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError):
        return None


def http_probe(url: str, timeout: float = 2.0, expect_status: int = 200) -> dict:
    """GET `url` once. `up` is true when the status equals `expect_status`."""
    start = time.perf_counter()
    try:
        with urllib.request.urlopen(url, timeout=timeout) as response:  # noqa: S310 (url comes from the user's own config)
            status = response.status
    except urllib.error.HTTPError as err:
        status = err.code
    except (urllib.error.URLError, OSError) as err:
        return {"up": False, "status": None, "latency_ms": None, "error": str(getattr(err, "reason", err))}
    return {
        "up": status == expect_status,
        "status": status,
        "latency_ms": round((time.perf_counter() - start) * 1000, 3),
        "error": None if status == expect_status else f"status {status}, expected {expect_status}",
    }
