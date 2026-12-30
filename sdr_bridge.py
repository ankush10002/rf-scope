#!/usr/bin/env python3
"""
RF Scope Companion CLI — Cross-Platform HackRF One / RTL-SDR Capture & CC1101 Serial Helper.

Examples:
  python sdr_bridge.py probe
  python sdr_bridge.py capture --source hackrf --freq 433.92 --rate 2000000 --sec 0.5 --label doorbell
  python sdr_bridge.py capture --source rtl_sdr --freq 433.92 --rate 250000 --sec 1.0 --label doorbell
  python sdr_bridge.py serial --port COM3 --freq 315.00
  python sdr_bridge.py serial --port /dev/ttyUSB0 --freq 433.92
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

try:
    import rf_scope  # type: ignore
except ImportError:
    rf_scope = None  # standalone copy fallback


def _find_tool(name: str, custom_bin: str = "") -> str | None:
    if rf_scope is not None:
        return rf_scope.find_sdr_tool(name, custom_bin)
    if custom_bin:
        p = Path(custom_bin).expanduser()
        if p.is_file():
            return str(p)
        if p.is_dir():
            for cand in (p / f"{name}.exe", p / name):
                if cand.is_file():
                    return str(cand)
    return shutil.which(name) or shutil.which(f"{name}.exe")


def cmd_probe(args: argparse.Namespace) -> int:
    if rf_scope is not None:
        res = rf_scope.probe_sdr_hardware(
            {"rtl_sdr_bin": args.rtl_sdr_bin, "hackrf_bin": args.hackrf_bin}
        )
        if args.json:
            print(json.dumps(res, indent=2))
            return 0
        print(f"Platform : {res['platform']}")
        for key in ("hackrf", "rtl_sdr"):
            info = res["devices"][key]
            state = "DETECTED" if info["device_detected"] is True else ("CLI FOUND" if info["device_detected"] is None else "OFFLINE")
            print(f"{key:8s} : [{state}] {info['detail']}")
            if info["exe"]:
                print(f"  exe    : {info['exe']}")
            if info["hint"]:
                print(f"  fix    : {info['hint']}")
        return 0

    for name in ("hackrf_transfer", "hackrf_info", "rtl_sdr", "rtl_test", "arduino-cli"):
        print(f"{name:16s} : {_find_tool(name) or 'not found'}")
    return 0


def cmd_capture(args: argparse.Namespace) -> int:
    if not (300.0 <= args.freq <= 928.0):
        print("Error: Sub-GHz capture range is 300.0 to 928.0 MHz.", file=sys.stderr)
        return 1

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    freq_hz = int(round(args.freq * 1_000_000))

    if args.source == "hackrf":
        exe = _find_tool("hackrf_transfer", args.bin)
        if not exe:
            print("Error: 'hackrf_transfer' not found on PATH or standard install folders.", file=sys.stderr)
            print("  Linux   : sudo apt install hackrf", file=sys.stderr)
            print("  Windows : install HackRF / PothosSDR / Radioconda binaries or pass --bin <path>", file=sys.stderr)
            return 1
        rate = rf_scope.normalize_hackrf_rate(args.rate) if rf_scope is not None else max(2_000_000, min(20_000_000, args.rate))
        if rf_scope is not None:
            lna, vga, amp = rf_scope.quantize_hackrf_gains(
                gain=float(args.gain or 0),
                vga_gain=float(args.vga),
                amp_enable=bool(args.amp),
            )
        else:
            raw_lna = 16.0 if float(args.gain or 0) <= 0 else float(args.gain)
            lna = max(0, min(40, int(round(raw_lna / 8.0) * 8)))
            vga = max(0, min(62, int(round(float(args.vga) / 2.0) * 2)))
            amp = 1 if args.amp else 0
        out = out_dir / f"{args.label}_{args.freq:.3f}MHz_{int(round(rate / 1_000_000))}MSps_{int(time.time())}.cs8"
        cmd = [
            exe,
            "-f", str(freq_hz),
            "-s", str(rate),
            "-a", str(amp),
            "-l", str(lna),
            "-g", str(vga),
            "-n", str(int(rate * args.sec)),
            "-r", str(out),
        ]
    else:
        exe = _find_tool("rtl_sdr", args.bin)
        if not exe:
            print("Error: 'rtl_sdr' not found on PATH or standard install folders.", file=sys.stderr)
            print("  Linux   : sudo apt install rtl-sdr", file=sys.stderr)
            print("  Windows : install librtlsdr / Osmocom binaries or pass --bin <path>", file=sys.stderr)
            return 1
        if not (225_000 <= args.rate <= 2_400_000):
            print("Error: RTL-SDR sample rate must be between 225000 and 2400000 Hz.", file=sys.stderr)
            return 1
        out = out_dir / f"{args.label}_{args.freq:.3f}MHz_{int(args.rate // 1000)}kSps_{int(time.time())}.cu8"
        cmd = [exe, "-f", str(freq_hz), "-s", str(args.rate)]
        if float(args.gain or 0) > 0:
            cmd += ["-g", f"{min(49.6, float(args.gain)):.1f}"]
        cmd += ["-n", str(int(args.rate * args.sec)), str(out)]

    print("Running:", " ".join(cmd))
    res = subprocess.run(cmd, check=False)
    if res.returncode == 0 and out.exists():
        print(f"Saved: {out}")
        print(f"Open RF Scope -> Import (or drag & drop this {out.suffix} file).")
    return res.returncode


def cmd_serial(args: argparse.Namespace) -> int:
    try:
        import serial  # type: ignore
    except ImportError:
        print("Error: optional dependency 'pyserial' not installed.", file=sys.stderr)
        print("Install with: pip install pyserial", file=sys.stderr)
        return 1

    with serial.Serial(args.port, args.baud, timeout=1) as ser:
        time.sleep(1.5)  # allow Nano/ESP32 reset on open
        if args.freq is not None:
            ser.write(f"F {args.freq:.3f}\n".encode("ascii"))
            print(f"> Sent: F {args.freq:.3f}")
        print(f"Listening on {args.port} @ {args.baud} baud (Ctrl+C to exit)...")
        try:
            while True:
                line = ser.readline().decode("utf-8", errors="replace").strip()
                if line:
                    print(line)
        except KeyboardInterrupt:
            pass
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="RF Scope HackRF / RTL-SDR & CC1101 CLI helper")
    sub = parser.add_subparsers(dest="command", required=True)

    prb = sub.add_parser("probe", help="Check installed SDR tools and attached USB devices")
    prb.add_argument("--rtl-sdr-bin", default="", help="Optional custom path to rtl_sdr executable or folder")
    prb.add_argument("--hackrf-bin", default="", help="Optional custom path to hackrf_transfer executable or folder")
    prb.add_argument("--json", action="store_true", help="Print JSON output")
    prb.set_defaults(func=cmd_probe)

    cap = sub.add_parser("capture", help="Capture raw IQ (.cu8 or .cs8) for RF Scope")
    cap.add_argument("--source", choices=("rtl_sdr", "hackrf"), default="rtl_sdr", help="SDR device source")
    cap.add_argument("--freq", type=float, default=433.92, help="Center frequency in MHz (300-928)")
    cap.add_argument("--rate", type=int, default=250000, help="Sample rate in Hz (HackRF auto-bumps >= 2 MS/s)")
    cap.add_argument("--sec", type=float, default=0.5, help="Capture duration in seconds")
    cap.add_argument("--gain", type=float, default=0.0, help="RTL-SDR RF gain or HackRF LNA gain (0 = auto/16 dB)")
    cap.add_argument("--vga", type=float, default=20.0, help="HackRF VGA gain (0-62 dB, step 2)")
    cap.add_argument("--amp", action="store_true", help="Enable HackRF +14 dB RF amp")
    cap.add_argument("--bin", default="", help="Optional custom executable path for rtl_sdr / hackrf_transfer")
    cap.add_argument("--label", type=str, default="capture", help="Filename prefix")
    cap.add_argument("--out-dir", type=str, default="captures", help="Output directory")
    cap.set_defaults(func=cmd_capture)

    ser = sub.add_parser("serial", help="Tune & monitor ESP32/Nano CC1101 over USB serial")
    ser.add_argument("--port", required=True, help="COM3 (Windows) or /dev/ttyUSB0 (Linux)")
    ser.add_argument("--baud", type=int, default=115200, help="Baud rate (default: 115200)")
    ser.add_argument("--freq", type=float, default=None, help="Optional live frequency (MHz) to send on connect")
    ser.set_defaults(func=cmd_serial)

    args = parser.parse_args()
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
