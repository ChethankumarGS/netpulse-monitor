"""Run all service checks at once and build one report."""
from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor

from . import graph, probes


def check_service(name: str, spec: dict, native: bool = False) -> dict:
    """Probe one service. `type` is `tcp` (host, port) or `http` (url)."""
    kind = spec.get("type", "tcp")
    if kind == "http":
        result = probes.http_probe(spec["url"], spec.get("timeout", 2.0), spec.get("expect_status", 200))
        return {"name": name, "type": "http", "up": result["up"], "latency_ms": result["latency_ms"],
                "loss_pct": 0.0 if result["status"] is not None else 100.0, "detail": result["error"]}
    if kind != "tcp":
        raise graph.GraphError(f"{name}: unknown type {kind!r}")
    count, timeout = spec.get("count", 3), spec.get("timeout", 1.0)
    result = (probes.native_tcp_probe(spec["host"], spec["port"], count, timeout) if native else None) \
        or probes.tcp_probe(spec["host"], spec["port"], count, timeout)
    return {"name": name, "type": "tcp", "up": result["ok"] > 0, "latency_ms": result["avg_ms"],
            "loss_pct": result["loss_pct"], "detail": None if result["ok"] else "no connection succeeded"}


def run(services: dict[str, dict], workers: int = 8, native: bool = False) -> dict:
    """Check every service concurrently, then isolate root causes from the dependency graph."""
    graph.validate(services)
    started = time.perf_counter()
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {name: pool.submit(check_service, name, spec, native) for name, spec in services.items()}
        results = {name: future.result() for name, future in futures.items()}
    up = {name: r["up"] for name, r in results.items()}
    for name, r in results.items():
        r["depends_on"] = services[name].get("depends_on", [])
    return {
        "checked_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "duration_ms": round((time.perf_counter() - started) * 1000, 1),
        "availability_pct": round(100.0 * sum(up.values()) / len(up), 1) if up else 100.0,
        "services": list(results.values()),
        **graph.isolate(services, up),
    }
