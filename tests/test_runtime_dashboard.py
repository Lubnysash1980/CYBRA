"""Read-only runtime smoke test; no financial or external calls."""
import os
import pathlib
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
import urllib.error
import json

ROOT = pathlib.Path(__file__).resolve().parents[1]

class DashboardSmoke(unittest.TestCase):
    def test_dashboard(self):
        with tempfile.TemporaryDirectory() as root:
            with socket.socket() as sock:
                sock.bind(("127.0.0.1", 0))
                port = sock.getsockname()[1]
            env = dict(os.environ, CYBRA_ROOT=root, CYBRA_WEB_PORT=str(port))
            proc = subprocess.Popen([sys.executable, str(ROOT / "bin/cybra_web_server.py")], env=env,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            base = f"http://127.0.0.1:{port}"
            try:
                for _ in range(50):
                    try:
                        with urllib.request.urlopen(base + "/healthz", timeout=0.2) as res:
                            self.assertEqual(res.read(), b"OK\n")
                        break
                    except OSError:
                        time.sleep(0.1)
                else:
                    self.fail("dashboard failed to start")
                with urllib.request.urlopen(base + "/status", timeout=2) as res:
                    self.assertEqual(json.load(res)["modules"], 0)
                    self.assertIsNone(res.headers.get("Access-Control-Allow-Origin"))
                with urllib.request.urlopen(base + "/metrics", timeout=2) as res:
                    self.assertIn(b"cybra_modules_total 0", res.read())
                with urllib.request.urlopen(base + "/", timeout=2) as res:
                    self.assertEqual(res.status, 200)
                with self.assertRaises(urllib.error.HTTPError) as err:
                    urllib.request.urlopen(base + "/log/test.log", timeout=2)
                self.assertEqual(err.exception.code, 403)
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()

if __name__ == "__main__":
    unittest.main()
