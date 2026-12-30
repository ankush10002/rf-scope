import fs from "node:fs";
import path from "node:path";
import assert from "node:assert/strict";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const htmlPath = path.join(__dirname, "..", "web", "index.html");
const html = fs.readFileSync(htmlPath, "utf8");

// Ensure 100% offline: no external CDN script/style links
assert(!html.includes("https://www.gstatic.com"), "Found external gstatic CDN dependency!");
assert(!html.includes("https://cdn."), "Found external CDN dependency!");
assert(html.includes('href="styles.css"'), "Missing local styles.css link");

const scriptMatch = html.match(/<script>([\s\S]*?)<\/script>/);
assert(scriptMatch, "Inline script not found in web/index.html");
const code = scriptMatch[1];

// Syntax check full script
new Function(code);

// Verify all getElementById references exist in HTML
const idsInHtml = new Set([...html.matchAll(/id="([^"]+)"/g)].map((m) => m[1]));
const missingIds = [...new Set([...code.matchAll(/getElementById\("([^"]+)"\)/g)].map((m) => m[1]))]
  .filter((id) => !idsInHtml.has(id));
assert.deepEqual(missingIds, [], `Missing DOM IDs: ${missingIds.join(", ")}`);

// Extract DSP core
const dspCode = code.slice(code.indexOf("const DEVICES = ["), code.indexOf("// 7. WEB AUDIO"))
  + "\nreturn { DEVICES, synthesizeIQ, analyzeIQ, encodeCU8, encodeStereoWAV, decodeWAV };";
const dsp = new Function(dspCode)();

let totalChecks = 0;
for (const fftSz of [1024, 2048, 4096]) {
  for (const dev of dsp.DEVICES) {
    const synth = dsp.synthesizeIQ(dev);
    const res = dsp.analyzeIQ(synth.I, synth.Q, synth.fs, synth.fcHz, { fftSize: fftSz });
    const expected = dev.mod === "OOK" ? "OOK / ASK" : (dev.mod === "LoRa" ? "LoRa CSS" : dev.mod);
    assert.equal(res.modType, expected, `[FFT ${fftSz}] ${dev.id}: expected ${expected}, got ${res.modType}`);
    assert.equal(res.waterfall[0]?.length, 256, `Expected 256 waterfall bins for ${dev.id}`);
    if (dev.id === "doorbell") assert.equal(res.decodedHex, "0x5A9C31", "Doorbell 433 hex mismatch");
    if (dev.id === "doorbell315") assert.equal(res.decodedHex, "0x7C2E14", "Doorbell 315 hex mismatch");
    if (dev.id === "keyfob") assert.equal(res.decodedHex, "0x9E4B27D1", "Keyfob hex mismatch");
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

// Verify CC1101 code generator & band checks
const mcuCode = code.slice(code.indexOf("const CC1101_PINS = {"), code.indexOf("function renderMcuPanel()"))
  + "\nreturn { CC1101_PINS, getCc1101BandInfo, buildCc1101Sketch };";
const mcu = new Function("getThemeColors", mcuCode)(() => ({
  error: "#f00", muted: "#888", c1: "#00f", c2: "#0f0", c3: "#fa0", c4: "#f0f",
  primary: "#06f", bg: "#000", fg: "#fff", warning: "#fa0",
}));
assert.equal(mcu.getCc1101BandInfo(315).ok, true);
assert.equal(mcu.getCc1101BandInfo(433.92).ok, true);
assert.equal(mcu.getCc1101BandInfo(865.06).ok, true);
assert.equal(mcu.getCc1101BandInfo(121.5).ok, false);
assert(mcu.buildCc1101Sketch({
  boardKey: "esp32", freqMHz: 315, modMode: 2, modName: "ASK/OOK", rxBwKHz: 200,
  devKHz: 0, drKbps: 0.71, pulseUs: 350, patternHex: "7C2E14", enableTx: false,
  signalLabel: "Doorbell 315", isBandOk: true,
}).includes("setSpiPin(18, 19, 23, 5)"));
assert(mcu.buildCc1101Sketch({
  boardKey: "nano", freqMHz: 433.92, modMode: 2, modName: "ASK/OOK", rxBwKHz: 180,
  devKHz: 0, drKbps: 0.78, pulseUs: 320, patternHex: "5A9C31", enableTx: true,
  signalLabel: "Doorbell 433", isBandOk: true,
}).includes("setSpiPin(13, 12, 11, 10)"));

console.log(`ALL DSP & CC1101 TESTS PASSED (${totalChecks} FFT matrix checks + CU8/WAV roundtrip + CC1101)`);
