/* PROTOTYPE ONLY. The cathedral around the window. Everything here is painted once and then only shown. */
"use strict";
const sheet = (w, h) => { const c = document.createElement("canvas"); c.width = Math.max(1, Math.round(w)); c.height = Math.max(1, Math.round(h)); return c; };
const stone = (light, warm = 1, alpha = 1) => `rgba(${[118, 104 - 4 * (warm - 1), 88 - 14 * (warm - 1)].map((v) => clamp(v * light, 0, 255) | 0)},${alpha})`;

/** Uneven, streaky glass with small bubbles. Grey: laid over the colours. */
function glassGrain(size) {
  const c = sheet(size, size), g = c.getContext("2d"), r = randomFrom("fedcba9876543210".repeat(4)); g.fillStyle = "#808080"; g.fillRect(0, 0, size, size); g.filter = `blur(${size / 170}px)`;
  for (let i = 0; i < 620; i++) { const x = r() * size, y = r() * size, l = size * r.range(.03, .16), a = r.range(-.5, .5) + (i % 3 ? 0 : 1.4); g.strokeStyle = r() < .5 ? "#ffffff30" : "#00000038"; g.lineWidth = size * r.range(.002, .011); g.beginPath(); g.moveTo(x, y); g.quadraticCurveTo(x + l * Math.cos(a) * .5 + r.range(-9, 9), y + l * Math.sin(a) * .5, x + l * Math.cos(a), y + l * Math.sin(a)); g.stroke(); } g.filter = "none";
  for (let i = 0; i < 340; i++) { g.fillStyle = r() < .6 ? "#ffffff66" : "#00000055"; g.beginPath(); g.arc(r() * size, r() * size, size * r.range(.0006, .0022), 0, TURN); g.fill(); } return c;
}

/** s: {x, y, r: the window; floor: height where the floor begins}. Night with a few candles, or dawn. */
function paintNave(g, W, H, s, dawn = false) {
  const r = randomFrom("a5c3".repeat(16)), row = H * .052;
  for (let j = 0, y = -4; y < s.floor + row; j++, y += row) for (let x = -r() * row * 2; x < W;) { const w = row * r.range(1.5, 2.6); g.fillStyle = stone(r.range(.36, .47), 1.3); g.fillRect(x, y, w, row); g.fillStyle = stone(.58, 1.3, .5); g.fillRect(x + 2, y + 1.5, w - 3, 1.6); g.fillStyle = "#0b0807c0"; g.fillRect(x, y + row - 1.6, w, 1.8); g.fillRect(x + w - 1.6, y, 1.8, row); x += w; }
  // Blind arches under the window.
  const top = s.y + s.r * 1.13, high = s.floor - top, wide = Math.max(high * .62, 16); g.fillStyle = "#120d0a"; g.strokeStyle = stone(.66, 1.4); g.lineWidth = Math.max(1.5, high * .05);
  for (let x = s.x - Math.round(W / wide) * wide; x < W + wide; x += wide) { g.beginPath(); g.moveTo(x + wide * .14, s.floor); g.lineTo(x + wide * .14, top + high * .5); g.quadraticCurveTo(x + wide * .16, top + high * .22, x + wide / 2, top + high * .08); g.quadraticCurveTo(x + wide * .84, top + high * .22, x + wide * .86, top + high * .5); g.lineTo(x + wide * .86, s.floor); g.fill(); g.stroke(); }
  // The deep round frame.
  for (let k = 9; k >= 0; k--) { const q = s.r * (1.10 + k * .021); g.fillStyle = stone(k % 3 === 0 ? .70 : k % 3 === 1 ? .30 : .48, 1.35); g.beginPath(); g.arc(s.x, s.y, q, 0, TURN); g.fill(); }
  // The floor: stone tiles, running towards us.
  const gone = s.y + s.r * .55, deep = H - s.floor; g.save(); g.beginPath(); g.rect(0, s.floor, W, deep + 4); g.clip(); const lines = Array.from({ length: 12 }, (_, i) => s.floor + deep * Math.pow(i / 10, 1.9));
  for (let i = 0; i < 11; i++) for (let k = -16; k < 16; k++) { const at_ = (y, q) => s.x + q * s.r * .42 * (y - gone) / (s.floor - gone), y0 = lines[i], y1 = lines[i + 1] + 1; g.fillStyle = stone((i + k) % 2 ? .40 + r() * .05 : .26 + r() * .04, 1.3); g.beginPath(); g.moveTo(at_(y0, k), y0); g.lineTo(at_(y0, k + 1), y0); g.lineTo(at_(y1, k + 1), y1); g.lineTo(at_(y1, k), y1); g.fill(); g.strokeStyle = "#0a0706"; g.lineWidth = 1.2; g.stroke(); } g.restore();
  // Bundles of pillars and the ribs of the vault.
  const pillar = (x, w, foot) => { for (const [d, q] of [[-.36, .34], [.36, .34], [-.17, .42], [.17, .42], [0, .46]]) { const a = x + d * w - q * w / 2, b = a + q * w, l = g.createLinearGradient(a, 0, b, 0), f = x < s.x ? [.24, .52, .92, .34] : [.34, .92, .52, .24]; f.forEach((v, i) => l.addColorStop(i / 3, stone(v, 1.4))); g.fillStyle = l; g.fillRect(a, -5, q * w, foot + 5); } g.fillStyle = stone(.5, 1.4); g.fillRect(x - w * .62, foot - w * .30, w * 1.24, w * .30); g.fillStyle = stone(.8, 1.4); g.fillRect(x - w * .62, foot - w * .30, w * 1.24, 2.5); };
  const span = Math.max(s.r * 1.55, W * .27); for (const m of [-1, 1]) { g.lineCap = "round"; for (const [w, v] of [[.10, .2], [.075, .62], [.03, .9]]) { g.strokeStyle = stone(v, 1.35); g.lineWidth = s.r * w; g.beginPath(); g.moveTo(s.x + m * span, s.y - s.r * .5); g.quadraticCurveTo(s.x + m * span * .92, s.y - s.r * 1.2, s.x, s.y - s.r * 1.62); g.stroke(); } }
  for (const m of [-1, 1]) { pillar(s.x + m * span, s.r * .24, s.floor + deep * .18); pillar(s.x + m * span * 1.52, s.r * .40, s.floor + deep * .75); }
  // Candle light from below, darkness above.
  const dark = g.createLinearGradient(0, 0, 0, H); for (const [k, night, day] of [[0, "#050407d8", "#0a070a96"], [.55, "#07050690", "#1009064a"], [1, "#08050470", "#0b070540"]]) dark.addColorStop(k, dawn ? day : night); g.fillStyle = dark; g.fillRect(0, 0, W, H);
  g.globalCompositeOperation = "screen"; for (const m of [-1, 1]) for (const k of [0, 1, 2]) { const x = s.x + m * (span * .86 - k * s.r * .10), y = s.floor + deep * .10 - k * 3, h = s.r * (.10 + .04 * ((k * 2) % 3)), glow = g.createRadialGradient(x, y - h, 0, x, y - h, s.r * 1.25); glow.addColorStop(0, "#ffb35a70"); glow.addColorStop(.12, "#ff9a4033"); glow.addColorStop(1, "#ff8a3000"); g.fillStyle = glow; g.fillRect(0, 0, W, H); }
  g.globalCompositeOperation = "source-over"; for (const m of [-1, 1]) for (const k of [0, 1, 2]) { const x = s.x + m * (span * .86 - k * s.r * .10), y = s.floor + deep * .10 - k * 3, h = s.r * (.10 + .04 * ((k * 2) % 3)), w = s.r * .030; g.fillStyle = "#d8c7a2"; g.fillRect(x - w / 2, y - h + w, w, h); g.fillStyle = "#fff0c0"; g.beginPath(); g.ellipse(x, y - h, w * .34, w * .95, 0, 0, TURN); g.fill(); }
}

/** The light that the finished window throws: through the air and over the floor. art: picture of the round window. */
function paintLight(g, W, H, s, art, strength = 1) {
  const small = sheet(300, 300), q = small.getContext("2d"); q.filter = "blur(2px) saturate(1.5)"; q.drawImage(art, 0, 0, 300, 300);
  // Exposure, as in a camera: a pale window must not burn out, a dark one must still be seen.
  const d = q.getImageData(60, 60, 180, 180).data; let sum = 0; for (let i = 0; i < d.length; i += 16) sum += d[i] * .3 + d[i + 1] * .59 + d[i + 2] * .11; strength *= clamp(118 / (sum / (d.length / 16)), .5, 1.6); 
  const glow = g.createRadialGradient(s.x, s.y, s.r * .9, s.x, s.y, s.r * 2.7); glow.addColorStop(0, "#ffdf9f66"); glow.addColorStop(.4, "#ffcf8026"); glow.addColorStop(1, "#ffc27000"); g.fillStyle = glow; g.fillRect(0, 0, W, H);
  g.globalCompositeOperation = "screen"; const steps = 40; for (let i = 2; i < steps; i++) { const t = i / steps, d = 2 * s.r * (1 + t * 1.7); g.globalAlpha = .075 * strength * (1 - t * .7); g.drawImage(small, s.x - s.r * 2.1 * t - d / 2, s.y + (H - s.y) * 1.1 * t - d / 2, d, d); }
  const deep = H - s.floor, step = 1.5; for (let y = s.floor; y < H; y += step) { const t = (y - s.floor) / deep, w = 2 * s.r * (1.05 + 1.5 * t); g.globalAlpha = Math.min(1, .80 * strength) * (1 - .2 * t) * smooth(t * 6); g.drawImage(small, 0, 299 * (1 - t), 300, 1.4, s.x - s.r * .9 * t - w / 2, y, w, step + .4); }
  g.globalAlpha = 1; g.globalCompositeOperation = "source-over";
}
