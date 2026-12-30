#!/usr/bin/env python3
"""
RF Scope Companion CLI — Cross-Platform RTL-SDR .cu8 Capture & CC1101 Serial Helper.

Examples:
  python sdr_bridge.py capture --freq 433.92 --rate 250000 --sec 1.0 --label doorbell
  python sdr_bridge.py capture --freq 315.00 --rate 250000 --sec 1.0 --label bell315
  python sdr_bridge.py serial --port COM3 --freq 315.00
  python sdr_bridge.py serial --port /dev/ttyUSB0 --freq 433.92
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import time
from pathlib import Path


def cmd_capture(args: argparse.Namespace) -> int:
    rtl = shutil.which("rtl_sdr")
    if not rtl:
        print("Error: 'rtl_sdr' not found on PATH.", file=sys.stderr)
        print("  Linux   : sudo apt install rtl-sdr", file=sys.stderr)
        print("  Windows : install librtlsdr / osmocom binaries and add to PATH", file=sys.stderr)
        return 1

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"{args.label}_{args.freq:.3f}MHz_{int(args.rate // 1000)}kSps_{int(time.time())}.cu8"
    cmd = [
        rtl,
        "-f", str(int(args.freq * 1_000_000)),
        "-s", str(args.rate),
        "-g", str(args.gain),
        "-n", str(int(args.rate * args.sec)),
        str(out),
    ]
    print("Running:", " ".join(cmd))
    res = subprocess.run(cmd, check=False)
    if res.returncode == 0 and out.exists():
        print(f"Saved: {out}")
        print("Open RF Scope -> Import (or drag & drop this .cu8 file).")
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
    parser = argparse.ArgumentParser(description="RF Scope RTL-SDR & CC1101 CLI helper")
    sub = parser.add_subparsers(dest="command", required=True)

    cap = sub.add_parser("capture", help="Capture raw IQ into .cu8 for RF Scope")
    cap.add_argument("--freq", type=float, default=433.92, help="Center frequency in MHz")
    cap.add_argument("--rate", type=int, default=250000, help="Sample rate in Hz")
    cap.add_argument("--sec", type=float, default=1.0, help="Capture duration in seconds")
    cap.add_argument("--gain", type=str, default="0", help="Gain (0 = auto)")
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
