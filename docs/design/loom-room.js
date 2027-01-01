/*
 * The weaving workshop and the wooden parts of the loom. Everything here is painted once
 * for a screen size and then used as a picture.
 */
"use strict";

const seeded = (seed) => () => { seed = (seed * 16807) % 2147483647; return seed / 2147483647; };
function newCanvas(w, h) { const c = document.createElement("canvas"); c.width = Math.max(1, Math.round(w)); c.height = Math.max(1, Math.round(h)); return c; }
const tone = ([r, g, b], k, a = 1) => `rgba(${r * k | 0},${g * k | 0},${b * k | 0},${a})`;

/* ---------- small things with exact light, pixel by pixel ---------- */
const hash2 = (x, y) => { const v = Math.sin(x * 127.1 + y * 311.7) * 43758.5453; return v - Math.floor(v); };
function grainNoise(x, y) { const i = Math.floor(x), j = Math.floor(y), u = smooth(x - i), v = smooth(y - j); return mix(mix(hash2(i, j), hash2(i + 1, j), u), mix(hash2(i, j + 1), hash2(i + 1, j + 1), u), v); }
const wood = (x, y, k = 1) => (.66 + .42 * grainNoise(x * .02, y * .36) + .26 * grainNoise(x * .06, y * 1.5)) * k;
/** f(x, y, u, v) -> [r, g, b, alpha]; u and v run from -1 to 1. */
function pixels(w, h, scale, f) {
  const c = newCanvas(w * scale, h * scale), g = c.getContext("2d"), image = g.createImageData(c.width, c.height);
  for (let j = 0; j < c.height; j++) for (let i = 0; i < c.width; i++) { const p = f(i / scale, j / scale, (i + .5) / c.width * 2 - 1, (j + .5) / c.height * 2 - 1), o = (j * c.width + i) * 4; image.data[o] = p[0]; image.data[o + 1] = p[1]; image.data[o + 2] = p[2]; image.data[o + 3] = p[3] * 255; }
  g.putImageData(image, 0, 0); return c;
}
const OAK = [128, 78, 42];
const beamPicture = (w, h, scale, dark = 1) => pixels(w, h, scale, (x, y, u, v) => { const k = wood(x, y) * dark * (.92 - .34 * v - .5 * Math.max(0, Math.abs(v) - .82) * 4) * (1.12 - .3 * (u + 1) / 2); return [OAK[0] * k, OAK[1] * k, OAK[2] * k, 1]; });
const postPicture = (w, h, scale) => pixels(w, h, scale, (x, y, u) => { const k = wood(y, x) * (.95 - .42 * u); return [OAK[0] * k, OAK[1] * k, OAK[2] * k, 1]; });
/** The reed: a heavy bar, and steel wires that stand between the warp threads. */
const reedPicture = (w, h, scale) => pixels(w, h, scale, (x, y, u, v) => {
  if (v < -.34 || v > .86) { const top = v < 0 ? (v + 1) / .66 * 2 - 1 : 0, k = wood(x, y + 30) * (1.12 - .42 * top); return [OAK[0] * k, OAK[1] * k, OAK[2] * k, 1]; }
  const p = x % 5.4 / 5.4 - .5; return Math.abs(p) < .2 ? [150 - 180 * p, 146 - 180 * p, 140 - 180 * p, .8] : [0, 0, 0, 0];
});
const shuttlePicture = (w, h, scale, dye) => pixels(w, h, scale, (x, y, u, v) => {
  const body = 1 - Math.abs(u) ** 2.6, e = Math.abs(v) / Math.max(body, .001), alpha = clamp((1 - e) * body * h * scale * .5 + .5); if (alpha <= 0) return [0, 0, 0, 0];
  const p = u / .5, q = v / .5, slot = p ** 4 + q ** 4; let c = [176, 112, 58], k = wood(x * 1.6 + 9, y * 1.6) * (1.02 - .5 * v / Math.max(body, .15) - .16 * u);
  if (slot < 1) { c = [26, 18, 12]; k = 1; if (Math.abs(q) < .78 && Math.abs(p) < .92) { c = dye; k = (1.02 - .5 * q) * (.86 + .2 * Math.sin(x * 2.1)); } }
  if (Math.abs(u) > .94) { c = [200, 190, 175]; k = .9 - .4 * v; } return [c[0] * k, c[1] * k, c[2] * k, alpha];
});
const shadowPicture = (w, h) => { const c = newCanvas(w + 24, h + 24), g = c.getContext("2d"); g.filter = "blur(5px)"; g.fillStyle = "#000"; g.beginPath(); g.ellipse(w / 2 + 12, h / 2 + 12, w * .45, h * .42, 0, 0, 7); g.fill(); return c; };
/** One of several turns of a bobbin. Shown one after the other, the bobbin turns. */
const bobbinPicture = (w, h, scale, dye, turn) => pixels(w, h, scale, (x, y, u, v) => {
  const cap = Math.abs(v) > .8, b = u / (cap ? .98 : .8); if (Math.abs(b) > 1) return [0, 0, 0, 0]; const round = Math.sqrt(1 - b * b) * .62 + .34 - b * .34;
  if (cap) { const k = wood(y, x) * round * 1.25; return [OAK[0] * 1.25 * k, OAK[1] * 1.25 * k, OAK[2] * 1.25 * k, 1]; }
  const k = round * 1.08 * (.86 + .2 * Math.sin(y * 1.9 + b * 1.3) + .12 * Math.sin(y * .3 + Math.asin(clamp(b, -1, 1)) * 1.2 + turn * 6.2832)); return [dye[0] * k, dye[1] * k, dye[2] * k, 1];
});

/* ---------- the room ---------- */
const YARN = [[150, 60, 52], [186, 128, 56], [58, 84, 122], [120, 96, 70], [84, 104, 84], [168, 150, 124], [122, 58, 72], [70, 92, 104], [176, 104, 60], [142, 128, 96]];
function yarnBall(g, x, y, r, c, rand) {
  const light = g.createRadialGradient(x - r * .4, y - r * .5, r * .1, x, y, r); light.addColorStop(0, tone(c, 1.25)); light.addColorStop(.55, tone(c, .72)); light.addColorStop(1, tone(c, .2));
  g.fillStyle = light; g.beginPath(); g.arc(x, y, r, 0, 7); g.fill(); g.save(); g.clip(); g.lineWidth = Math.max(.8, r * .05);
  for (let k = 0; k < 3; k++) { const a = rand() * 3; for (let i = -4; i <= 4; i++) { g.strokeStyle = tone(c, i % 2 ? 1.3 : .35, .32); g.beginPath(); g.ellipse(x + Math.cos(a) * i * r * .2, y + Math.sin(a) * i * r * .2, r * .3, r * 1.05, a, 0, 7); g.stroke(); } } g.restore();
}
function yarnCone(g, x, y, w, h, c) {
  const light = g.createLinearGradient(x - w / 2, 0, x + w / 2, 0); light.addColorStop(0, tone(c, .8)); light.addColorStop(.3, tone(c, 1.15)); light.addColorStop(1, tone(c, .22)); g.fillStyle = light;
  g.beginPath(); g.moveTo(x - w * .5, y); g.lineTo(x - w * .28, y - h); g.lineTo(x + w * .28, y - h); g.lineTo(x + w * .5, y); g.fill();
  g.strokeStyle = tone(c, .25, .4); g.lineWidth = 1; for (let k = 1; k < 9; k++) { const t = k / 9, half = mix(.5, .28, t) * w; g.beginPath(); g.moveTo(x - half, y - h * t); g.lineTo(x + half, y - h * t + 2); g.stroke(); }
}
function skeins(g, x, y, w, h, rand) {
  const n = 4; for (let k = 0; k < n; k++) { const c = YARN[Math.floor(rand() * YARN.length)], t = h / n, light = g.createLinearGradient(0, y - t * (k + 1), 0, y - t * k); light.addColorStop(0, tone(c, 1.05)); light.addColorStop(1, tone(c, .3)); g.fillStyle = light; g.beginPath(); g.roundRect(x - w / 2 + rand() * 4, y - t * (k + 1), w, t * .94, t * .45); g.fill(); }
}
function shelf(g, x0, x1, y, h, rand, W) {
  let x = x0 + W * .012;
  while (x < x1 - W * .03) { const w = W * (.026 + rand() * .018), c = YARN[Math.floor(rand() * YARN.length)], kind = rand(); if (kind < .4) yarnCone(g, x + w / 2, y, w, h * (.62 + rand() * .2), c); else if (kind < .7) { yarnBall(g, x + w / 2, y - w * .5, w * .52, c, rand); if (rand() < .5) yarnBall(g, x + w * .55, y - w * 1.35, w * .42, YARN[Math.floor(rand() * YARN.length)], rand); } else if (kind < .93) skeins(g, x + w / 2, y, w * 1.1, h * .6, rand); x += w * 1.2; }
  const board = g.createLinearGradient(0, y, 0, y + h * .1); board.addColorStop(0, "#6d4526"); board.addColorStop(.35, "#40260f"); board.addColorStop(1, "#1c0f06"); g.fillStyle = board; g.fillRect(x0, y, x1 - x0, h * .085);
  g.fillStyle = "#00000055"; g.fillRect(x0, y + h * .085, x1 - x0, h * .1);
}

/** Paints into g, W x H. Far things are painted small and blurred, which gives the depth. */
function paintRoom(g, W, H, loom, slate) {
  const rand = seeded(77), s = .5, far = newCanvas(W * s, H * s), f = far.getContext("2d"); f.scale(s, s);
  const boards = 19; for (let i = 0; i < boards; i++) { // the wooden wall
    const x = i * W / boards, w = W / boards, c = [92 + rand() * 22, 57 + rand() * 13, 33 + rand() * 9]; f.fillStyle = tone(c, .62); f.fillRect(x, 0, w + 1, H);
    for (let k = 0; k < 16; k++) { f.strokeStyle = tone(c, rand() < .5 ? .36 : .8, .28); f.lineWidth = 1 + rand() * 2; const q = x + rand() * w; f.beginPath(); f.moveTo(q, 0); f.bezierCurveTo(q + rand() * 9 - 4, H * .3, q + rand() * 9 - 4, H * .7, q + rand() * 6 - 3, H); f.stroke(); }
    if (rand() < .6) { const y = rand() * H; f.fillStyle = tone(c, .28, .7); f.beginPath(); f.ellipse(x + w * .5, y, w * .08, w * .15, 0, 0, 7); f.fill(); }
    f.fillStyle = "#120a05"; f.fillRect(x, 0, 2.5, H);
  }
  for (const y of [.30, .58, .86]) shelf(f, W * .235, W * 1.01, H * y, H * .21, rand, W);
  shelf(f, -W * .01, W * .235, H * .955, H * .17, rand, W);
  // A quiet, dark place behind the loom, so that the threads stand out.
  f.save(); f.filter = `blur(${Math.round(W / 70)}px)`; f.fillStyle = "#0d0805cc"; f.fillRect(loom.x - loom.w * .49, -H * .1, loom.w * .98, H * 1.2); f.restore();
  // A lamp over the shelves on the right.
  const lamp = f.createRadialGradient(W * .985, H * .30, 0, W * .985, H * .30, W * .22); lamp.addColorStop(0, "#ffb45ea0"); lamp.addColorStop(.35, "#ff9a4640"); lamp.addColorStop(1, "#ff9a4600"); f.globalCompositeOperation = "screen"; f.fillStyle = lamp; f.fillRect(W * .7, 0, W * .3, H * .9); f.globalCompositeOperation = "source-over";
  // The window with the evening sky.
  const wx = W * .012, wy = -H * .03, ww = W * .205, wh = H * .275, sky = f.createLinearGradient(0, wy, 0, wy + wh); sky.addColorStop(0, "#51607c"); sky.addColorStop(.45, "#b98a78"); sky.addColorStop(.8, "#f3b066"); sky.addColorStop(1, "#ffcf86");
  f.fillStyle = "#24140a"; f.fillRect(wx - W * .008, wy, ww + W * .016, wh + H * .02); f.fillStyle = sky; f.fillRect(wx, wy, ww, wh);
  f.fillStyle = "#4a3436"; f.beginPath(); f.moveTo(wx, wy + wh); for (let i = 0; i <= 20; i++) f.lineTo(wx + ww * i / 20, wy + wh * (.86 - .07 * Math.sin(i * .5) - .05 * Math.sin(i * 1.7))); f.lineTo(wx + ww, wy + wh); f.fill();
  f.fillStyle = "#24140a"; for (const t of [.333, .666]) f.fillRect(wx + ww * t - W * .0025, wy, W * .005, wh); f.fillRect(wx, wy + wh * .55, ww, H * .007);
  const glow = f.createRadialGradient(W * .11, H * .16, 0, W * .11, H * .16, W * .55); glow.addColorStop(0, "#ffb25c70"); glow.addColorStop(.3, "#ff9c4a30"); glow.addColorStop(1, "#ff9c4a00"); f.globalCompositeOperation = "screen"; f.fillStyle = glow; f.fillRect(0, 0, W, H);
  f.fillStyle = "#ffb86a12"; for (const k of [0, 1, 2]) { f.beginPath(); f.moveTo(W * (.02 + .066 * k), 0); f.lineTo(W * (.075 + .066 * k), 0); f.lineTo(W * (.52 + .12 * k), H); f.lineTo(W * (.38 + .12 * k), H); f.fill(); } f.globalCompositeOperation = "source-over";
  g.save(); g.filter = `blur(${(W / 480).toFixed(1)}px)`; g.drawImage(far, -8, -8, W + 16, H + 16); g.restore();
  // The shadow of the loom on the wall.
  g.save(); g.filter = `blur(${Math.round(W / 60)}px)`; g.fillStyle = "#00000070"; g.fillRect(loom.x - loom.w / 2 + W * .008, H * .06, loom.w * 1.02, H * .95); g.restore();
  paintSlate(g, slate, W, H);
  // Near things, out of focus.
  const near = newCanvas(W * s, H * s), n = near.getContext("2d"); n.scale(s, s); [[.004, 1.0, .062, 1], [.075, 1.03, .05, 0], [.968, 1.0, .055, 2], [1.0, .90, .04, 8]].forEach(([x, y, r, c]) => yarnBall(n, W * x, H * y, W * r, YARN[c].map((v) => v * .8), rand));
  g.save(); g.filter = `blur(${(W / 230).toFixed(1)}px)`; g.drawImage(near, 0, 0, W, H); g.restore();
  const edge = g.createRadialGradient(W * .5, H * .45, W * .35, W * .5, H * .5, W * .72); edge.addColorStop(0, "#00000000"); edge.addColorStop(1, "#05030270"); g.fillStyle = edge; g.fillRect(0, 0, W, H);
}
/** The slate where the numbers are written. It hangs from the window sill by a cord. */
function paintSlate(g, b, W, H) {
  const t = b.t, nail = b.y - H * .035; g.save(); g.shadowColor = "#000000b0"; g.shadowBlur = 26; g.shadowOffsetX = 12; g.shadowOffsetY = 14; g.fillStyle = "#3a2211"; g.fillRect(b.x, b.y, b.w, b.h); g.restore();
  g.strokeStyle = "#c9b18a"; g.lineWidth = 2.5; g.beginPath(); g.moveTo(b.x + b.w * .14, b.y + 3); g.lineTo(b.x + b.w / 2, nail); g.lineTo(b.x + b.w * .86, b.y + 3); g.stroke(); g.fillStyle = "#d8cfc0"; g.beginPath(); g.arc(b.x + b.w / 2, nail, 4.5, 0, 7); g.fill();
  g.drawImage(beamPicture(b.w, t, 1, 1.15), b.x, b.y); g.drawImage(beamPicture(b.w, t, 1, .8), b.x, b.y + b.h - t); g.drawImage(postPicture(t, b.h, 1), b.x, b.y); g.drawImage(postPicture(t, b.h, 1), b.x + b.w - t, b.y);
  g.save(); g.beginPath(); g.rect(b.x + t, b.y + t, b.w - 2 * t, b.h - 2 * t); g.clip(); const face = g.createLinearGradient(b.x, b.y, b.x + b.w, b.y + b.h); face.addColorStop(0, "#333b3a"); face.addColorStop(1, "#1d2323"); g.fillStyle = face; g.fillRect(b.x, b.y, b.w, b.h);
  const rand = seeded(5); g.filter = "blur(9px)"; for (let k = 0; k < 16; k++) { g.strokeStyle = "#ffffff0b"; g.lineWidth = 10 + rand() * 26; const y = b.y + rand() * b.h; g.beginPath(); g.moveTo(b.x + rand() * b.w * .4, y); g.lineTo(b.x + b.w * (.5 + rand() * .5), y + rand() * 40 - 20); g.stroke(); } g.filter = "none"; // wiped chalk
  g.strokeStyle = "#00000080"; g.lineWidth = 5; g.strokeRect(b.x + t, b.y + t, b.w - 2 * t, b.h - 2 * t); g.restore();
}
/** Low evening sun that comes in when the checksum matches. Shown over the room. */
function paintSun(g, W, H, b) {
  g.filter = `blur(${Math.round(W / 90)}px)`; for (const k of [0, 1, 2]) { const beam = g.createLinearGradient(0, 0, W * .8, H); beam.addColorStop(0, "#ffc27088"); beam.addColorStop(1, "#ff9a4a26"); g.fillStyle = beam; g.beginPath(); g.moveTo(W * (.0 + .075 * k), 0); g.lineTo(W * (.062 + .075 * k), 0); g.lineTo(W * (.66 + .2 * k), H); g.lineTo(W * (.47 + .2 * k), H); g.fill(); }
  g.filter = "none"; const glow = g.createRadialGradient(W * .11, H * .12, 0, W * .11, H * .12, W * .6); glow.addColorStop(0, "#ffd08a90"); glow.addColorStop(1, "#ffb05a00"); g.fillStyle = glow; g.fillRect(0, 0, W, H);
  g.clearRect(b.x + b.t, b.y + b.t, b.w - 2 * b.t, b.h - 2 * b.t); // the slate stays dark, so its text stays clear
}
