# NetPulse Monitor: Multi-Service Health, Latency and Topology Explorer

Checks a set of services at the same time (TCP connect and HTTP), reports latency, packet/connection loss and
availability, and uses a service dependency graph to say which failures are the root cause and which services are
only impacted by them. A small web page draws the graph.

## What is in the repo

| Piece | What it does |
| --- | --- |
| `netpulse/probes.py` | TCP probe (several connects, latency and loss) and HTTP probe (status and latency) |
| `netpulse/monitor.py` | Runs all service checks concurrently in a thread pool and builds one report |
| `netpulse/graph.py` | Validates the dependency graph (unknown names, cycles) and isolates root causes |
| `netpulse/cli.py` | `check` prints a report (exit 1 when something is a root cause); `serve` runs the dashboard |
| `probe/tcp_probe.cpp` | Optional C++ TCP connect probe (`--native` uses it when `netpulse-probe` is on PATH) |
| `web/index.html` | Dependency graph page in plain JavaScript and SVG, refreshes every 5 s |
| `tests/` | 15 unit tests against local sockets and a local HTTP server |

## How root-cause isolation works

A failing service is a **root cause** when none of the services it depends on is failing. A failing service with a
failing dependency is **impacted**, and the report names the root causes behind it. So when `postgres` is down and
`api` and `web` fail because of it, you see one root cause and two impacted services, not three equal alarms.

## Use it

```
g++ -O2 -o netpulse-probe probe/tcp_probe.cpp      # optional
python -m netpulse check examples/services.json
python -m netpulse serve examples/services.json --port 8088
python -m unittest discover -s tests -v
```

Config (`examples/services.json`): each service has `type` (`tcp` with `host` and `port`, or `http` with `url`),
optional `depends_on`, `timeout`, `count` (TCP) and `expect_status` (HTTP).

Example output with the database down:

```
availability 75.0%  (5.3 ms for 4 services)
[DOWN] db                      -  loss 100.0%
[UP  ] cache            0.835 ms  loss 0.0%
[UP  ] api              2.334 ms  loss 0.0%
[UP  ] web              2.123 ms  loss 0.0%
root cause: db
```

## Limits

- It checks the services in the config from one machine. It does not run agents on several nodes.
- "Packet loss" here means failed TCP connections out of the connects tried. It is not ICMP loss.
- The dashboard is plain JavaScript, not React, and nothing is stored: there is no database and no history.
- The repo does not measure how much fault-isolation time it saves, and makes no such claim.
- The dashboard page was syntax-checked but not opened in a browser in testing.
