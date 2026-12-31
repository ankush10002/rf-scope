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
import math
import mimetypes
import os
import platform
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import webbrowser
from collections import deque
from pathlib import Path
from typing import Optional
from urllib.parse import parse_qs

__version__ = "4.0.0"

HACKRF_RATES = (2_000_000, 4_000_000, 8_000_000, 10_000_000, 12_500_000, 16_000_000, 20_000_000)

# Standard low-power Sub-GHz ISM bench bands allowed for synthetic test TX.
ISM_TX_BANDS = (
    ("433 MHz ISM (EU / India SRD)", 433.050, 434.790),
    ("865 MHz ISM (India)", 865.000, 867.000),
    ("868 MHz ISM (EU)", 868.000, 868.600),
    ("915 MHz ISM (US / AU)", 902.000, 928.000),
)

_ENV_BIN_MAP = {
    "rtl_sdr": "RTL_SDR_BIN",
    "rtl_test": "RTL_TEST_BIN",
    "hackrf_transfer": "HACKRF_BIN",
    "hackrf_info": "HACKRF_INFO_BIN",
    "rtl_433": "RTL_433_BIN",
    "arduino-cli": "ARDUINO_CLI_BIN",
}


def get_ism_tx_band(freq_mhz: float) -> Optional[str]:
    """Return band label if freq_mhz lies inside an authorized low-power ISM TX band."""
    for label, lo, hi in ISM_TX_BANDS:
        if lo <= freq_mhz <= hi:
            return label
    return None


def synthesize_ism_test_cs8(
    mode: str,
    pattern_hex: str,
    pulse_us: int = 350,
    dev_hz: int = 15_000,
    repeats: int = 1,
    sample_rate: int = 2_000_000,
) -> tuple[bytes, dict]:
    """Generate a bounded synthetic cs8 baseband test waveform (never replays captured IQ)."""
    mode_norm = mode.strip().lower()
    if mode_norm not in ("cw", "ook", "2fsk"):
        raise ValueError("Unsupported test TX mode. Use cw, ook, or 2fsk.")

    clean_hex = pattern_hex.strip().upper()
    if not re.fullmatch(r"[0-9A-F]{2,16}", clean_hex):
        raise ValueError("Test pattern hex must be 2 to 16 hexadecimal characters (0-9, A-F).")
    if len(clean_hex) % 2 != 0:
        clean_hex = "0" + clean_hex

    sr = 2_000_000 if sample_rate != 2_000_000 else sample_rate
    pulse_us = max(200, min(5000, int(pulse_us)))
    dev_hz = max(2000, min(50_000, int(dev_hz)))
    repeats = max(1, min(3, int(repeats)))
    max_samples = 1_000_000  # hard cap: 0.50 s max duration at 2 MS/s

    out = bytearray()
    amp = 96.0  # conservative headroom below full-scale int8 (127)

    if mode_norm == "cw":
        # Quiet 10 ms lead-in, bounded 80 ms CW tone at +10 kHz offset, 10 ms tail.
        lead_s = int(sr * 0.01)
        tone_s = min(int(sr * 0.08 * repeats), max_samples - 2 * lead_s)
        out.extend(b"\x00\x00" * lead_s)
        phase = 0.0
        dphi = 2.0 * math.pi * 10_000.0 / sr
        for _ in range(tone_s):
            out.append(int(round(amp * math.cos(phase))) & 0xFF)
            out.append(int(round(amp * math.sin(phase))) & 0xFF)
            phase += dphi
        out.extend(b"\x00\x00" * lead_s)
    else:
        bits = "".join(f"{int(ch, 16):04b}" for ch in clean_hex)
        # Preamble (8 alternating bits) + sync gap + payload bits
        frame_bits = "10101010" + bits
        spb = max(100, int(sr * (pulse_us / 1_000_000.0)))
        gap = max(2000, spb * 6)
        phase = 0.0

        def _append_silence(n: int) -> None:
            rem = max(0, min(n, max_samples - (len(out) >> 1)))
            if rem:
                out.extend(b"\x00\x00" * rem)

        def _append_tone(n: int, freq_off_hz: float) -> None:
            nonlocal phase
            rem = max(0, min(n, max_samples - (len(out) >> 1)))
            dphi = 2.0 * math.pi * freq_off_hz / sr
            for _ in range(rem):
                out.append(int(round(amp * math.cos(phase))) & 0xFF)
                out.append(int(round(amp * math.sin(phase))) & 0xFF)
                phase += dphi

        _append_silence(int(sr * 0.005))
        for _ in range(repeats):
            if mode_norm == "ook":
                for b in frame_bits:
                    if b == "1":
                        _append_tone(spb * 3, 5000.0)
                        _append_silence(spb)
                    else:
                        _append_tone(spb, 5000.0)
                        _append_silence(spb * 3)
                    if (len(out) >> 1) >= max_samples:
                        break
            else:  # 2fsk
                for b in frame_bits:
                    _append_tone(spb * 2, float(dev_hz) if b == "1" else -float(dev_hz))
                    if (len(out) >> 1) >= max_samples:
                        break
            _append_silence(gap)
            if (len(out) >> 1) >= max_samples:
                break

    samples = len(out) >> 1
    meta = {
        "mode": mode_norm,
        "pattern_hex": clean_hex,
        "sample_rate": sr,
        "samples": samples,
        "duration_ms": round(samples * 1000.0 / sr, 1),
        "repeats": repeats,
    }
    return bytes(out), meta


def get_resource_dir() -> Path:
    """Resolve bundled web assets from source tree or PyInstaller _MEIPASS."""
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return base / "web"


def get_app_root() -> Path:
    """Resolve writable app root next to executable (frozen) or script file."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def get_captures_dir() -> Path:
    """Resolve writable captures folder next to executable or project root."""
    cap_dir = get_app_root() / "captures"
    cap_dir.mkdir(parents=True, exist_ok=True)
    return cap_dir


def sanitize_filename(name: str, default: str = "capture.txt") -> str:
    """Strip directories and unsafe characters to prevent path traversal."""
    base = Path(name or default).name
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", base).strip("._")
    return cleaned[:120] if cleaned else default


def _windows_subprocess_flags() -> int:
    if platform.system() == "Windows":
        return int(getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return 0


def _is_usable_executable(path: Path) -> bool:
    if not path.is_file():
        return False
    if platform.system() == "Windows":
        return True
    return os.access(path, os.X_OK)


def _candidate_tool_names(name: str) -> list[str]:
    if platform.system() == "Windows" and not name.lower().endswith((".exe", ".cmd", ".bat")):
        return [f"{name}.exe", f"{name}.cmd", f"{name}.bat", name]
    return [name]


def _common_sdr_dirs() -> list[Path]:
    dirs: list[Path] = []
    app_root = get_app_root()
    dirs.extend([app_root, app_root / "tools", app_root / "bin", app_root / "sdr"])
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        mp = Path(meipass)
        dirs.extend([mp, mp / "tools", mp / "bin"])

    if platform.system() == "Windows":
        home = Path.home()
        local_app = Path(os.environ.get("LOCALAPPDATA", home / "AppData" / "Local"))
        prog_files = Path(os.environ.get("PROGRAMFILES", r"C:\Program Files"))
        prog_x86 = Path(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)"))
        dirs.extend([
            prog_files / "HackRF",
            prog_files / "HackRF" / "bin",
            prog_files / "PothosSDR" / "bin",
            prog_files / "radioconda" / "Library" / "bin",
            prog_files / "rtl-sdr",
            prog_files / "rtl-sdr" / "bin",
            prog_files / "SDRangel",
            prog_x86 / "PothosSDR" / "bin",
            prog_x86 / "HackRF",
            prog_x86 / "rtl-sdr",
            Path(r"C:\hackrf"),
            Path(r"C:\hackrf\bin"),
            Path(r"C:\rtl-sdr"),
            Path(r"C:\rtl-sdr\bin"),
            Path(r"C:\tools\hackrf"),
            Path(r"C:\tools\rtl-sdr"),
            Path(r"C:\msys64\mingw64\bin"),
            Path(r"C:\msys64\ucrt64\bin"),
            Path(r"C:\msys64\usr\bin"),
            home / "radioconda" / "Library" / "bin",
            home / "miniforge3" / "Library" / "bin",
            home / "miniconda3" / "Library" / "bin",
            home / "anaconda3" / "Library" / "bin",
            local_app / "Programs" / "HackRF",
            local_app / "Programs" / "rtl-sdr",
            local_app / "Programs" / "PothosSDR" / "bin",
        ])
    else:
        dirs.extend([
            Path("/usr/local/bin"),
            Path("/usr/bin"),
            Path("/opt/homebrew/bin"),
            Path("/snap/bin"),
            Path.home() / ".local" / "bin",
        ])
    return dirs


def find_sdr_tool(name: str, custom_path: str = "", extra_dirs: Optional[list[Path]] = None) -> Optional[str]:
    """Locate an SDR/CLI tool via custom path, env override, PATH, and common install folders."""
    names = _candidate_tool_names(name)

    def _check_entry(raw: str) -> Optional[str]:
        cleaned = raw.strip().strip('"').strip("'")
        if not cleaned:
            return None
        p = Path(cleaned).expanduser()
        if p.is_file() and _is_usable_executable(p):
            return str(p)
        if p.is_dir():
            for cand_name in names:
                cand = p / cand_name
                if _is_usable_executable(cand):
                    return str(cand)
        return None

    if custom_path:
        hit = _check_entry(custom_path)
        if hit:
            return hit

    env_key = _ENV_BIN_MAP.get(name, "")
    if env_key and os.environ.get(env_key):
        hit = _check_entry(os.environ[env_key])
        if hit:
            return hit

    for cand_name in names:
        found = shutil.which(cand_name)
        if found:
            return found

    search_dirs: list[Path] = []
    if extra_dirs:
        search_dirs.extend(extra_dirs)
    search_dirs.extend(_common_sdr_dirs())

    seen: set[str] = set()
    for d in search_dirs:
        key = str(d)
        if key in seen:
            continue
        seen.add(key)
        if not d.is_dir():
            continue
        for cand_name in names:
            cand = d / cand_name
            if _is_usable_executable(cand):
                return str(cand)
    return None


def diagnose_sdr_error(source: str, err_text: str) -> str:
    """Return a concise OS-specific remediation hint for common HackRF / RTL-SDR failures."""
    low = (err_text or "").lower()
    is_win = platform.system() == "Windows"
    tool = "hackrf_transfer" if source == "hackrf" else "rtl_sdr"

    if "not found" in low and ("cli" in low or "path" in low or tool in low):
        if is_win:
            if source == "hackrf":
                return (
                    "Install HackRF tools (via Radioconda, PothosSDR, or hackrf releases), "
                    "add the folder containing hackrf_transfer.exe to PATH, or set the custom executable path below."
                )
            return (
                "Install RTL-SDR / Osmocom binaries (via Radioconda, PothosSDR, or librtlsdr), "
                "add the folder containing rtl_sdr.exe to PATH, or set the custom executable path below."
            )
        pkg = "hackrf" if source == "hackrf" else "rtl-sdr"
        return f"Install the CLI package (Linux: sudo apt install {pkg}) or set the custom executable path below."

    if "hackrf_error_not_found" in low or "no hackrf boards found" in low or "hackrf_open() failed" in low:
        if is_win:
            return (
                "HackRF One was not detected over USB. Use a data-capable USB cable, close other SDR apps, "
                "and open Zadig to replace the HackRF Interface 0 driver with WinUSB."
            )
        return (
            "HackRF One was not detected over USB. Check the USB data cable, verify with 'lsusb' and 'hackrf_info', "
            "and confirm udev permissions for the plugdev group."
        )

    if "libusb_error_access" in low or "permission denied" in low:
        if is_win:
            return (
                "USB access was denied. Close SDR#, SDR++, HDSDR, or Universal Radio Hacker, "
                "then reinstall the WinUSB driver via Zadig."
            )
        return (
            "USB permission denied. Add your user to 'plugdev' and install SDR udev rules "
            "(then unplug/replug the device or run sudo udevadm control --reload-rules)."
        )

    if (
        "libusb_error_busy" in low
        or "resource busy" in low
        or "kernel driver is active" in low
        or "usb_claim_interface" in low
    ):
        if is_win:
            return (
                "The SDR is currently claimed by another app (SDR#, SDR++, HDSDR, GQRX, or URH). "
                "Close it and click Retry Start."
            )
        if source == "rtl_sdr":
            return (
                "The RTL-SDR is busy or claimed by Linux DVB driver 'dvb_usb_rtl28xxu'. "
                "Close other SDR apps and run: sudo rmmod dvb_usb_rtl28xxu rtl2832"
            )
        return "The HackRF is busy in another process. Close other SDR apps and click Retry Start."

    if "no supported devices found" in low:
        if is_win:
            return (
                "No RTL-SDR dongle detected. Verify the USB port and use Zadig to bind "
                "'Bulk-In, Interface (Interface 0)' to WinUSB."
            )
        return "No RTL-SDR dongle detected. Check 'lsusb' and run 'rtl_test -t' to verify driver binding."

    if "sample rate" in low or "invalid" in low or "unsupported" in low:
        if source == "hackrf":
            return "HackRF One requires 2, 4, 8, 10, 12.5, 16, or 20 MS/s with LNA gain in steps of 8 dB (0-40) and VGA in steps of 2 dB (0-62)."
        return "RTL-SDR supports sample rates between 225 kS/s and 2.4 MS/s."

    if is_win:
        return "Verify the USB data cable, close other SDR software, and confirm the WinUSB driver in Zadig."
    return "Verify the USB data cable, close other SDR software, and check 'dmesg' or CLI tool output."


def _run_short_probe(cmd: list[str], timeout_sec: float = 2.5) -> tuple[int, str]:
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout_sec,
            check=False,
            creationflags=_windows_subprocess_flags(),
        )
        combined = "\n".join(part.strip() for part in (proc.stdout, proc.stderr) if part and part.strip())
        return int(proc.returncode), combined
    except subprocess.TimeoutExpired as exc:
        out = exc.stdout.decode("utf-8", errors="replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
        err = exc.stderr.decode("utf-8", errors="replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")
        combined = "\n".join(part.strip() for part in (out, err) if part and part.strip())
        return -1, combined
    except OSError as exc:
        return -2, str(exc)


def quantize_hackrf_gains(
    gain: float = 0.0,
    lna_gain: Optional[float] = None,
    vga_gain: Optional[float] = None,
    amp_enable: bool = False,
) -> tuple[int, int, int]:
    """Return valid HackRF (lna_db, vga_db, amp_flag) aligned to hardware steps."""
    if lna_gain is None:
        raw_lna = 16.0 if gain <= 0 else gain
    else:
        raw_lna = lna_gain
    lna = max(0, min(40, int(round(raw_lna / 8.0) * 8)))

    raw_vga = 20.0 if vga_gain is None else vga_gain
    vga = max(0, min(62, int(round(raw_vga / 2.0) * 2)))
    amp = 1 if amp_enable else 0
    return lna, vga, amp


def normalize_hackrf_rate(sample_rate: int) -> int:
    """Snap sample rate to the nearest valid HackRF One rate (2-20 MS/s)."""
    clamped = max(2_000_000, min(20_000_000, int(sample_rate)))
    return min(HACKRF_RATES, key=lambda r: abs(r - clamped))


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


def probe_sdr_hardware(
    custom_paths: Optional[dict] = None,
    active_source: str = "",
) -> dict:
    """Discover SDR CLI binaries and run safe read-only USB device probes."""
    cp = custom_paths or {}
    rtl_custom = str(cp.get("rtl_sdr_bin") or cp.get("rtl_sdr") or "").strip()
    hackrf_custom = str(cp.get("hackrf_bin") or cp.get("hackrf_transfer") or "").strip()

    rtl_p = Path(rtl_custom).expanduser() if rtl_custom else None
    hr_p = Path(hackrf_custom).expanduser() if hackrf_custom else None
    rtl_extra = [rtl_p if rtl_p.is_dir() else rtl_p.parent] if rtl_p else None
    hr_extra = [hr_p if hr_p.is_dir() else hr_p.parent] if hr_p else None

    rtl_bin = find_sdr_tool("rtl_sdr", rtl_custom)
    rtl_test_bin = find_sdr_tool("rtl_test", "", extra_dirs=rtl_extra)
    hackrf_bin = find_sdr_tool("hackrf_transfer", hackrf_custom)
    hackrf_info_bin = find_sdr_tool("hackrf_info", "", extra_dirs=hr_extra)
    rtl_433_bin = find_sdr_tool("rtl_433")
    arduino_bin = find_sdr_tool("arduino-cli")

    # Probe HackRF without touching USB if RF Scope is actively streaming it.
    if active_source == "hackrf":
        hackrf_status = {
            "cli_found": bool(hackrf_bin),
            "exe": hackrf_bin or "",
            "info_exe": hackrf_info_bin or "",
            "device_detected": True,
            "busy_by_app": True,
            "detail": "HackRF One is actively streaming in RF Scope.",
            "hint": "",
        }
    elif not hackrf_bin:
        hackrf_status = {
            "cli_found": False,
            "exe": "",
            "info_exe": hackrf_info_bin or "",
            "device_detected": False,
            "busy_by_app": False,
            "detail": "hackrf_transfer CLI not found on PATH or standard install directories.",
            "hint": diagnose_sdr_error("hackrf", "hackrf_transfer CLI not found on PATH"),
        }
    elif not hackrf_info_bin:
        hackrf_status = {
            "cli_found": True,
            "exe": hackrf_bin,
            "info_exe": "",
            "device_detected": None,
            "busy_by_app": False,
            "detail": f"Found {hackrf_bin}. Install hackrf_info for pre-flight USB probe, or click Start Stream.",
            "hint": "",
        }
    else:
        rc, out = _run_short_probe([hackrf_info_bin], timeout_sec=2.5)
        if rc == 0 and "found hackrf" in out.lower():
            lines = [ln.strip() for ln in out.splitlines() if ln.strip()]
            summary = next((ln for ln in lines if "firmware version" in ln.lower()), "")
            serial_ln = next((ln for ln in lines if "serial number" in ln.lower()), "")
            detail = " | ".join(p for p in ("HackRF One detected", summary, serial_ln) if p)
            hackrf_status = {
                "cli_found": True,
                "exe": hackrf_bin,
                "info_exe": hackrf_info_bin,
                "device_detected": True,
                "busy_by_app": False,
                "detail": detail,
                "hint": "",
            }
        else:
            err_line = out.strip().splitlines()[-1] if out.strip() else f"hackrf_info exited with code {rc}"
            hackrf_status = {
                "cli_found": True,
                "exe": hackrf_bin,
                "info_exe": hackrf_info_bin,
                "device_detected": False,
                "busy_by_app": False,
                "detail": err_line[:260],
                "hint": diagnose_sdr_error("hackrf", out or err_line),
            }

    # Probe RTL-SDR without touching USB if RF Scope is actively streaming it.
    if active_source == "rtl_sdr":
        rtl_status = {
            "cli_found": bool(rtl_bin),
            "exe": rtl_bin or "",
            "info_exe": rtl_test_bin or "",
            "device_detected": True,
            "busy_by_app": True,
            "detail": "RTL-SDR is actively streaming in RF Scope.",
            "hint": "",
        }
    elif not rtl_bin:
        rtl_status = {
            "cli_found": False,
            "exe": "",
            "info_exe": rtl_test_bin or "",
            "device_detected": False,
            "busy_by_app": False,
            "detail": "rtl_sdr CLI not found on PATH or standard install directories.",
            "hint": diagnose_sdr_error("rtl_sdr", "rtl_sdr CLI not found on PATH"),
        }
    elif not rtl_test_bin:
        rtl_status = {
            "cli_found": True,
            "exe": rtl_bin,
            "info_exe": "",
            "device_detected": None,
            "busy_by_app": False,
            "detail": f"Found {rtl_bin}. Install rtl_test for pre-flight USB probe, or click Start Stream.",
            "hint": "",
        }
    else:
        rc, out = _run_short_probe([rtl_test_bin, "-t"], timeout_sec=2.5)
        low = out.lower()
        found_match = re.search(r"found\s+(\d+)\s+device", low)
        n_dev = int(found_match.group(1)) if found_match else 0
        if n_dev > 0 and "usb_claim_interface" not in low and "permission denied" not in low and "resource busy" not in low:
            dev_line = next((ln.strip() for ln in out.splitlines() if re.match(r"^\s*0:\s+", ln)), "")
            detail = f"RTL-SDR detected ({dev_line})" if dev_line else f"Found {n_dev} RTL-SDR device(s)."
            rtl_status = {
                "cli_found": True,
                "exe": rtl_bin,
                "info_exe": rtl_test_bin,
                "device_detected": True,
                "busy_by_app": False,
                "detail": detail[:260],
                "hint": "",
            }
        else:
            err_line = out.strip().splitlines()[-1] if out.strip() else f"rtl_test exited with code {rc}"
            rtl_status = {
                "cli_found": True,
                "exe": rtl_bin,
                "info_exe": rtl_test_bin,
                "device_detected": False,
                "busy_by_app": False,
                "detail": err_line[:260],
                "hint": diagnose_sdr_error("rtl_sdr", out or err_line),
            }

    return {
        "ok": True,
        "platform": f"{platform.system()} {platform.release()}",
        "tools": {
            "rtl_sdr": bool(rtl_bin),
            "hackrf_transfer": bool(hackrf_bin),
            "rtl_433": bool(rtl_433_bin),
            "arduino_cli": bool(arduino_bin),
        },
        "tool_paths": {
            "rtl_sdr": rtl_bin or "",
            "rtl_test": rtl_test_bin or "",
            "hackrf_transfer": hackrf_bin or "",
            "hackrf_info": hackrf_info_bin or "",
            "rtl_433": rtl_433_bin or "",
            "arduino_cli": arduino_bin or "",
        },
        "devices": {
            "hackrf": hackrf_status,
            "rtl_sdr": rtl_status,
        },
    }


class LiveSDRStreamer:
    """Background unbuffered stdout reader for continuous rtl_sdr / hackrf_transfer IQ streaming."""

    def __init__(self, chunk_samples: int = 4096) -> None:
        self._lock = threading.Lock()
        self._proc: Optional[subprocess.Popen[bytes]] = None
        self._thread: Optional[threading.Thread] = None
        self._stderr_thread: Optional[threading.Thread] = None
        self._running = False
        self._source = ""
        self._format = "cu8"
        self._freq_hz = 433_920_000
        self._sample_rate = 250_000
        self._chunk_bytes = max(512, chunk_samples * 2)
        if self._chunk_bytes & 1:
            self._chunk_bytes += 1
        self._latest_chunk: bytes = b""
        self._seq = 0
        self._bytes_total = 0
        self._exe_path = ""
        self._error = ""
        self._hint = ""
        self._stderr_buf: deque[str] = deque(maxlen=40)

    def status(self) -> dict:
        with self._lock:
            return {
                "running": self._running,
                "source": self._source,
                "format": self._format,
                "freq_mhz": round(self._freq_hz / 1_000_000, 6),
                "sample_rate": self._sample_rate,
                "seq": self._seq,
                "bytes_total": self._bytes_total,
                "exe": self._exe_path,
                "error": self._error,
                "hint": self._hint,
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
                "bytes_total": self._bytes_total,
                "exe": self._exe_path,
                "iq_b64": payload,
                "error": self._error,
                "hint": self._hint,
            }

    def start(
        self,
        source: str,
        freq_mhz: float,
        sample_rate: int,
        gain: float = 0.0,
        custom_bin: str = "",
        lna_gain: Optional[float] = None,
        vga_gain: Optional[float] = None,
        amp_enable: bool = False,
    ) -> tuple[bool, str, str, str]:
        """Start streaming IQ. Returns (ok, message, hint, exe_path)."""
        self.stop()
        if not (300.0 <= freq_mhz <= 928.0):
            return False, "Sub-GHz live tuner range is 300.0 to 928.0 MHz.", "", ""

        freq_hz = int(round(freq_mhz * 1_000_000))
        if source == "rtl_sdr":
            exe = find_sdr_tool("rtl_sdr", custom_bin)
            if not exe:
                msg = "rtl_sdr CLI not found on PATH or standard install directories."
                hint = diagnose_sdr_error("rtl_sdr", msg)
                self._record_failure(source, freq_hz, sample_rate, "", msg, hint)
                return False, msg, hint, ""
            if not (225_000 <= sample_rate <= 2_400_000):
                return False, "RTL-SDR sample rate must be between 225000 and 2400000 Hz.", diagnose_sdr_error("rtl_sdr", "sample rate"), exe
            cmd = [exe, "-f", str(freq_hz), "-s", str(sample_rate)]
            if gain > 0:
                cmd += ["-g", f"{min(49.6, gain):.1f}"]
            cmd.append("-")
            fmt = "cu8"
        elif source == "hackrf":
            exe = find_sdr_tool("hackrf_transfer", custom_bin)
            if not exe:
                msg = "hackrf_transfer CLI not found on PATH or standard install directories."
                hint = diagnose_sdr_error("hackrf", msg)
                self._record_failure(source, freq_hz, sample_rate, "", msg, hint)
                return False, msg, hint, ""
            hr_rate = normalize_hackrf_rate(sample_rate)
            lna, vga, amp = quantize_hackrf_gains(gain=gain, lna_gain=lna_gain, vga_gain=vga_gain, amp_enable=amp_enable)
            cmd = [
                exe,
                "-f", str(freq_hz),
                "-s", str(hr_rate),
                "-a", str(amp),
                "-l", str(lna),
                "-g", str(vga),
                "-r", "-",
            ]
            sample_rate = hr_rate
            fmt = "cs8"
        else:
            return False, f"Unsupported live source '{source}'.", "", ""

        try:
            proc = subprocess.Popen(
                cmd,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                bufsize=0,
                creationflags=_windows_subprocess_flags(),
            )
        except OSError as exc:
            msg = str(exc)
            hint = diagnose_sdr_error(source, msg)
            self._record_failure(source, freq_hz, sample_rate, exe, msg, hint)
            return False, msg, hint, exe

        with self._lock:
            self._proc = proc
            self._running = True
            self._source = source
            self._format = fmt
            self._freq_hz = freq_hz
            self._sample_rate = sample_rate
            self._latest_chunk = b""
            self._seq = 0
            self._bytes_total = 0
            self._exe_path = exe
            self._error = ""
            self._hint = ""
            self._stderr_buf.clear()

        stderr_thread = threading.Thread(target=self._stderr_loop, args=(proc,), daemon=True)
        reader_thread = threading.Thread(target=self._reader_loop, args=(proc, source), daemon=True)
        self._stderr_thread = stderr_thread
        self._thread = reader_thread
        stderr_thread.start()
        reader_thread.start()

        # Verify process stayed alive or already delivered IQ before reporting success.
        deadline = time.monotonic() + 0.35
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                stderr_thread.join(timeout=0.35)
                err_msg = self._format_stderr(source, proc.returncode)
                hint = diagnose_sdr_error(source, err_msg)
                self.stop()
                self._record_failure(source, freq_hz, sample_rate, exe, err_msg, hint)
                return False, err_msg, hint, exe
            with self._lock:
                if self._seq > 0:
                    return True, "streaming", "", exe
            time.sleep(0.02)

        return True, "started", "", exe

    def _record_failure(self, source: str, freq_hz: int, sample_rate: int, exe: str, err: str, hint: str) -> None:
        with self._lock:
            self._running = False
            self._source = source
            self._freq_hz = freq_hz
            self._sample_rate = sample_rate
            self._exe_path = exe
            self._error = err
            self._hint = hint

    def _format_stderr(self, source: str, returncode: Optional[int]) -> str:
        with self._lock:
            lines = [ln for ln in self._stderr_buf if ln]
        joined = " | ".join(lines).strip()
        if joined:
            return joined[-400:]
        tool = "hackrf_transfer" if source == "hackrf" else "rtl_sdr"
        return f"{tool} exited immediately with code {returncode}."

    def _stderr_loop(self, proc: subprocess.Popen[bytes]) -> None:
        stderr = proc.stderr
        if stderr is None:
            return
        pending = ""
        try:
            while True:
                data = stderr.read(4096)
                if not data:
                    break
                text = pending + data.decode("utf-8", errors="replace")
                lines = re.split(r"[\r\n]+", text)
                pending = lines.pop() if lines else ""
                with self._lock:
                    if self._proc is not proc:
                        break
                    for ln in lines:
                        s = ln.strip()
                        if s:
                            self._stderr_buf.append(s)
        except OSError:
            pass
        finally:
            if pending.strip():
                with self._lock:
                    if self._proc is proc:
                        self._stderr_buf.append(pending.strip())

    def _reader_loop(self, proc: subprocess.Popen[bytes], source: str) -> None:
        stdout = proc.stdout
        if stdout is None:
            return
        carry = b""
        rolling = bytearray()
        target = self._chunk_bytes  # even byte count
        min_publish = min(target, 2048)
        try:
            while True:
                # Drain large bursts continuously so 2-20 MS/s HackRF pipes never stall.
                chunk = stdout.read(65536)
                if not chunk:
                    break
                if carry:
                    chunk = carry + chunk
                    carry = b""
                if len(chunk) & 1:
                    carry = chunk[-1:]
                    chunk = chunk[:-1]
                if not chunk:
                    continue
                if len(chunk) >= target:
                    rolling = bytearray(chunk[-target:])
                else:
                    rolling.extend(chunk)
                    if len(rolling) > target:
                        del rolling[:-target]
                if len(rolling) >= min_publish:
                    snap = bytes(rolling)
                    with self._lock:
                        if self._proc is not proc:
                            break
                        self._latest_chunk = snap
                        self._seq += 1
                        self._bytes_total += len(chunk)
        except OSError:
            pass
        finally:
            stderr_thread = self._stderr_thread
            if stderr_thread is not None and stderr_thread.is_alive():
                stderr_thread.join(timeout=0.3)
            rc = proc.poll()
            with self._lock:
                if self._proc is proc:
                    self._running = False
                    if rc not in (0, None):
                        lines = [ln for ln in self._stderr_buf if ln]
                        err_msg = " | ".join(lines).strip()[-400:] if lines else f"{source} exited with code {rc}."
                        self._error = err_msg
                        self._hint = diagnose_sdr_error(source, err_msg)
                    elif self._seq == 0 and not self._error:
                        lines = [ln for ln in self._stderr_buf if ln]
                        err_msg = " | ".join(lines).strip()[-400:] if lines else f"{source} closed stdout without sending IQ data."
                        self._error = err_msg
                        self._hint = diagnose_sdr_error(source, err_msg)

    def stop(self) -> None:
        with self._lock:
            proc = self._proc
            t_out = self._thread
            t_err = self._stderr_thread
            self._proc = None
            self._thread = None
            self._stderr_thread = None
            self._running = False
        if proc is not None:
            try:
                proc.terminate()
                proc.wait(timeout=1.5)
            except (OSError, subprocess.TimeoutExpired):
                try:
                    proc.kill()
                    proc.wait(timeout=1.0)
                except (OSError, subprocess.TimeoutExpired):
                    pass
            cur = threading.current_thread()
            for th in (t_out, t_err):
                if th is not None and th is not cur and th.is_alive():
                    th.join(timeout=0.5)
            for pipe in (proc.stdout, proc.stderr):
                if pipe is not None:
                    try:
                        pipe.close()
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

        def _active_hw_source(self) -> str:
            st = streamer.status()
            return str(st["source"]) if st.get("running") else ""

        def do_GET(self) -> None:
            parts = self.path.split("?", 1)
            route = parts[0]
            query = parse_qs(parts[1]) if len(parts) > 1 else {}

            if route == "/api/health":
                rtl_p = find_sdr_tool("rtl_sdr")
                hr_p = find_sdr_tool("hackrf_transfer")
                r433_p = find_sdr_tool("rtl_433")
                ard_p = find_sdr_tool("arduino-cli")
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
                            "rtl_sdr": bool(rtl_p),
                            "hackrf_transfer": bool(hr_p),
                            "rtl_433": bool(r433_p),
                            "arduino_cli": bool(ard_p),
                        },
                        "tool_paths": {
                            "rtl_sdr": rtl_p or "",
                            "hackrf_transfer": hr_p or "",
                            "rtl_433": r433_p or "",
                            "arduino_cli": ard_p or "",
                        },
                        "live": streamer.status(),
                    },
                )
                return

            if route == "/api/probe-sdr":
                cp = {
                    "rtl_sdr_bin": (query.get("rtl_sdr_bin") or [""])[0],
                    "hackrf_bin": (query.get("hackrf_bin") or [""])[0],
                }
                self._send_json(200, probe_sdr_hardware(cp, active_source=self._active_hw_source()))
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

            if route == "/sdr_bridge.py":
                bridge = get_app_root() / "sdr_bridge.py"
                if bridge.is_file():
                    data = bridge.read_bytes()
                    self.send_response(200)
                    self.send_header("Content-Type", "text/x-python; charset=utf-8")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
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

            if route == "/api/probe-sdr":
                self._send_json(200, probe_sdr_hardware(body, active_source=self._active_hw_source()))
                return

            if route == "/api/live-start":
                try:
                    source = str(body.get("source", "rtl_sdr")).strip()
                    freq_mhz = float(body.get("freq_mhz", 433.92))
                    rate = int(body.get("sample_rate", 2_000_000 if source == "hackrf" else 250_000))
                    gain = float(body.get("gain", 0.0))
                    lna_raw = body.get("lna_gain", None)
                    vga_raw = body.get("vga_gain", None)
                    lna_gain = float(lna_raw) if lna_raw not in (None, "") else None
                    vga_gain = float(vga_raw) if vga_raw not in (None, "") else None
                    amp_enable = bool(body.get("amp_enable", False))
                    custom_bin = str(body.get("custom_bin", "") or "").strip()
                    if not custom_bin:
                        custom_bin = str(
                            body.get("hackrf_bin" if source == "hackrf" else "rtl_sdr_bin", "") or ""
                        ).strip()
                except (TypeError, ValueError):
                    self._send_json(400, {"ok": False, "error": "Invalid numeric parameters"})
                    return
                ok, msg, hint, exe = streamer.start(
                    source,
                    freq_mhz,
                    rate,
                    gain=gain,
                    custom_bin=custom_bin,
                    lna_gain=lna_gain,
                    vga_gain=vga_gain,
                    amp_enable=amp_enable,
                )
                if not ok:
                    if "range" in msg or "rate" in msg or "Unsupported" in msg:
                        code = 400
                    elif "not found" in msg.lower():
                        code = 501
                    else:
                        code = 500
                    self._send_json(
                        code,
                        {
                            "ok": False,
                            "source": source,
                            "exe": exe,
                            "error": msg,
                            "hint": hint,
                        },
                    )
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
                custom_bin = str(body.get("custom_bin") or body.get("rtl_sdr_bin") or "").strip()
                rtl_bin = find_sdr_tool("rtl_sdr", custom_bin)
                if not rtl_bin:
                    msg = "rtl_sdr CLI not found on PATH or standard install directories."
                    self._send_json(
                        501,
                        {"ok": False, "error": msg, "hint": diagnose_sdr_error("rtl_sdr", msg)},
                    )
                    return

                try:
                    freq_mhz = float(body.get("freq_mhz", 433.92))
                    rate = int(body.get("sample_rate", 250000))
                    sec = float(body.get("duration_sec", 0.5))
                    gain = float(body.get("gain", 0.0))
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
                cmd = [rtl_bin, "-f", str(int(round(freq_mhz * 1_000_000))), "-s", str(rate)]
                if gain > 0:
                    cmd += ["-g", f"{min(49.6, gain):.1f}"]
                cmd += ["-n", str(n_samples), str(out_path)]
                try:
                    proc = subprocess.run(
                        cmd,
                        capture_output=True,
                        text=True,
                        timeout=max(10.0, sec + 8.0),
                        check=False,
                        creationflags=_windows_subprocess_flags(),
                    )
                except subprocess.TimeoutExpired:
                    self._send_json(504, {"ok": False, "error": "rtl_sdr capture timed out"})
                    return

                if proc.returncode != 0 or not out_path.exists():
                    err = (proc.stderr or proc.stdout or "rtl_sdr returned non-zero exit status").strip()
                    self._send_json(
                        500,
                        {"ok": False, "error": err[:350], "hint": diagnose_sdr_error("rtl_sdr", err)},
                    )
                    return

                raw = out_path.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Length", str(len(raw)))
                self.send_header("X-Capture-Filename", fname)
                self.send_header("X-Capture-Format", "cu8")
                self.send_header("X-Capture-Rate", str(rate))
                self.end_headers()
                self.wfile.write(raw)
                return

            if route == "/api/capture-hackrf":
                custom_bin = str(body.get("custom_bin") or body.get("hackrf_bin") or "").strip()
                hr_bin = find_sdr_tool("hackrf_transfer", custom_bin)
                if not hr_bin:
                    msg = "hackrf_transfer CLI not found on PATH or standard install directories."
                    self._send_json(
                        501,
                        {"ok": False, "error": msg, "hint": diagnose_sdr_error("hackrf", msg)},
                    )
                    return

                try:
                    freq_mhz = float(body.get("freq_mhz", 433.92))
                    rate = normalize_hackrf_rate(int(body.get("sample_rate", 2_000_000)))
                    sec = float(body.get("duration_sec", 0.3))
                    gain = float(body.get("gain", 0.0))
                    lna_raw = body.get("lna_gain", None)
                    vga_raw = body.get("vga_gain", None)
                    lna_gain = float(lna_raw) if lna_raw not in (None, "") else None
                    vga_gain = float(vga_raw) if vga_raw not in (None, "") else None
                    amp_enable = bool(body.get("amp_enable", False))
                except (TypeError, ValueError):
                    self._send_json(400, {"ok": False, "error": "Invalid numeric parameters"})
                    return

                if not (300.0 <= freq_mhz <= 928.0):
                    self._send_json(400, {"ok": False, "error": "Sub-GHz capture range is 300.0 to 928.0 MHz"})
                    return
                sec = max(0.05, min(2.0, sec))
                n_samples = min(2_000_000, max(16384, int(rate * sec)))
                lna, vga, amp = quantize_hackrf_gains(gain=gain, lna_gain=lna_gain, vga_gain=vga_gain, amp_enable=amp_enable)

                fname = sanitize_filename(
                    f"hackrf_{freq_mhz:.3f}MHz_{int(round(rate / 1_000_000))}MSps_{int(time.time())}.cs8"
                )
                out_path = captures_dir / fname
                cmd = [
                    hr_bin,
                    "-f", str(int(round(freq_mhz * 1_000_000))),
                    "-s", str(rate),
                    "-a", str(amp),
                    "-l", str(lna),
                    "-g", str(vga),
                    "-n", str(n_samples),
                    "-r", str(out_path),
                ]
                try:
                    proc = subprocess.run(
                        cmd,
                        capture_output=True,
                        text=True,
                        timeout=max(10.0, sec + 8.0),
                        check=False,
                        creationflags=_windows_subprocess_flags(),
                    )
                except subprocess.TimeoutExpired:
                    self._send_json(504, {"ok": False, "error": "hackrf_transfer capture timed out"})
                    return

                if proc.returncode != 0 or not out_path.exists():
                    err = (proc.stderr or proc.stdout or "hackrf_transfer returned non-zero exit status").strip()
                    self._send_json(
                        500,
                        {"ok": False, "error": err[:350], "hint": diagnose_sdr_error("hackrf", err)},
                    )
                    return

                raw = out_path.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Length", str(len(raw)))
                self.send_header("X-Capture-Filename", fname)
                self.send_header("X-Capture-Format", "cs8")
                self.send_header("X-Capture-Rate", str(rate))
                self.end_headers()
                self.wfile.write(raw)
                return

            if route == "/api/tx-test-pattern":
                if any(k in body for k in ("iq_b64", "raw_iq", "data_b64", "file", "replay_file")):
                    self._send_json(
                        400,
                        {
                            "ok": False,
                            "error": "Raw IQ replay is disabled. Only synthetic user-defined ISM test patterns are supported.",
                        },
                    )
                    return

                if not bool(body.get("confirmed", False)):
                    self._send_json(
                        400,
                        {"ok": False, "error": "Confirm authorized own-device ISM bench test before transmitting."},
                    )
                    return

                try:
                    freq_mhz = float(body.get("freq_mhz", 433.92))
                    mode = str(body.get("mode", "ook")).strip().lower()
                    pattern_hex = str(body.get("pattern_hex", "5A9C31")).strip()
                    pulse_us = int(body.get("pulse_us", 350))
                    dev_hz = int(body.get("dev_hz", 15000))
                    repeats = int(body.get("repeats", 1))
                    tx_gain = max(0, min(24, int(body.get("tx_gain", 8))))
                    custom_bin = str(body.get("custom_bin") or body.get("hackrf_bin") or "").strip()
                except (TypeError, ValueError):
                    self._send_json(400, {"ok": False, "error": "Invalid numeric TX test parameters."})
                    return

                band_label = get_ism_tx_band(freq_mhz)
                if not band_label:
                    allowed = ", ".join(f"{lo:.2f}-{hi:.2f}" for _, lo, hi in ISM_TX_BANDS)
                    self._send_json(
                        400,
                        {
                            "ok": False,
                            "error": f"Frequency {freq_mhz:.3f} MHz is outside allowed ISM test TX bands ({allowed} MHz).",
                        },
                    )
                    return

                try:
                    iq_bytes, meta = synthesize_ism_test_cs8(
                        mode=mode,
                        pattern_hex=pattern_hex,
                        pulse_us=pulse_us,
                        dev_hz=dev_hz,
                        repeats=repeats,
                        sample_rate=2_000_000,
                    )
                except ValueError as exc:
                    self._send_json(400, {"ok": False, "error": str(exc)})
                    return

                hr_bin = find_sdr_tool("hackrf_transfer", custom_bin)
                if not hr_bin:
                    msg = "hackrf_transfer CLI not found on PATH or standard install directories."
                    self._send_json(
                        501,
                        {"ok": False, "error": msg, "hint": diagnose_sdr_error("hackrf", msg)},
                    )
                    return

                # Release HackRF RX stream cleanly before transmitting synthetic test frame.
                st = streamer.status()
                if st.get("running") and st.get("source") == "hackrf":
                    streamer.stop()
                    time.sleep(0.12)

                tmp_path = ""
                try:
                    with tempfile.NamedTemporaryFile(prefix="rfscope_tx_", suffix=".cs8", delete=False) as tf:
                        tf.write(iq_bytes)
                        tmp_path = tf.name
                    cmd = [
                        hr_bin,
                        "-t", tmp_path,
                        "-f", str(int(round(freq_mhz * 1_000_000))),
                        "-s", str(meta["sample_rate"]),
                        "-a", "0",
                        "-x", str(tx_gain),
                    ]
                    proc = subprocess.run(
                        cmd,
                        capture_output=True,
                        text=True,
                        timeout=8.0,
                        check=False,
                        creationflags=_windows_subprocess_flags(),
                    )
                except subprocess.TimeoutExpired:
                    self._send_json(504, {"ok": False, "error": "hackrf_transfer test TX timed out."})
                    return
                finally:
                    if tmp_path:
                        try:
                            Path(tmp_path).unlink(missing_ok=True)
                        except OSError:
                            pass

                if proc.returncode != 0:
                    err = (proc.stderr or proc.stdout or "hackrf_transfer returned non-zero exit status").strip()
                    self._send_json(
                        500,
                        {"ok": False, "error": err[:350], "hint": diagnose_sdr_error("hackrf", err)},
                    )
                    return

                self._send_json(
                    200,
                    {
                        "ok": True,
                        "band": band_label,
                        "freq_mhz": round(freq_mhz, 6),
                        "tx_gain_db": tx_gain,
                        "amp_enabled": False,
                        **meta,
                    },
                )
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
    rtl_p = find_sdr_tool("rtl_sdr")
    hr_p = find_sdr_tool("hackrf_transfer")
    print(f"RF Scope v{__version__} (Sub-GHz) running at {url}")
    print(f"Platform : {platform.system()} {platform.release()} (Python {platform.python_version()})")
    print(f"Captures : {get_captures_dir()}")
    print(f"RTL-SDR  : {rtl_p or 'not found'}")
    print(f"HackRF   : {hr_p or 'not found'}")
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
