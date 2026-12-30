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
            self.assertIn("RF Scope", body)
            self.assertIn('href="styles.css"', body)
            self.assertNotIn("gstatic.com", body)

        with urllib.request.urlopen(f"{self.base}/styles.css") as resp:
            self.assertEqual(resp.status, 200)
            self.assertIn("text/css", resp.headers.get("Content-Type", ""))

    def test_health_and_serial_endpoints(self) -> None:
        with urllib.request.urlopen(f"{self.base}/api/health") as resp:
            self.assertEqual(resp.status, 200)
            data = json.loads(resp.read().decode("utf-8"))
            self.assertTrue(data["ok"])
            self.assertEqual(data["app"], "RF Scope")
            self.assertIn("rtl_sdr", data["tools"])

        with urllib.request.urlopen(f"{self.base}/api/serial-ports") as resp:
            self.assertEqual(resp.status, 200)
            sdata = json.loads(resp.read().decode("utf-8"))
            self.assertTrue(sdata["ok"])
            self.assertIsInstance(sdata["ports"], list)

    def test_save_file_sanitizes_traversal(self) -> None:
        payload = json.dumps({"filename": "../../evil_test.txt", "content": "hello rf"}).encode("utf-8")
        req = urllib.request.Request(
            f"{self.base}/api/save-file",
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req) as resp:
            self.assertEqual(resp.status, 200)
            data = json.loads(resp.read().decode("utf-8"))
            saved = Path(data["path"]).resolve()
            self.assertEqual(saved.parent, self.cap_dir.resolve())
            self.assertEqual(saved.read_text(encoding="utf-8"), "hello rf")

    def test_static_path_traversal_blocked(self) -> None:
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(f"{self.base}/../rf_scope.py")
        self.assertIn(ctx.exception.code, (403, 404))

    def test_sanitize_filename(self) -> None:
        self.assertEqual(rf_scope.sanitize_filename("a/b/c test?.cu8"), "c_test_.cu8")
        self.assertEqual(rf_scope.sanitize_filename("../../../etc/passwd"), "passwd")


if __name__ == "__main__":
    unittest.main()
