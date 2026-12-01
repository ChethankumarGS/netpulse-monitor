import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from netpulse import cli, graph, monitor, probes

ROOT = Path(__file__).resolve().parent.parent


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class OkHandler(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        self.send_response(200 if self.path == "/ok" else 503)
        self.end_headers()
        self.wfile.write(b"x")

    def log_message(self, *args):
        pass


class Servers(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.http = HTTPServer(("127.0.0.1", 0), OkHandler)
        threading.Thread(target=cls.http.serve_forever, daemon=True).start()
        cls.port = cls.http.server_address[1]

    @classmethod
    def tearDownClass(cls):
        cls.http.shutdown()
        cls.http.server_close()


class ProbeTests(Servers):
    def test_tcp_probe_open_port(self):
        r = probes.tcp_probe("127.0.0.1", self.port, count=3)
        self.assertEqual((r["ok"], r["loss_pct"]), (3, 0.0))
        self.assertGreaterEqual(r["avg_ms"], 0)

    def test_tcp_probe_closed_port_is_full_loss(self):
        r = probes.tcp_probe("127.0.0.1", free_port(), count=2, timeout=0.3)
        self.assertEqual((r["ok"], r["loss_pct"], r["avg_ms"]), (0, 100.0, None))

    def test_http_probe_status(self):
        base = f"http://127.0.0.1:{self.port}"
        self.assertTrue(probes.http_probe(base + "/ok")["up"])
        bad = probes.http_probe(base + "/bad")
        self.assertFalse(bad["up"])
        self.assertEqual(bad["status"], 503)

    def test_http_probe_unreachable(self):
        r = probes.http_probe(f"http://127.0.0.1:{free_port()}/", timeout=0.5)
        self.assertFalse(r["up"])
        self.assertIsNone(r["latency_ms"])

    @unittest.skipUnless(shutil.which("g++"), "g++ not installed")
    def test_native_probe_matches_python_probe(self):
        with tempfile.TemporaryDirectory() as tmp:
            binary = os.path.join(tmp, "netpulse-probe")
            subprocess.run(["g++", "-O2", "-o", binary, str(ROOT / "probe" / "tcp_probe.cpp")], check=True)
            up = probes.native_tcp_probe("127.0.0.1", self.port, 3, 1.0, binary=binary)
            down = probes.native_tcp_probe("127.0.0.1", free_port(), 2, 0.3, binary=binary)
        self.assertEqual((up["ok"], up["loss_pct"]), (3, 0.0))
        self.assertEqual((down["ok"], down["loss_pct"]), (0, 100.0))


SERVICES = {
    "db": {"type": "tcp", "host": "127.0.0.1", "port": 1},
    "cache": {"type": "tcp", "host": "127.0.0.1", "port": 1},
    "api": {"type": "http", "url": "http://x", "depends_on": ["db", "cache"]},
    "web": {"type": "http", "url": "http://x", "depends_on": ["api"]},
    "docs": {"type": "http", "url": "http://x"},
}


class GraphTests(unittest.TestCase):
    def test_root_cause_is_the_deepest_failing_dependency(self):
        up = {"db": False, "cache": True, "api": False, "web": False, "docs": True}
        r = graph.isolate(SERVICES, up)
        self.assertEqual(r["root_causes"], ["db"])
        self.assertEqual(r["impacted"], {"api": ["db"], "web": ["db"]})

    def test_independent_failures_are_both_root_causes(self):
        up = {"db": False, "cache": False, "api": False, "web": True, "docs": False}
        r = graph.isolate(SERVICES, up)
        self.assertEqual(r["root_causes"], ["cache", "db", "docs"])
        self.assertEqual(r["impacted"], {"api": ["cache", "db"]})

    def test_failure_with_healthy_dependencies_is_its_own_root_cause(self):
        up = {"db": True, "cache": True, "api": False, "web": False, "docs": True}
        r = graph.isolate(SERVICES, up)
        self.assertEqual(r["root_causes"], ["api"])
        self.assertEqual(r["impacted"], {"web": ["api"]})

    def test_all_healthy(self):
        r = graph.isolate(SERVICES, {n: True for n in SERVICES})
        self.assertEqual(r, {"root_causes": [], "impacted": {}})

    def test_validate_rejects_unknown_dependency_and_cycles(self):
        with self.assertRaisesRegex(graph.GraphError, "unknown service"):
            graph.validate({"a": {"depends_on": ["zzz"]}})
        with self.assertRaisesRegex(graph.GraphError, "cycle"):
            graph.validate({"a": {"depends_on": ["b"]}, "b": {"depends_on": ["a"]}})


class MonitorTests(Servers):
    def services(self):
        base = f"http://127.0.0.1:{self.port}"
        return {
            "db": {"type": "tcp", "host": "127.0.0.1", "port": free_port(), "count": 1, "timeout": 0.3},
            "api": {"type": "http", "url": base + "/ok", "depends_on": ["db"]},
            "web": {"type": "http", "url": base + "/ok", "depends_on": ["api"]},
        }

    def test_report_names_root_cause_and_availability(self):
        report = monitor.run(self.services())
        self.assertEqual(report["root_causes"], ["db"])
        self.assertEqual(report["availability_pct"], 66.7)
        self.assertEqual({s["name"] for s in report["services"] if s["up"]}, {"api", "web"})

    def test_checks_run_concurrently(self):
        slow = {f"s{i}": {"type": "tcp", "host": "10.255.255.1", "port": 81, "count": 1, "timeout": 0.5} for i in range(6)}
        start = time.perf_counter()
        monitor.run(slow, workers=6)
        self.assertLess(time.perf_counter() - start, 2.0)  # six 0.5 s timeouts in sequence would take 3 s


class CliTests(Servers):
    def test_check_exit_code_and_output(self):
        cfg = {"services": {"db": {"type": "tcp", "host": "127.0.0.1", "port": free_port(), "count": 1, "timeout": 0.3},
                            "api": {"type": "http", "url": f"http://127.0.0.1:{self.port}/ok", "depends_on": ["db"]}}}
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
            json.dump(cfg, f)
        try:
            run = subprocess.run([sys.executable, "-m", "netpulse", "check", f.name], cwd=ROOT, capture_output=True, text=True)
        finally:
            os.unlink(f.name)
        self.assertEqual(run.returncode, 1)
        self.assertIn("root cause: db", run.stdout)

    def test_bad_config_exits_2(self):
        run = subprocess.run([sys.executable, "-m", "netpulse", "check", "/nonexistent.json"], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(run.returncode, 2)

    def test_render_lists_impacted(self):
        text = cli.render({"availability_pct": 50.0, "duration_ms": 1.0, "services": [
            {"name": "a", "up": False, "latency_ms": None, "loss_pct": 100.0}],
            "root_causes": ["a"], "impacted": {"b": ["a"]}})
        self.assertIn("impacted:   b (because of a)", text)


if __name__ == "__main__":
    unittest.main()
