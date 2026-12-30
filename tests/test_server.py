import base64
import json
import os
import stat
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import rf_scope  # noqa: E402


def _make_mock_exe(directory: Path, name: str, py_body: str) -> Path:
    script = directory / f"{name}_impl.py"
    script.write_text(py_body, encoding="utf-8")
    if os.name == "nt":
        wrapper = directory / f"{name}.cmd"
        wrapper.write_text(f'@echo off\r\n"{sys.executable}" "{script}" %*\r\n', encoding="utf-8")
        return wrapper
    wrapper = directory / name
    wrapper.write_text(f'#!{sys.executable}\n{py_body}', encoding="utf-8")
    wrapper.chmod(wrapper.stat().st_mode | stat.S_IXUSR)
    return wrapper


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

    def _post_json(self, route: str, payload: dict) -> tuple[int, dict]:
        req = urllib.request.Request(
            f"{self.base}{route}",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as err:
            return err.code, json.loads(err.read().decode("utf-8"))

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

        with urllib.request.urlopen(f"{self.base}/sdr_bridge.py") as resp:
            self.assertEqual(resp.status, 200)
            self.assertIn("--source", resp.read().decode("utf-8"))

    def test_health_serial_probe_and_live_iq(self) -> None:
        with urllib.request.urlopen(f"{self.base}/api/health") as resp:
            self.assertEqual(resp.status, 200)
            data = json.loads(resp.read().decode("utf-8"))
            self.assertTrue(data["ok"])
            self.assertEqual(data["scope"], "Sub-GHz (300-928 MHz)")
            self.assertIn("hackrf_transfer", data["tools"])
            self.assertIn("hackrf_transfer", data["tool_paths"])
            self.assertIn("arduino_cli", data["tools"])

        with urllib.request.urlopen(f"{self.base}/api/probe-sdr") as resp:
            self.assertEqual(resp.status, 200)
            pdata = json.loads(resp.read().decode("utf-8"))
            self.assertTrue(pdata["ok"])
            self.assertIn("hackrf", pdata["devices"])
            self.assertIn("rtl_sdr", pdata["devices"])

        with urllib.request.urlopen(f"{self.base}/api/live-iq") as resp:
            self.assertEqual(resp.status, 200)
            iq = json.loads(resp.read().decode("utf-8"))
            self.assertTrue(iq["ok"])
            self.assertFalse(iq["running"])

        with urllib.request.urlopen(f"{self.base}/api/serial-ports") as resp:
            self.assertEqual(resp.status, 200)
            sdata = json.loads(resp.read().decode("utf-8"))
            self.assertTrue(sdata["ok"])

    def test_hackrf_helpers_and_diagnostics(self) -> None:
        self.assertEqual(rf_scope.quantize_hackrf_gains(gain=0), (16, 20, 0))
        self.assertEqual(rf_scope.quantize_hackrf_gains(gain=19), (16, 20, 0))
        self.assertEqual(rf_scope.quantize_hackrf_gains(gain=29, vga_gain=33, amp_enable=True), (32, 32, 1))
        self.assertEqual(rf_scope.quantize_hackrf_gains(gain=99, vga_gain=99), (40, 62, 0))
        self.assertEqual(rf_scope.normalize_hackrf_rate(250_000), 2_000_000)
        self.assertEqual(rf_scope.normalize_hackrf_rate(3_800_000), 4_000_000)
        self.assertEqual(rf_scope.normalize_hackrf_rate(25_000_000), 20_000_000)
        self.assertIn("WinUSB" if os.name == "nt" else "plugdev", rf_scope.diagnose_sdr_error("hackrf", "LIBUSB_ERROR_ACCESS"))
        self.assertIn("hackrf_transfer" if os.name == "nt" else "hackrf", rf_scope.diagnose_sdr_error("hackrf", "hackrf_transfer CLI not found"))

    def test_live_start_rejects_out_of_subghz(self) -> None:
        code, data = self._post_json("/api/live-start", {"source": "rtl_sdr", "freq_mhz": 121.5, "sample_rate": 250000})
        self.assertEqual(code, 400)
        self.assertFalse(data["ok"])

    def test_mock_hackrf_streaming_cs8_and_gain_args(self) -> None:
        args_file = self.cap_dir / "hackrf_args.json"
        mock_code = f"""
import json, math, sys, time
open({str(args_file)!r}, "w").write(json.dumps(sys.argv[1:]))
buf = bytearray()
for i in range(4096):
    buf.append(int(80 * math.cos(2 * math.pi * i / 32)) & 0xFF)
    buf.append(int(80 * math.sin(2 * math.pi * i / 32)) & 0xFF)
data = bytes(buf)
# Write an odd-byte initial slice to verify alignment carry-over.
sys.stdout.buffer.write(data[:1001])
sys.stdout.buffer.flush()
sys.stdout.buffer.write(data[1001:])
sys.stdout.buffer.flush()
while True:
    sys.stdout.buffer.write(data)
    sys.stdout.buffer.flush()
    time.sleep(0.03)
"""
        mock_bin = _make_mock_exe(self.cap_dir, "hackrf_transfer", mock_code)
        code, start_res = self._post_json(
            "/api/live-start",
            {
                "source": "hackrf",
                "freq_mhz": 433.92,
                "sample_rate": 250000,
                "gain": 25,
                "vga_gain": 31,
                "amp_enable": True,
                "custom_bin": str(mock_bin),
            },
        )
        try:
            self.assertEqual(code, 200, start_res)
            self.assertTrue(start_res["ok"])
            self.assertEqual(start_res["format"], "cs8")
            self.assertEqual(start_res["sample_rate"], 2_000_000)

            deadline = time.monotonic() + 2.0
            iq = {}
            while time.monotonic() < deadline:
                with urllib.request.urlopen(f"{self.base}/api/live-iq") as resp:
                    iq = json.loads(resp.read().decode("utf-8"))
                if iq.get("seq", 0) >= 1 and iq.get("iq_b64"):
                    break
                time.sleep(0.05)

            self.assertTrue(iq["running"])
            self.assertEqual(iq["format"], "cs8")
            raw = base64.b64decode(iq["iq_b64"])
            self.assertEqual(len(raw) % 2, 0)
            self.assertGreaterEqual(len(raw), 4096)

            argv = json.loads(args_file.read_text(encoding="utf-8"))
            self.assertIn("-l", argv)
            self.assertEqual(argv[argv.index("-l") + 1], "24")
            self.assertEqual(argv[argv.index("-g") + 1], "32")
            self.assertEqual(argv[argv.index("-a") + 1], "1")
            self.assertEqual(argv[argv.index("-s") + 1], "2000000")
            self.assertEqual(argv[argv.index("-r") + 1], "-")
        finally:
            self._post_json("/api/live-stop", {})

    def test_mock_rtlsdr_streaming_cu8(self) -> None:
        mock_code = """
import math, sys, time
buf = bytearray()
for i in range(4096):
    buf.append(max(0, min(255, int(127.5 + 80 * math.cos(2 * math.pi * i / 16)))))
    buf.append(max(0, min(255, int(127.5 + 80 * math.sin(2 * math.pi * i / 16)))))
data = bytes(buf)
while True:
    sys.stdout.buffer.write(data)
    sys.stdout.buffer.flush()
    time.sleep(0.03)
"""
        mock_bin = _make_mock_exe(self.cap_dir, "rtl_sdr", mock_code)
        code, start_res = self._post_json(
            "/api/live-start",
            {
                "source": "rtl_sdr",
                "freq_mhz": 433.92,
                "sample_rate": 250000,
                "gain": 0,
                "custom_bin": str(mock_bin),
            },
        )
        try:
            self.assertEqual(code, 200, start_res)
            self.assertEqual(start_res["format"], "cu8")

            deadline = time.monotonic() + 2.0
            iq = {}
            while time.monotonic() < deadline:
                with urllib.request.urlopen(f"{self.base}/api/live-iq") as resp:
                    iq = json.loads(resp.read().decode("utf-8"))
                if iq.get("seq", 0) >= 1 and iq.get("iq_b64"):
                    break
                time.sleep(0.05)

            self.assertTrue(iq["running"])
            raw = base64.b64decode(iq["iq_b64"])
            self.assertEqual(len(raw) % 2, 0)
            self.assertGreaterEqual(len(raw), 4096)
        finally:
            self._post_json("/api/live-stop", {})

    def test_mock_immediate_failure_surfaces_stderr_and_hint(self) -> None:
        mock_code = """
import sys
sys.stderr.write("hackrf_open() failed: HACKRF_ERROR_NOT_FOUND (-5)\\n")
sys.stderr.flush()
raise SystemExit(1)
"""
        mock_bin = _make_mock_exe(self.cap_dir, "hackrf_transfer_fail", mock_code)
        code, res = self._post_json(
            "/api/live-start",
            {
                "source": "hackrf",
                "freq_mhz": 433.92,
                "sample_rate": 2_000_000,
                "custom_bin": str(mock_bin),
            },
        )
        self.assertEqual(code, 500)
        self.assertFalse(res["ok"])
        self.assertIn("HACKRF_ERROR_NOT_FOUND", res["error"])
        self.assertTrue(len(res["hint"]) > 10)

    def test_probe_with_mock_hackrf_info(self) -> None:
        info_code = """
import sys
sys.stdout.write("hackrf_info version: git-test\\nFound HackRF\\nSerial number: 00000000000000001234\\nFirmware Version: 2024.02.1\\n")
"""
        xfer_code = "import time\ntime.sleep(1)\n"
        _make_mock_exe(self.cap_dir, "hackrf_info", info_code)
        xfer = _make_mock_exe(self.cap_dir, "hackrf_transfer", xfer_code)
        code, res = self._post_json("/api/probe-sdr", {"hackrf_bin": str(xfer)})
        self.assertEqual(code, 200)
        self.assertTrue(res["devices"]["hackrf"]["cli_found"])
        self.assertTrue(res["devices"]["hackrf"]["device_detected"])
        self.assertIn("2024.02.1", res["devices"]["hackrf"]["detail"])

    def test_save_binary_and_text_sanitized(self) -> None:
        raw = base64.b64encode(b"RIFFdemo").decode("ascii")
        code, data = self._post_json("/api/save-binary", {"filename": "../../test_iq.wav", "data_b64": raw})
        self.assertEqual(code, 200)
        saved = Path(data["path"]).resolve()
        self.assertEqual(saved.parent, self.cap_dir.resolve())
        self.assertEqual(saved.read_bytes(), b"RIFFdemo")

    def test_static_path_traversal_blocked(self) -> None:
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(f"{self.base}/../rf_scope.py")
        self.assertIn(ctx.exception.code, (403, 404))


if __name__ == "__main__":
    unittest.main()
