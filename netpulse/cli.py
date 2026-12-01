"""Command line: `python -m netpulse check CONFIG` and `python -m netpulse serve CONFIG`."""
from __future__ import annotations

import argparse
import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import graph, monitor

WEB = Path(__file__).resolve().parent.parent / "web"


def load(path: str) -> dict[str, dict]:
    services = json.loads(Path(path).read_text())["services"]
    graph.validate(services)
    return services


def render(report: dict) -> str:
    lines = [f"availability {report['availability_pct']}%  ({report['duration_ms']} ms for {len(report['services'])} services)"]
    for s in report["services"]:
        latency = "-" if s["latency_ms"] is None else f"{s['latency_ms']} ms"
        lines.append(f"[{'UP  ' if s['up'] else 'DOWN'}] {s['name']:<14} {latency:>10}  loss {s['loss_pct']}%")
    for name in report["root_causes"]:
        lines.append(f"root cause: {name}")
    for name, causes in report["impacted"].items():
        lines.append(f"impacted:   {name} (because of {', '.join(causes)})")
    return "\n".join(lines)


def make_handler(services: dict[str, dict], native: bool):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802 (http.server API)
            if self.path == "/api/report":
                body, kind = json.dumps(monitor.run(services, native=native)).encode(), "application/json"
            elif self.path in ("/", "/index.html"):
                body, kind = (WEB / "index.html").read_bytes(), "text/html; charset=utf-8"
            else:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    return Handler


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="netpulse")
    sub = parser.add_subparsers(dest="cmd", required=True)
    check = sub.add_parser("check", help="probe every service once and print a report")
    serve = sub.add_parser("serve", help="serve the dependency graph dashboard")
    for p in (check, serve):
        p.add_argument("config")
        p.add_argument("--native", action="store_true", help="use the C++ probe when `netpulse-probe` is on PATH")
    check.add_argument("--json", action="store_true")
    serve.add_argument("--port", type=int, default=8088)
    args = parser.parse_args(argv)
    try:
        services = load(args.config)
    except (OSError, KeyError, json.JSONDecodeError, graph.GraphError) as err:
        print(f"netpulse: {err}", file=sys.stderr)
        return 2
    if args.cmd == "serve":
        print(f"dashboard on http://127.0.0.1:{args.port}")
        ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(services, args.native)).serve_forever()
        return 0
    report = monitor.run(services, native=args.native)
    print(json.dumps(report, indent=2) if args.json else render(report))
    return 1 if report["root_causes"] else 0
