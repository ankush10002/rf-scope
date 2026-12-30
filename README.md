# RF Scope — Cross-Platform RF Signal Analyzer & CC1101 Code Generator

[![Build & Test (Windows + Linux)](https://github.com/ankush10002/rf-scope/actions/workflows/build.yml/badge.svg)](https://github.com/ankush10002/rf-scope/actions/workflows/build.yml)
![Platform](https://img.shields.io/badge/platform-Windows%20%7C%20Linux-blue)
![Offline](https://img.shields.io/badge/dependencies-zero%20%7C%20100%25%20offline-brightgreen)
![License](https://img.shields.io/badge/license-MIT-informational)

**RF Scope** is a 100% offline, cross-platform (**Windows** & **Linux**) radio frequency signal analyzer, modulation classifier, protocol decoder, and reusable **CC1101 (ESP32 / Arduino Nano)** code generator.

Zero external CDN dependencies and zero required third-party Python packages — runs out of the box on Windows 10/11 and Linux.

---

## Screenshots

### Analyzer — 433.92 MHz Wireless Doorbell (`AM · OOK / ASK`, EV1527 Decode)
![RF Scope Analyzer — Wireless Doorbell 433 MHz EV1527](docs/screenshots/01-analyzer-doorbell-dark.png)

### Deep Frequency Zoom (`4096 pt` FFT), Synced Waterfall & `M1/M2` Delta Markers (`2-FSK`)
![RF Scope Spectrum Zoom & M1/M2 Markers](docs/screenshots/02-spectrum-zoom-markers.png)

### CC1101 Auto-Code Generator & One-Time Wiring (`ESP32` ↔ `315 MHz`)
![CC1101 ESP32 Wiring Diagram & Reusable Sketch](docs/screenshots/03-cc1101-esp32-wiring.png)

### CC1101 Auto-Code Generator & One-Time Wiring (`Arduino Nano` with `3.3V` Shifters)
![CC1101 Arduino Nano Wiring Diagram & Bench TX Mode](docs/screenshots/04-cc1101-nano-wiring.png)

### Signal History Log & Light Theme
![RF Scope History Tab in Light Theme](docs/screenshots/05-history-light-theme.png)

---

## Features

- **Real Client-Side DSP Engine:** Radix-2 Cooley-Tukey FFT (`1024` / `2048` / `4096` pt), Welch PSD, **99% Occupied Bandwidth (OBW)**, `-3 dB` / `-10 dB` / `-20 dB` bandwidths, SNR, carrier offset (`Δf`), and noise floor.
- **Automatic Modulation Classification:** Identifies `AM · OOK/ASK`, `AM · AM-DSB`, `FM · 2-FSK`, `FM · GFSK`, `FM · FM-NFM`, `PM · BPSK`, and `Spread · LoRa CSS` with confidence scores and plain-English evidence (`Amp CV`, `ON/OFF%`, `Peak Δf`, Costas `z²` ratio, chirp slope).
- **Interactive Visualizations (Dark & Light Themes):**
  - **RF Spectrum (PSD)** with deep synced **Frequency Zoom (`1×`–`32×`)**, mouse-wheel zoom, click-drag pan, **`🎯 Peak`**, and **`M1/M2` delta cursors** (`Δf`, `ΔP`).
  - **Waterfall Spectrogram** (`256` frequency bins/row, synced with spectrum zoom).
  - **Time-Domain Scope** (`Envelope`, `I / Q`, `Inst. Freq`) with zoom/pan.
  - **I/Q Constellation & Phase Scope**.
- **Built-in Device Triggers & Protocol Decoder:** 433.92 MHz Doorbell (`EV1527`), 315 MHz Doorbell (`EV1527`), Backdoor Bell, 315 MHz Key Fob (RX-only demo), Weather Sensor (`2-FSK`), Smart Plug (`GFSK`), Airband (`AM-DSB`), PMR446 Walkie-Talkie (`FM-NFM`), India ISM LoRa Node (`865.06 MHz`), and BPSK Beacon (`145.80 MHz`).
- **CC1101 Auto-Code Generator & One-Time Wiring (`ESP32` & `Arduino Nano`):**
  - Permanent SVG pin diagrams + pin mapping table + quarter-wave antenna wire calculator (`L_cm = 7500 / f_MHz`).
  - **Wire once, reuse one sketch:** Only the top `[ AUTO-UPDATED CONFIG BLOCK ]` changes per signal — or tune frequencies live via Serial Monitor (`F 315.00`, `F 433.92`, `M 0|1|2`, `B <kHz>`, `R`, `T`) **without re-uploading**.
  - Built-in CC1101 band validation (`300–348`, `387–464`, `779–928 MHz`), LoRa CSS hardware notice, and safe RX-only gating on key-fob demos.
- **Full History, Compare & Multi-Format Export/Import:**
  - Export: `.json` report, `.txt` readable summary, `.csv` Excel log, full `.json` backup, **RTL-SDR `.cu8`**, and **Stereo I/Q `.wav`**.
  - Import: `.cu8`, `.cs8`, `.cf32`, `.wav`, `.json`, plus live browser microphone capture.
- **Cross-Platform Desktop Bridge (`rf_scope.py`):** Opens in a native Chromium/Edge/Chrome app window on Windows & Linux and exposes local endpoints for `rtl_sdr` `.cu8` captures and USB serial port listing.
- **Bilingual UI:** English by default with instant **हिंदी / EN** toggle.

---

## Quick Start (Windows & Linux)

### Option 1 — Run from Source (Python 3.9+, no `pip install` needed)

- **Windows:** Double-click `start.bat` (or run `py -3 rf_scope.py`).
- **Linux / macOS:**
  ```bash
  chmod +x start.sh
  ./start.sh
  ```

Optional headless / custom port flags:
```bash
python3 rf_scope.py --port 9000 --no-browser
```

### Option 2 — Direct Offline Browser Mode
Double-click `web/index.html` in Chrome, Edge, or Firefox on Windows, Linux, or macOS. Everything works offline with zero server required.

### Option 3 — Standalone Executables (GitHub Actions CI)
Every push builds downloadable single-file executables via PyInstaller on GitHub Actions:
- **`RF-Scope-Windows-x86_64.zip`** (`RF-Scope.exe`)
- **`RF-Scope-Linux-x86_64.tar.gz`** (`RF-Scope`)

To build locally:
- **Linux:** `./build_linux.sh`
- **Windows:** `build_windows.bat`

---

## Real Hardware Setup (Optional)

### RTL-SDR (Real Wideband RF Capture)
- **Linux (Debian/Ubuntu):** `sudo apt install rtl-sdr`
- **Windows:** Install Osmocom `librtlsdr` binaries and add them to `PATH`.
- Capture directly inside **RF Scope → Files & Hardware SDR** (Desktop Mode) or via CLI:
  ```bash
  python3 sdr_bridge.py capture --freq 433.92 --rate 250000 --sec 1.0 --label doorbell
  ```
  Then drag the generated `.cu8` file into RF Scope.

### TI CC1101 + ESP32 / Arduino Nano
1. Install **`SmartRC-CC1101-Driver-Lib`** (by LSatan) in the Arduino IDE Library Manager.
2. Wire your module **once** using the diagram in the **CC1101 Code & Wiring** tab:
   - **ESP32 DevKit V1 (3.3V native):** `VCC→3V3`, `GND→GND`, `MOSI→GPIO23`, `SCLK→GPIO18`, `MISO→GPIO19`, `GDO0→GPIO4`, `GDO2→GPIO2`, `CSN→GPIO5`.
   - **Arduino Nano (5V logic):** ⚠️ Power `VCC` from **3.3V ONLY (+10 µF capacitor)** — never 5V! Use a **5V→3.3V level shifter** (or 1 kΩ / 2 kΩ resistor divider) on `CSN (D10)`, `SCLK (D13)`, `MOSI (D11)`, and `GDO0 (D2)`.
3. Upload the generated `.ino` once and send commands over Serial (`115200` baud): `F 315.00`, `F 433.92`, `M 2`, `B 200`, `R`.
4. Optional serial monitor helper:
   ```bash
   pip install pyserial
   python3 sdr_bridge.py serial --port /dev/ttyUSB0 --freq 433.92   # Linux
   python3 sdr_bridge.py serial --port COM3 --freq 315.00             # Windows
   ```

---

## Running Tests

```bash
python3 -m unittest discover -s tests -v
node tests/test_dsp.mjs
```

---

## Safety & Legal Notice

RF Scope is intended strictly for **RF education, spectrum analysis, signal decoding, and testing your own authorized low-power ISM devices**. Respect your local radio regulations (e.g., WPC India ISM rules for `433.05–434.79 MHz` and `865–867 MHz`). Do not jam, privately intercept, or clone third-party security remotes or vehicle key fobs.

## License

MIT License — see [LICENSE](LICENSE).
