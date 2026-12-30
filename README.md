# RF Scope — Sub-GHz Spectrum Analyzer & CC1101 Workbench

[![Build & Test (Windows + Linux)](https://github.com/ankush10002/rf-scope/actions/workflows/build.yml/badge.svg)](https://github.com/ankush10002/rf-scope/actions/workflows/build.yml)
![Band](https://img.shields.io/badge/band-Sub--GHz%20300--928%20MHz-0284c7)
![Platform](https://img.shields.io/badge/platform-Windows%20%7C%20Linux-blue)
![Offline](https://img.shields.io/badge/dependencies-zero%20%7C%20100%25%20offline-brightgreen)
![License](https://img.shields.io/badge/license-MIT-informational)

**RF Scope** is a clean, 100% offline, cross-platform (**Windows** & **Linux**) **Sub-GHz (`300-928 MHz`)** spectrum analyzer, signal decoder, WAV/IQ recorder, and reusable **CC1101 (`ESP32` / `Arduino Nano`)** firmware generator.

Pure English interface with zero emojis, zero external CDN links, and zero required third-party Python packages.

---

## Screenshots

### Live Sub-GHz Spectrum Analyzer & Waterfall
![RF Scope Live Sub-GHz Spectrum Analyzer](docs/screenshots/01-live-spectrum.png)

### Deep Frequency Zoom (`4096 pt` FFT), `M1/M2` Delta Markers & Squelch Line
![RF Scope Spectrum Zoom and Markers](docs/screenshots/02-zoom-markers.png)

### Sub-GHz Signal Decoder (`433.92 MHz` Doorbell EV1527 Decode)
![RF Scope Sub-GHz Decoder](docs/screenshots/03-decoder-doorbell.png)

### CC1101 Two-Button Firmware & Wiring (`ESP32` & `Arduino Nano`)
![RF Scope CC1101 ESP32 Wiring and Firmware](docs/screenshots/04-cc1101-esp32.png)

![RF Scope CC1101 Arduino Nano Wiring and Shifters](docs/screenshots/05-cc1101-nano.png)

### Signal History & Light Theme
![RF Scope History Light Theme](docs/screenshots/06-history-light.png)

---

## How Hardware Works (Honest Prerequisite)

Software alone cannot detect radio signals in the air. Connect a receiver to scan real Sub-GHz frequencies:

- **RTL-SDR** (RX only, ~`300-928 MHz` via `rtl_sdr` CLI): tune to `433.92 MHz` (common ISM doorbell/sensor frequency — note: most remotes use `433.92 MHz`, not `443 MHz`) and watch the live continuous spectrum & waterfall.
- **HackRF One** (via `hackrf_transfer` CLI): live continuous IQ streaming (`cs8`).
- **TI CC1101 + ESP32 / Arduino Nano**: dedicated Sub-GHz transceiver (`300-348`, `387-464`, `779-928 MHz`) with SPI wiring diagram and reusable RX/TX bench firmware.

When no SDR is plugged in, **Demo Stream** mode simulates Sub-GHz noise and lets you inject realistic bursts (`Doorbell 433.92`, `Doorbell 315.00`, `Weather 2-FSK`, `Smart Outlet GFSK`, `PMR446 NFM`, `LoRa 865.06`, `EU 868`, `US 915`).

---

## Key Features

- **Live Sub-GHz Spectrum Analyzer (`Live Spectrum` tab):**
  - Continuous streaming spectrum + waterfall (`Demo Stream`, `RTL-SDR`, `HackRF One`).
  - Tuner controls: `300-928 MHz`, quick chips (`315`, `433.92`, `446.01`, `865.06`, `868.35`, `915 MHz`), sample rate (`250k / 500k / 1M / 2M`), RF gain, **Squelch threshold line**, Freeze, Peak Hold, **Auto-Capture**.
  - Deep **Frequency Zoom (`1x-32x`)**, mouse-wheel zoom, drag-to-pan, **`1024 / 2048 / 4096 pt` FFT**, and **`M1/M2` delta cursors** (`df`, `dP`).
  - Direct **Save `.wav`** (Stereo I/Q) and **Save `.cu8`** (RTL-SDR raw IQ) recording from the live buffer.
- **Signal Decoder (`Decoder` tab):**
  - Real client-side DSP: Welch PSD, **99% OBW**, `-3 dB / -10 dB / -20 dB` bandwidths, SNR, carrier offset, modulation classification (`OOK/ASK`, `2-FSK`, `GFSK`, `FM-NFM`, `LoRa CSS`), pulse-width timing, EV1527 Address/Key decode, binary bitstream, Time-Domain (`Envelope / I-Q / Inst. Freq`), and I/Q Constellation.
- **Reusable CC1101 Two-Button Firmware (`CC1101 Firmware` tab):**
  - One-time wiring diagram + pin table for **ESP32 DevKit V1 (3.3V native)** and **Arduino Nano (3.3V VCC + 5V-to-3.3V level shifters)** including **two physical push buttons (`BTN_RX` and `BTN_TX`)**.
  - Upload **once**: keep the exact same base sketch and update only the top `[ UPDATE ONLY THIS CONFIG BLOCK ]` — or retune live over USB Serial (`115200 baud`: `F 315.00`, `F 433.92`, `M 0|1|2`, `B <kHz>`, `R`, `T`).
  - Hold **`BTN_TX`** to transmit the configured own-device bench `TEST_PATTERN_HEX`; release to return immediately to RX.
  - Copyable **`arduino-cli`** compile & upload commands for both boards.
- **History & Multi-Format Export/Import:**
  - Search, filter, pin, rename/notes, side-by-side comparison, `.csv`, `.json`, `.txt`, `.cu8`, and `.wav` export/import.

---

## Quick Start (Windows & Linux)

### From Source (Python 3.9+, zero `pip install` needed)
- **Windows:** double-click `start.bat` (or run `py -3 rf_scope.py`)
- **Linux:**
  ```bash
  chmod +x start.sh
  ./start.sh
  ```

### Standalone Executables (GitHub Actions CI)
Download prebuilt **`RF-Scope-Windows-x86_64.zip`** (`RF-Scope.exe`) or **`RF-Scope-Linux-x86_64.tar.gz`** (`RF-Scope`) from the [Actions tab](https://github.com/ankush10002/rf-scope/actions).

### Optional Hardware Tools & Troubleshooting
- **Linux:** `sudo apt install rtl-sdr hackrf`
  - If `RTL-SDR` reports busy / `usb_claim_interface`: `sudo rmmod dvb_usb_rtl28xxu rtl2832`
  - If `HackRF` or `RTL-SDR` reports permission denied: install udev rules and add your user to `plugdev`.
- **Windows:** install Osmocom `librtlsdr` / `hackrf` (via Radioconda, PothosSDR, or official releases). RF Scope scans `PATH` and common install folders (`C:\Program Files\PothosSDR\bin`, `C:\Program Files\HackRF`, `radioconda\Library\bin`, `C:\hackrf`, `C:\rtl-sdr`, `C:\msys64\mingw64\bin`), or you can set a custom executable path directly in the **Live Spectrum** diagnostic banner (`Binary Path`).
  - Bind **HackRF One** (`Interface 0`) or **RTL-SDR** (`Bulk-In, Interface 0`) to **WinUSB** using **Zadig**, and close SDR# / SDR++ / HDSDR / URH before streaming.
  - Check hardware from CLI anytime: `python3 sdr_bridge.py probe`
- **Arduino Library:** install `SmartRC-CC1101-Driver-Lib` (by LSatan) in Arduino IDE or via `arduino-cli`.

---

## Running Tests

```bash
python3 -m unittest discover -s tests -v
node tests/test_dsp.mjs
```

---

## Security, Hardware & Compliance Note

RF Scope is designed for Sub-GHz RF education, spectrum analysis, signal decoding, and testing your own authorized low-power ISM devices (such as a fixed-code DIY doorbell or bench receiver). Modern vehicle key fobs use encrypted rolling codes (KeeLoq / AES), so static replay does not work on them. Do not intercept, jam, or transmit to third-party devices or security systems. Follow your regional radio regulations (e.g., India WPC rules for `433.05-434.79 MHz` and `865-867 MHz`).

## License

MIT License — see [LICENSE](LICENSE).
