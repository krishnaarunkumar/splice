/*
 * Turns the plan of a cloth into a picture, on the processor. Used when there is no usable
 * graphics chip. It is the same yarn as in the shader "cloth-f", without the finest fibres.
 *
 * It runs in a worker, so the page stays free. makeBaker() starts the worker.
 */
"use strict";

/** job: {look, NX, NY, x0, x1, y0, y1 (threads), px (pixels for one thread), front, loose, samples}. */
function bakeYarn(job) {
  const { look, NX, NY, x0, x1, y0, y1, px, front, loose, samples } = job;
  const width = Math.round((x1 - x0) * px), height = Math.round((y1 - y0) * px), out = new Uint8ClampedArray(width * height * 4);
  const hash = (a, b) => { a = a * 123.34 % 1; b = b * 456.21 % 1; if (a < 0) a++; if (b < 0) b++; const d = a * (a + 45.32) + b * (b + 45.32); a += d; b += d; return a * b % 1; };
  const soft = (e0, e1, v) => { const t = Math.min(1, Math.max(0, (v - e0) / (e1 - e0))); return t * t * (3 - 2 * t); };
  const at = (i, j) => (i < 0 || j < 0 || i >= NX || j >= NY ? -1 : (j * NX + (front ? NX - 1 - i : i)) * 4);
  const kind = (i, j) => { const k = at(i, j); return k < 0 ? 0 : look[k + 3]; };
  const over = (i, j) => {
    const k = kind(i, j), s = k & 15, w = k >> 4; i += 640; j += 640; if (s === 0) return 0;
    if (s === 1) return j % 3 ? 0 : (i + j / 3) & 1 ? -1 : 1; if (s === 3) return (i + j) & 1 ? -1 : 1;
    const o = w === 1 ? (i + j) % 4 < 3 : w === 2 ? (i - j + 640) % 4 < 3 : w === 3 ? (i % 16 < 8 ? i + j : j - i + 1280) % 4 < 3 : w === 4 ? (i * 2 + j) % 5 !== 0
      : w === 5 ? ((i >> 2) + j * 3) % 5 !== 0 : w === 6 ? (Math.abs(i % 12 - 6) + Math.abs(j % 12 - 6)) % 4 < 3 : ((i + j) & 1) === 0;
    return o ? 1 : -1;
  };
  // Everything that is the same for one whole crossing is worked out once.
  const crossings = new Map(), crossing = (i, j) => {
    const id = i * 4096 + j; let c = crossings.get(id); if (c) return c;
    const s = kind(i, j) & 15, packed = s === 2 ? 1 : 0;
    c = { s, k: at(i, j), here: over(i, j), left: over(i - 1, j), right: over(i + 1, j), down: over(i, j - 1), up: over(i, j + 1), tie: kind(i, j) >> 4 === 15,
      rWarp: (packed ? .43 : .31) + (hash(i, j >> 2) - .5) * .06 - loose * .1, rWeft: (packed ? .485 : .36) + (hash(i >> 2, j + 9) - .5) * .06 - loose * .12, warpTone: .9 + .2 * hash(i, 2), weftTone: .9 + .2 * hash(j, 9) };
    crossings.set(id, c); return c;
  };
  const hit = { h: 0, across: 0, slope: 0, weft: false, c: null, along: 0 }, wall = { ...hit };
  const yarn = (x, y, r) => {
    if (loose) { y += loose * (Math.sin(x * .19 + Math.floor(y) * 2.1) * .7 + Math.sin(x * .07 + Math.floor(y)) * .6); x += loose * Math.sin(y * .13 + Math.floor(x) * 1.7) * .6; }
    const i = Math.floor(x), j = Math.floor(y), fx = x - i - .5, fy = y - j - .5, c = crossing(i, j); r.h = -9; r.c = c;
    if (Math.abs(fx) < c.rWarp) { const a = fx / c.rWarp, n = fy < 0 ? c.down : c.up, e = Math.abs(fy), t = e * e * (3 - 2 * e); r.h = .36 * (-c.here + (c.here - n) * t) + .5 * Math.sqrt(1 - a * a); r.across = a; r.slope = .36 * (c.here - n) * (fy < 0 ? -1 : 1); r.weft = false; r.along = y; }
    if (c.here !== 0 && Math.abs(fy) < c.rWeft) { const a = fy / c.rWeft; let n = fx < 0 ? c.left : c.right; if (n === 0) n = c.here; const e = Math.abs(fx), t = e * e * (3 - 2 * e), h = .36 * (c.here + (n - c.here) * t) + .54 * Math.sqrt(1 - a * a) + .03; if (h > r.h) { r.h = h; r.across = a; r.slope = .36 * (n - c.here) * (fx < 0 ? -1 : 1); r.weft = true; r.along = x; } }
  };
  const LX = -.693, LY = .404, LZ = .597, detail = soft(4.5, 15, px) * .8 + .1, sum = [0, 0, 0, 0], step = 1 / samples;
  for (let py = 0; py < height; py++) for (let qx = 0; qx < width; qx++) {
    sum[0] = sum[1] = sum[2] = sum[3] = 0;
    for (let a = 0; a < samples; a++) for (let b = 0; b < samples; b++) {
      const x = x0 + (qx + (a + .5) * step) / px, y = y1 - (py + (b + .5) * step) / px; yarn(x, y, hit);
      if (hit.h < -5) { if (hit.c.s === 2) { sum[0] += .012; sum[1] += .012; sum[2] += .012; sum[3]++; } continue; }
      yarn(x + (front ? .46 : -.46), y + .22, wall); const c = hit.c;
      let r = 215, g = 207, u = 190; // linen
      if (c.k >= 0 && (hit.weft || c.s === 2)) { const m = hit.weft ? 1 : front ? .95 : .8; r += (look[c.k] - r) * m; g += (look[c.k + 1] - g) * m; u += (look[c.k + 2] - u) * m; } else if (c.tie) { r = 120; g = 128; u = 140; }
      const ply = Math.sin(6.2831 * (hit.along * 1.15 + hit.across * .55)), tone = (hit.weft ? c.weftTone : c.warpTone) * (1 + detail * .19 * ply), f = front ? -1 : 1;
      let nx = hit.weft ? -hit.slope * 1.3 * f : hit.across * .86 * f, ny = hit.weft ? hit.across * .86 : -hit.slope * 1.3; const long = 1 / Math.sqrt(nx * nx + ny * ny + 1);
      const lit = Math.max(0, (nx * LX + ny * LY + LZ) * long) * 1.45, shade = 1 - (front ? .46 : .6) * soft(.08, .62, wall.h - hit.h), low = front ? .62 : .45, pit = low + (1 - low) * soft(-.35, .75, hit.h);
      // The light of the room: brighter on the left. The front is lit by the evening sun.
      const sx = front ? 1 - x / NX : x / NX, sy = 1 - y / NY, rake = soft(1.35, -.15, .26 + sx * .66 + sy * .2), lamp = (.42 + .75 * rake) * (front ? .88 : 1);
      let sun = 0; if (front) { const wx = .26 + sx * .66 + sy * .24, wy = .1 + sy * .7 - sx * .07; sun = .2 + soft(.3, .36, wx) * (1 - soft(1.17, 1.27, wx)) * (1 - soft(.85, .93, wy)) * (1 - .5 * Math.exp(-(((wx - .77) / .012) ** 2))) * (1 - .4 * Math.exp(-(((wy - .4) / .014) ** 2))); sun *= 1.1; }
      const k = lit * shade * (.75 + .25 * pit), fill = pit * (.6 + .4 * long);
      sum[0] += r * r / 65025 * tone * (.31 * fill + k * (lamp + sun)); sum[1] += g * g / 65025 * tone * (.29 * fill + k * (lamp * .79 + sun * .74)); sum[2] += u * u / 65025 * tone * (.31 * fill + k * (lamp * .55 + sun * .47)); sum[3]++;
    }
    if (!sum[3]) continue; const o = (py * width + qx) * 4;
    for (let n = 0; n < 3; n++) { const v = sum[n] / sum[3]; out[o + n] = 255 * Math.sqrt(v / (1 + .38 * v)); } out[o + 3] = 255 * sum[3] / samples / samples;
  }
  return { width, height, data: out };
}

/** bake(job) gives a promise of a canvas. Jobs of the same worker are done in order. */
function makeBaker() {
  const code = `"use strict"; ${bakeYarn}; onmessage = ({ data }) => { const r = bakeYarn(data.job); postMessage({ id: data.id, r }, [r.data.buffer]); };`;
  const worker = new Worker(URL.createObjectURL(new Blob([code], { type: "text/javascript" }))), waiting = new Map(); let next = 0;
  worker.onmessage = ({ data: { id, r } }) => { const c = document.createElement("canvas"); c.width = r.width; c.height = r.height; c.getContext("2d").putImageData(new ImageData(r.data, r.width, r.height), 0, 0); waiting.get(id)(c); waiting.delete(id); };
  return (job) => new Promise((done) => { waiting.set(++next, done); worker.postMessage({ id: next, job }); });
}
