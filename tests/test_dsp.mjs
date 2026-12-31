import fs from "node:fs";
import path from "node:path";
import assert from "node:assert/strict";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const root = path.join(__dirname, "..");
const html = fs.readFileSync(path.join(root, "web", "index.html"), "utf8");

// Enforce 100% offline + English-only + zero-emoji policy across core source files
const devanagariRe = /[\u0900-\u097F]/;
const emojiRe = /[\u{1F300}-\u{1FAFF}\u{2600}-\u{27BF}]/u;
for (const rel of ["web/index.html", "web/styles.css", "rf_scope.py", "sdr_bridge.py", "README.md"]) {
  const txt = fs.readFileSync(path.join(root, rel), "utf8");
  assert(!devanagariRe.test(txt), `Found Devanagari/Hindi characters in ${rel}`);
  assert(!emojiRe.test(txt), `Found emoji character in ${rel}`);
}

assert(!html.includes("https://www.gstatic.com"), "Found external CDN dependency");
assert(!html.includes("https://cdn."), "Found external CDN dependency");
assert(html.includes('href="styles.css"'), "Missing local styles.css link");

const scriptMatch = html.match(/<script>([\s\S]*?)<\/script>/);
assert(scriptMatch, "Inline script not found");
const code = scriptMatch[1];
new Function(code);

// Verify all getElementById references exist in HTML
const idsInHtml = new Set([...html.matchAll(/id="([^"]+)"/g)].map((m) => m[1]));
const missingIds = [...new Set([...code.matchAll(/getElementById\("([^"]+)"\)/g)].map((m) => m[1]))]
  .filter((id) => !idsInHtml.has(id));
assert.deepEqual(missingIds, [], `Missing DOM IDs: ${missingIds.join(", ")}`);

// Extract DSP core
const dspCode = code.slice(code.indexOf("const DEVICES = ["), code.indexOf("// 5. STATE"))
  + "\nreturn { DEVICES, synthesizeIQ, analyzeIQ, encodeCU8, encodeStereoWAV, decodeWAV };";
const dsp = new Function(dspCode)();

// Ensure every preset is strictly Sub-GHz (300 - 928 MHz) and no keyfob replay preset exists
for (const dev of dsp.DEVICES) {
  assert(dev.fcHz >= 300e6 && dev.fcHz <= 928e6, `Preset ${dev.id} outside Sub-GHz range`);
  assert(!/keyfob|key fob/i.test(dev.id + " " + dev.name), `Unexpected key fob preset ${dev.id}`);
}

let totalChecks = 0;
for (const fftSz of [1024, 2048, 4096]) {
  for (const dev of dsp.DEVICES) {
    const s = dsp.synthesizeIQ(dev);
    const r = dsp.analyzeIQ(s.I, s.Q, s.fs, s.fcHz, { fftSize: fftSz });
    const exp = dev.mod === "OOK" ? "OOK / ASK" : (dev.mod === "LoRa" ? "LoRa CSS" : dev.mod);
    assert.equal(r.modType, exp, `[FFT ${fftSz}] ${dev.id}: expected ${exp}, got ${r.modType}`);
    if (dev.id === "doorbell433") assert.equal(r.decodedHex, "0x5A9C31", "Doorbell 433 hex mismatch");
    if (dev.id === "doorbell315") assert.equal(r.decodedHex, "0x7C2E14", "Doorbell 315 hex mismatch");
    totalChecks++;
  }
}

// CU8 and Stereo WAV roundtrips
const db = dsp.synthesizeIQ(dsp.DEVICES[0]);
const cu8 = dsp.encodeCU8(db.I, db.Q);
const rI = new Float32Array(cu8.length / 2);
const rQ = new Float32Array(cu8.length / 2);
for (let i = 0; i < rI.length; i++) {
  rI[i] = (cu8[i * 2] - 127.5) / 127.5;
  rQ[i] = (cu8[i * 2 + 1] - 127.5) / 127.5;
}
assert.equal(dsp.analyzeIQ(rI, rQ, db.fs, db.fcHz).decodedHex, "0x5A9C31", "CU8 roundtrip failed");

const wav = dsp.encodeStereoWAV(db.I, db.Q, db.fs);
const wv = dsp.decodeWAV(wav.buffer);
assert.equal(dsp.analyzeIQ(wv.I, wv.Q, wv.fs, db.fcHz).decodedHex, "0x5A9C31", "WAV roundtrip failed");

// CC1101 code generator & two-button pin checks
const mcuCode = code.slice(code.indexOf("const CC1101_PINS = {"), code.indexOf("function renderMcuPanel()"))
  + "\nreturn { CC1101_PINS, getCcBand, buildSketch };";
const mcu = new Function("themeColors", mcuCode)(() => ({
  bg: "#000", surf: "#111", border: "#333", fg: "#fff", muted: "#888",
  c1: "#38bdf8", c2: "#22c55e", c3: "#f59e0b", c4: "#ef4444",
}));
assert.equal(mcu.getCcBand(315).ok, true);
assert.equal(mcu.getCcBand(433.92).ok, true);
assert.equal(mcu.getCcBand(865.06).ok, true);
assert.equal(mcu.getCcBand(121.5).ok, false);

const esp = mcu.buildSketch({
  boardKey: "esp32", freqMHz: 433.92, modMode: 2, modName: "ASK/OOK", rxBwKHz: 180,
  devKHz: 0, drKbps: 0.78, pulseUs: 320, patternHex: "5A9C31", enableTx: true,
});
assert(esp.includes("setSpiPin(18, 19, 23, 5)"));
assert(esp.includes("#define BTN_RX_PIN        25"));
assert(esp.includes("#define BTN_TX_PIN        26"));
assert(esp.includes("ENABLE_BTN_TX  = true"));

const nano = mcu.buildSketch({
  boardKey: "nano", freqMHz: 315.0, modMode: 2, modName: "ASK/OOK", rxBwKHz: 180,
  devKHz: 0, drKbps: 0.71, pulseUs: 350, patternHex: "7C2E14", enableTx: false,
});
assert(nano.includes("setSpiPin(13, 12, 11, 10)"));
assert(nano.includes("#define BTN_RX_PIN        4"));
assert(nano.includes("#define BTN_TX_PIN        5"));
assert(nano.includes("ENABLE_BTN_TX  = false"));

// v4.0 Inspector, SigMF & Decoding Chain pure checks
const v4Code = code.slice(code.indexOf("function parseSigmfDatatype("), code.indexOf("// 5. STATE"))
  + "\nreturn { parseSigmfDatatype, decodeRawIQBuffer, formatFromFilename, applyBandpassFilter, cc1101WhitenBytes, bitsToBytes, bytesToBits, crc8Bytes, applyDecodingChain };";
const v4 = new Function(v4Code)();

assert.deepEqual(v4.parseSigmfDatatype("ci16_le"), { fmt: "cs16", bps: 4 });
assert.deepEqual(v4.parseSigmfDatatype("cf64_le"), { fmt: "cf64", bps: 16 });
assert.deepEqual(v4.parseSigmfDatatype("cu8"), { fmt: "cu8", bps: 2 });
assert.deepEqual(v4.formatFromFilename("capture.cs16"), { fmt: "cs16", bps: 4 });
assert.deepEqual(v4.formatFromFilename("capture.cf64"), { fmt: "cf64", bps: 16 });

// Raw CS16 and CF64 decode checks
const cs16Buf = new ArrayBuffer(8);
const dv16 = new DataView(cs16Buf);
dv16.setInt16(0, 16384, true); dv16.setInt16(2, -16384, true);
dv16.setInt16(4, 0, true); dv16.setInt16(6, 32767, true);
const d16 = v4.decodeRawIQBuffer(cs16Buf, "cs16", 10);
assert.equal(d16.I.length, 2);
assert(Math.abs(d16.I[0] - 0.5) < 0.001 && Math.abs(d16.Q[0] + 0.5) < 0.001);

const cf64Buf = new ArrayBuffer(16);
const dv64 = new DataView(cf64Buf);
dv64.setFloat64(0, 0.25, true); dv64.setFloat64(8, -0.75, true);
const d64 = v4.decodeRawIQBuffer(cf64Buf, "cf64", 10);
assert.equal(d64.I[0], 0.25); assert.equal(d64.Q[0], -0.75);

// Bandpass filter smoke check
const filt = v4.applyBandpassFilter(db.I.slice(0, 2048), db.Q.slice(0, 2048), db.fs, 2400, 40000);
assert.equal(filt.I.length, 2048);

// Decoding chain checks (Invert, Diff, Manchester, CC1101 PN9 self-inverse whitening)
assert.equal(v4.applyDecodingChain("101100", ["invert"]).bits, "010011");
assert.equal(v4.applyDecodingChain("100110", ["manchester"]).bits, "101");
assert.equal(v4.applyDecodingChain("10110011", ["invert", "invert"]).bits, "10110011");
const rawBits = v4.bytesToBits(new Uint8Array([0x5A, 0x9C, 0x31, 0x0F]));
const whitened = v4.applyDecodingChain(rawBits, ["cc1101"]);
const restored = v4.applyDecodingChain(whitened.bits, ["cc1101"]);
assert.equal(restored.hex, "0x5A9C310F", "CC1101 PN9 whitening roundtrip failed");

console.log(`ALL V4 TESTS PASSED (${totalChecks} Sub-GHz FFT + zero-Hindi/zero-emoji + CU8/WAV + CC1101 + Inspector/SigMF/Chains)`);
