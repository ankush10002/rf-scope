import base64
import json
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import rf_scope  # noqa: E402


class TestRFScopeServer(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.cap_dir = Path(self.tmp.name)
        self.server, self.port = rf_scope.create_server(
            host="127.0.0.1",
            port=0,
            web_dir=ROOT / "web",
            captures_dir=self.cap_dir,
        )
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.port}"

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.tmp.cleanup()

    def test_static_index_and_styles(self) -> None:
        with urllib.request.urlopen(f"{self.base}/") as resp:
            self.assertEqual(resp.status, 200)
            body = resp.read().decode("utf-8")
            self.assertIn("Sub-GHz", body)
            self.assertIn('href="styles.css"', body)
            self.assertNotIn("gstatic.com", body)

        with urllib.request.urlopen(f"{self.base}/styles.css") as resp:
            self.assertEqual(resp.status, 200)
            self.assertIn("text/css", resp.headers.get("Content-Type", ""))

    def test_health_serial_and_live_iq(self) -> None:
        with urllib.request.urlopen(f"{self.base}/api/health") as resp:
            self.assertEqual(resp.status, 200)
            data = json.loads(resp.read().decode("utf-8"))
            self.assertTrue(data["ok"])
            self.assertEqual(data["scope"], "Sub-GHz (300-928 MHz)")
            self.assertIn("hackrf_transfer", data["tools"])
            self.assertIn("arduino_cli", data["tools"])

        with urllib.request.urlopen(f"{self.base}/api/live-iq") as resp:
            self.assertEqual(resp.status, 200)
            iq = json.loads(resp.read().decode("utf-8"))
            self.assertTrue(iq["ok"])
            self.assertFalse(iq["running"])

        with urllib.request.urlopen(f"{self.base}/api/serial-ports") as resp:
            self.assertEqual(resp.status, 200)
            sdata = json.loads(resp.read().decode("utf-8"))
            self.assertTrue(sdata["ok"])

    def test_live_start_rejects_out_of_subghz(self) -> None:
        payload = json.dumps({"source": "rtl_sdr", "freq_mhz": 121.5, "sample_rate": 250000}).encode("utf-8")
        req = urllib.request.Request(f"{self.base}/api/live-start", data=payload, headers={"Content-Type": "application/json"}, method="POST")
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(req)
        self.assertEqual(ctx.exception.code, 400)

    def test_save_binary_and_text_sanitized(self) -> None:
        raw = base64.b64encode(b"RIFFdemo").decode("ascii")
        req = urllib.request.Request(
            f"{self.base}/api/save-binary",
            data=json.dumps({"filename": "../../test_iq.wav", "data_b64": raw}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req) as resp:
            self.assertEqual(resp.status, 200)
            data = json.loads(resp.read().decode("utf-8"))
            saved = Path(data["path"]).resolve()
            self.assertEqual(saved.parent, self.cap_dir.resolve())
            self.assertEqual(saved.read_bytes(), b"RIFFdemo")

    def test_static_path_traversal_blocked(self) -> None:
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(f"{self.base}/../rf_scope.py")
        self.assertIn(ctx.exception.code, (403, 404))


if __name__ == "__main__":
    unittest.main()
