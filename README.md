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
  - Continuous streaming spectrum + waterfall (`Demo Stream`, `RTL-SDR`, `HackRF One`) with **Power Min / Max** dynamic-range sliders.
  - Tuner controls: `300-928 MHz`, quick chips (`315`, `433.92`, `446.01`, `865.06`, `868.35`, `915 MHz`), sample rate (`250k / 500k / 1M / 2M / 4M / 8M / 10M / 20M`), RF/LNA/VGA/AMP gain controls, **Squelch threshold line**, Freeze, Peak Hold, **Auto-Capture**.
  - **Live Protocol Sniffer:** rolling table logging every decoded burst above squelch with one-click open in Decoder.
  - Deep **Frequency Zoom (`1x-32x`)**, mouse-wheel zoom, drag-to-pan, **`1024 / 2048 / 4096 pt` FFT**, and **`M1/M2` delta cursors** (`df`, `dP`).
  - Direct **Save `.wav`** (Stereo I/Q) and **Save `.cu8`** (RTL-SDR raw IQ) recording from the live buffer.
- **Spectrogram & Derived Signal Inspector (`Inspector` tab — clean-room):**
  - Interactive spectrogram with **FFT size** (`128-1024`), **Power Min / Max**, time **Zoom / Pan**, and **draggable Bandpass Channel Filter** (complex frequency shift + low-pass filter to isolate one channel inside wide HackRF captures).
  - Stacked synchronized plots: **Spectrogram**, **Amplitude Demod**, **Frequency Demod**, **Phase Demod**, and **Raw I/Q**.
  - **Multi-Symbol Time Cursors:** drag start/end boundaries, set `Symbols` count, read exact `Period`, `Rate`, `Symbol Period`, and `Symbol Rate`, slice symbols directly into the Decoding Chain, and export filtered `.wav`/`.cu8` time slices.
  - Supports **SigMF (`.sigmf-meta` + `.sigmf-data`)**, `.cs16`, `.cs8`, `.cu8`, `.cf32`, `.cf64`, and `.wav` with zero-RAM chunk slicing for multi-GB captures.
- **Signal Decoder, Decoding Chain & Multi-Burst Bit Diff (`Decoder & Chain` tab):**
  - Real client-side DSP: Welch PSD, **99% OBW**, `-3 dB / -10 dB / -20 dB` bandwidths, SNR, carrier offset, modulation classification (`OOK/ASK`, `2-FSK`, `GFSK`, `FM-NFM`, `LoRa CSS`), pulse-width timing, EV1527 Address/Key decode, Time-Domain (`Envelope / I-Q / Inst. Freq`), and I/Q Constellation.
  - **Decoding Chain:** stackable transforms — `Invert`, `Differential`, `NRZ-I`, `Manchester` (with error count), and **TI CC1101 DN504 9-bit LFSR Data Whitening** — plus live hex, ASCII, XOR checksum, and CRC-8.
  - **Multi-Burst Bit Diff & Field Labels:** align repeated bursts, highlight changing bit columns (Key / Counter / CRC) vs constant bits, and attach named bit-range labels persisted in `localStorage`.
- **Separate Receive & Authorized Bench Test TX (`RX / Test TX` tab):**
  - Dedicated **Receive (RX)** console (start/stop, source select, buffer export, jump to Inspector).
  - **Authorized Bench Test TX:** transmits only freshly synthesized, bounded (`<= 0.50 s`, RF amp OFF, TX gain `0-24 dB`) `CW / OOK / 2-FSK` user-defined `TEST_PATTERN_HEX` frames strictly within standard Sub-GHz ISM bands (`433.05-434.79`, `865-867`, `868-868.6`, `902-928 MHz`) for testing your own bench receiver or dummy load. **Raw replay of intercepted airwave IQ is intentionally disabled.**
- **Reusable CC1101 Two-Button Firmware (`CC1101 Firmware` tab):**
  - One-time wiring diagram + pin table for **ESP32 DevKit V1 (3.3V native)** and **Arduino Nano (3.3V VCC + 5V-to-3.3V level shifters)** including **two physical push buttons (`BTN_RX` and `BTN_TX`)**.
  - Upload **once**: keep the exact same base sketch and update only the top `[ UPDATE ONLY THIS CONFIG BLOCK ]` — or retune live over USB Serial (`115200 baud`: `F 315.00`, `F 433.92`, `M 0|1|2`, `B <kHz>`, `R`, `T`).
  - Copyable **`arduino-cli`** compile & upload commands for both boards.
- **History & Multi-Format Export/Import:**
  - Search, filter, pin, rename/notes, side-by-side comparison, `.csv`, `.json`, `.txt`, `.cu8`, `.cs8`, `.cs16`, `.cf32`, `.cf64`, `.sigmf`, and `.wav`.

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

RF Scope v4.0 is a clean-room MIT-licensed implementation inspired by standard SDR inspection and protocol analysis workflows (zero GPL source code copied). It is designed for Sub-GHz RF education, spectrum analysis, signal decoding, and testing your own authorized low-power ISM devices (such as a fixed-code DIY doorbell or dummy-loaded bench receiver). Raw IQ replay of intercepted transmissions is disabled, and modern vehicle key fobs use encrypted rolling codes (KeeLoq / AES). Follow your regional radio regulations (e.g., India WPC rules for `433.05-434.79 MHz` and `865-867 MHz`).

## License

MIT License — see [LICENSE](LICENSE).
