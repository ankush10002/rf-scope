#!/usr/bin/env python3
"""
RF Scope v3.0 — Cross-Platform Sub-GHz Spectrum Analyzer & Hardware Bridge.

Runs offline using Python 3 standard library only (Windows / Linux).
Optional CLI tools on PATH for live RF reception:
  - rtl_sdr          (RTL-SDR Blog V4 / R820T dongles, unsigned 8-bit IQ)
  - hackrf_transfer  (HackRF One, signed 8-bit IQ)
  - rtl_433          (optional protocol decoder reference)
  - arduino-cli      (optional command-line flashing for ESP32 / Arduino Nano)
Optional Python packages:
  - pyserial         (richer USB serial port descriptions)
"""

from __future__ import annotations

import argparse
import base64
import http.server
import json
import mimetypes
import os
import platform
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path
from typing import Optional

__version__ = "3.0.0"


def get_resource_dir() -> Path:
    """Resolve bundled web assets from source tree or PyInstaller _MEIPASS."""
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return base / "web"


def get_captures_dir() -> Path:
    """Resolve writable captures folder next to executable or project root."""
    if getattr(sys, "frozen", False):
        root = Path(sys.executable).resolve().parent
    else:
        root = Path(__file__).resolve().parent
    cap_dir = root / "captures"
    cap_dir.mkdir(parents=True, exist_ok=True)
    return cap_dir


def sanitize_filename(name: str, default: str = "capture.txt") -> str:
    """Strip directories and unsafe characters to prevent path traversal."""
    base = Path(name or default).name
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", base).strip("._")
    return cleaned[:120] if cleaned else default


def detect_serial_ports() -> tuple[list[str], str]:
    """List USB serial ports (COMx on Windows, /dev/ttyUSB* / /dev/ttyACM* on Linux)."""
    try:
        from serial.tools import list_ports  # type: ignore

        ports = [
            f"{p.device} ({p.description})" if p.description else p.device
            for p in list_ports.comports()
        ]
        return ports, ""
    except ImportError:
        if platform.system() == "Linux":
            dev = Path("/dev")
            found = sorted(
                str(p)
                for pat in ("ttyUSB*", "ttyACM*")
                for p in dev.glob(pat)
            )
            return found, "Install pyserial for full USB device descriptions."
        return [], "Install optional 'pyserial' to enumerate COM ports."


class LiveSDRStreamer:
    """Background stdout reader for continuous rtl_sdr / hackrf_transfer IQ streaming."""

    def __init__(self, chunk_samples: int = 4096) -> None:
        self._lock = threading.Lock()
        self._proc: Optional[subprocess.Popen[bytes]] = None
        self._thread: Optional[threading.Thread] = None
        self._running = False
        self._source = ""
        self._format = "cu8"
        self._freq_hz = 433_920_000
        self._sample_rate = 250_000
        self._chunk_bytes = chunk_samples * 2
        self._latest_chunk: bytes = b""
        self._seq = 0
        self._error = ""

    def status(self) -> dict:
        with self._lock:
            return {
                "running": self._running,
                "source": self._source,
                "format": self._format,
                "freq_mhz": round(self._freq_hz / 1_000_000, 6),
                "sample_rate": self._sample_rate,
                "seq": self._seq,
                "error": self._error,
            }

    def latest_frame(self) -> dict:
        with self._lock:
            payload = base64.b64encode(self._latest_chunk).decode("ascii") if self._latest_chunk else ""
            return {
                "running": self._running,
                "source": self._source,
                "format": self._format,
                "freq_mhz": round(self._freq_hz / 1_000_000, 6),
                "sample_rate": self._sample_rate,
                "seq": self._seq,
                "iq_b64": payload,
                "error": self._error,
            }

    def start(self, source: str, freq_mhz: float, sample_rate: int, gain: float = 0.0) -> tuple[bool, str]:
        self.stop()
        if not (300.0 <= freq_mhz <= 928.0):
            return False, "Sub-GHz live tuner range is 300.0 to 928.0 MHz."
        if source == "rtl_sdr":
            exe = shutil.which("rtl_sdr")
            if not exe:
                return False, "rtl_sdr CLI not found on PATH."
            if not (225_000 <= sample_rate <= 2_400_000):
                return False, "RTL-SDR sample rate must be between 225000 and 2400000 Hz."
            cmd = [exe, "-f", str(int(freq_mhz * 1_000_000)), "-s", str(sample_rate)]
            if gain > 0:
                cmd += ["-g", f"{gain:.1f}"]
            cmd.append("-")
            fmt = "cu8"
        elif source == "hackrf":
            exe = shutil.which("hackrf_transfer")
            if not exe:
                return False, "hackrf_transfer CLI not found on PATH."
            hr_rate = max(2_000_000, min(20_000_000, sample_rate))
            cmd = [exe, "-f", str(int(freq_mhz * 1_000_000)), "-s", str(hr_rate), "-r", "-"]
            if gain > 0:
                cmd += ["-l", str(int(min(40, gain))), "-g", "20"]
            sample_rate = hr_rate
            fmt = "cs8"
        else:
            return False, f"Unsupported live source '{source}'."

        try:
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                bufsize=self._chunk_bytes,
            )
        except OSError as exc:
            return False, str(exc)

        with self._lock:
            self._proc = proc
            self._running = True
            self._source = source
            self._format = fmt
            self._freq_hz = int(freq_mhz * 1_000_000)
            self._sample_rate = sample_rate
            self._latest_chunk = b""
            self._seq = 0
            self._error = ""

        self._thread = threading.Thread(target=self._reader_loop, args=(proc,), daemon=True)
        self._thread.start()
        return True, "started"

    def _reader_loop(self, proc: subprocess.Popen[bytes]) -> None:
        stdout = proc.stdout
        if stdout is None:
            return
        try:
            while True:
                data = stdout.read(self._chunk_bytes)
                if not data:
                    break
                with self._lock:
                    if self._proc is not proc:
                        break
                    self._latest_chunk = data
                    self._seq += 1
        except OSError:
            pass
        finally:
            err_msg = ""
            if proc.stderr is not None:
                try:
                    raw_err = proc.stderr.read().decode("utf-8", errors="replace").strip()
                    err_msg = raw_err[-300:] if raw_err else ""
                except OSError:
                    pass
            with self._lock:
                if self._proc is proc:
                    self._running = False
                    if proc.poll() not in (0, None) and err_msg:
                        self._error = err_msg

    def stop(self) -> None:
        with self._lock:
            proc = self._proc
            self._proc = None
            self._running = False
        if proc is not None:
            try:
                proc.terminate()
                proc.wait(timeout=1.5)
            except (OSError, subprocess.TimeoutExpired):
                try:
                    proc.kill()
                except OSError:
                    pass


def find_free_port(host: str, preferred: int) -> int:
    """Bind preferred port if free, otherwise let OS choose an ephemeral port."""
    for candidate in (preferred, 0):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                s.bind((host, candidate))
                return int(s.getsockname()[1])
        except OSError:
            continue
    return 8765


def launch_app_window(url: str) -> None:
    """Open RF Scope in a dedicated Chromium/Edge app window or default browser."""
    candidates: list[str] = []
    if platform.system() == "Windows":
        for name in ("msedge", "chrome", "brave"):
            found = shutil.which(name)
            if found:
                candidates.append(found)
        for env_key in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
            base = os.environ.get(env_key, "")
            if not base:
                continue
            for rel in (
                r"Microsoft\Edge\Application\msedge.exe",
                r"Google\Chrome\Application\chrome.exe",
                r"BraveSoftware\Brave-Browser\Application\brave.exe",
            ):
                p = Path(base) / rel
                if p.exists():
                    candidates.append(str(p))
    else:
        for name in (
            "google-chrome",
            "chromium",
            "chromium-browser",
            "microsoft-edge",
            "brave-browser",
        ):
            found = shutil.which(name)
            if found:
                candidates.append(found)

    for exe in candidates:
        try:
            subprocess.Popen(
                [exe, f"--app={url}", "--window-size=1420,900"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return
        except OSError:
            continue

    webbrowser.open(url)


def make_handler(web_dir: Path, captures_dir: Path, streamer: LiveSDRStreamer):
    """Create HTTP handler class bound to web assets, captures dir, and live SDR streamer."""

    class RFScopeHandler(http.server.BaseHTTPRequestHandler):
        server_version = f"RFScope/{__version__}"

        def log_message(self, fmt: str, *args) -> None:
            if args and str(args[1]).startswith(("4", "5")):
                sys.stderr.write(f"[RF Scope] {fmt % args}\n")

        def _send_json(self, status: int, payload: dict) -> None:
            raw = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(raw)

        def _read_json(self) -> Optional[dict]:
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if length <= 0 or length > 25 * 1024 * 1024:
                    return None
                return json.loads(self.rfile.read(length).decode("utf-8"))
            except (ValueError, json.JSONDecodeError):
                return None

        def do_GET(self) -> None:
            route = self.path.split("?", 1)[0]

            if route == "/api/health":
                self._send_json(
                    200,
                    {
                        "ok": True,
                        "app": "RF Scope",
                        "scope": "Sub-GHz (300-928 MHz)",
                        "version": __version__,
                        "platform": f"{platform.system()} {platform.release()}",
                        "python": platform.python_version(),
                        "captures_dir": str(captures_dir),
                        "tools": {
                            "rtl_sdr": shutil.which("rtl_sdr") is not None,
                            "hackrf_transfer": shutil.which("hackrf_transfer") is not None,
                            "rtl_433": shutil.which("rtl_433") is not None,
                            "arduino_cli": shutil.which("arduino-cli") is not None,
                        },
                        "live": streamer.status(),
                    },
                )
                return

            if route == "/api/serial-ports":
                ports, note = detect_serial_ports()
                self._send_json(200, {"ok": True, "ports": ports, "note": note})
                return

            if route == "/api/live-iq":
                self._send_json(200, {"ok": True, **streamer.latest_frame()})
                return

            if route == "/api/captures":
                files = sorted(
                    (
                        {"name": p.name, "size": p.stat().st_size}
                        for p in captures_dir.iterdir()
                        if p.is_file() and p.name != ".gitkeep"
                    ),
                    key=lambda x: x["name"],
                    reverse=True,
                )
                self._send_json(200, {"ok": True, "files": files[:50]})
                return

            # Static web files (strictly confined inside web_dir)
            rel = "index.html" if route in ("/", "") else route.lstrip("/")
            target = (web_dir / rel).resolve()
            try:
                target.relative_to(web_dir.resolve())
            except ValueError:
                self._send_json(403, {"ok": False, "error": "Forbidden"})
                return

            if not target.exists() or not target.is_file():
                self._send_json(404, {"ok": False, "error": "Not found"})
                return

            mime, _ = mimetypes.guess_type(str(target))
            if target.suffix == ".css":
                mime = "text/css; charset=utf-8"
            elif target.suffix == ".html":
                mime = "text/html; charset=utf-8"
            elif target.suffix == ".js":
                mime = "application/javascript; charset=utf-8"
            data = target.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", mime or "application/octet-stream")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_POST(self) -> None:
            route = self.path.split("?", 1)[0]
            body = self._read_json()
            if body is None:
                self._send_json(400, {"ok": False, "error": "Invalid JSON body"})
                return

            if route == "/api/live-start":
                try:
                    source = str(body.get("source", "rtl_sdr"))
                    freq_mhz = float(body.get("freq_mhz", 433.92))
                    rate = int(body.get("sample_rate", 250000))
                    gain = float(body.get("gain", 0.0))
                except (TypeError, ValueError):
                    self._send_json(400, {"ok": False, "error": "Invalid numeric parameters"})
                    return
                ok, msg = streamer.start(source, freq_mhz, rate, gain)
                if not ok:
                    self._send_json(400 if "range" in msg or "rate" in msg or "Unsupported" in msg else 501, {"ok": False, "error": msg})
                    return
                self._send_json(200, {"ok": True, **streamer.status()})
                return

            if route == "/api/live-stop":
                streamer.stop()
                self._send_json(200, {"ok": True, **streamer.status()})
                return

            if route == "/api/save-file":
                fname = sanitize_filename(str(body.get("filename", "rf_report.txt")))
                content = str(body.get("content", ""))
                out = captures_dir / fname
                out.write_text(content, encoding="utf-8")
                self._send_json(200, {"ok": True, "path": str(out), "filename": fname})
                return

            if route == "/api/save-binary":
                fname = sanitize_filename(str(body.get("filename", "capture.wav")))
                b64 = str(body.get("data_b64", ""))
                try:
                    raw = base64.b64decode(b64, validate=True)
                except ValueError:
                    self._send_json(400, {"ok": False, "error": "Invalid base64 payload"})
                    return
                out = captures_dir / fname
                out.write_bytes(raw)
                self._send_json(200, {"ok": True, "path": str(out), "filename": fname, "bytes": len(raw)})
                return

            if route == "/api/capture-rtlsdr":
                rtl_bin = shutil.which("rtl_sdr")
                if not rtl_bin:
                    self._send_json(
                        501,
                        {
                            "ok": False,
                            "error": "rtl_sdr CLI not found. Install RTL-SDR drivers (Linux: apt install rtl-sdr, Windows: librtlsdr).",
                        },
                    )
                    return

                try:
                    freq_mhz = float(body.get("freq_mhz", 433.92))
                    rate = int(body.get("sample_rate", 250000))
                    sec = float(body.get("duration_sec", 0.5))
                except (TypeError, ValueError):
                    self._send_json(400, {"ok": False, "error": "Invalid numeric parameters"})
                    return

                if not (300.0 <= freq_mhz <= 928.0):
                    self._send_json(400, {"ok": False, "error": "Sub-GHz capture range is 300.0 to 928.0 MHz"})
                    return
                if not (225000 <= rate <= 2400000):
                    self._send_json(400, {"ok": False, "error": "sample_rate must be 225000-2400000 Hz"})
                    return
                sec = max(0.2, min(5.0, sec))

                n_samples = int(rate * sec)
                fname = sanitize_filename(
                    f"rtlsdr_{freq_mhz:.3f}MHz_{int(rate // 1000)}kSps_{int(time.time())}.cu8"
                )
                out_path = captures_dir / fname
                cmd = [
                    rtl_bin,
                    "-f", str(int(freq_mhz * 1_000_000)),
                    "-s", str(rate),
                    "-n", str(n_samples),
                    str(out_path),
                ]
                try:
                    proc = subprocess.run(
                        cmd,
                        capture_output=True,
                        text=True,
                        timeout=max(10.0, sec + 8.0),
                        check=False,
                    )
                except subprocess.TimeoutExpired:
                    self._send_json(504, {"ok": False, "error": "rtl_sdr capture timed out"})
                    return

                if proc.returncode != 0 or not out_path.exists():
                    err = (proc.stderr or proc.stdout or "rtl_sdr returned non-zero exit status").strip()
                    self._send_json(500, {"ok": False, "error": err[:300]})
                    return

                raw = out_path.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Length", str(len(raw)))
                self.send_header("X-Capture-Filename", fname)
                self.end_headers()
                self.wfile.write(raw)
                return

            self._send_json(404, {"ok": False, "error": "Unknown API endpoint"})

    return RFScopeHandler


def create_server(
    host: str = "127.0.0.1",
    port: int = 8765,
    web_dir: Optional[Path] = None,
    captures_dir: Optional[Path] = None,
) -> tuple[http.server.ThreadingHTTPServer, int]:
    w_dir = web_dir or get_resource_dir()
    c_dir = captures_dir or get_captures_dir()
    if not (w_dir / "index.html").exists():
        raise FileNotFoundError(f"Web UI not found at {w_dir / 'index.html'}")
    actual_port = find_free_port(host, port)
    streamer = LiveSDRStreamer()
    httpd = http.server.ThreadingHTTPServer((host, actual_port), make_handler(w_dir, c_dir, streamer))
    httpd._rf_streamer = streamer  # type: ignore[attr-defined]
    orig_close = httpd.server_close

    def _close_with_stream() -> None:
        streamer.stop()
        orig_close()

    httpd.server_close = _close_with_stream  # type: ignore[method-assign]
    return httpd, int(httpd.server_address[1])


def main() -> int:
    parser = argparse.ArgumentParser(description="RF Scope — Sub-GHz Spectrum Analyzer & Hardware Bridge")
    parser.add_argument("--host", default="127.0.0.1", help="Bind address (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8765, help="Preferred port (default: 8765)")
    parser.add_argument("--no-browser", action="store_true", help="Do not open browser window automatically")
    parser.add_argument("--version", action="version", version=f"RF Scope {__version__}")
    args = parser.parse_args()

    httpd, actual_port = create_server(host=args.host, port=args.port)
    url = f"http://{args.host}:{actual_port}/"
    print(f"RF Scope v{__version__} (Sub-GHz) running at {url}")
    print(f"Platform : {platform.system()} {platform.release()} (Python {platform.python_version()})")
    print(f"Captures : {get_captures_dir()}")
    print(f"RTL-SDR  : {'available' if shutil.which('rtl_sdr') else 'not found'}")
    print(f"HackRF   : {'available' if shutil.which('hackrf_transfer') else 'not found'}")
    print("Press Ctrl+C to stop.")

    if not args.no_browser:
        threading.Timer(0.35, lambda: launch_app_window(url)).start()

    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down RF Scope...")
    finally:
        httpd.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
