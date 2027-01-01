/*
 * PROTOTYPE ONLY. The picture in the rose window, made from a SHA-256. Load stage.js first.
 *
 * paintGlass() draws in a circle with radius 1. The code decides the family, the symmetry and
 * every shape. The networks give the colours, and their shares decide how often each is used.
 * The same code and the same shares always give the same window.
 */
"use strict";

// For each network: middle, deep, light, pale.
const JEWELS = [
  ["#2460cf", "#12357f", "#62a0ec", "#bcd9f6"], ["#c91d33", "#7c0f24", "#ee6156", "#f7b8a6"], ["#f0a417", "#b3640d", "#fad25c", "#fbeab2"],
  ["#189663", "#0b5641", "#5bca98", "#c4edd2"], ["#8d45a0", "#522467", "#bd87cf", "#e4ccea"], ["#6f8a93", "#3c5059", "#a5bcc2", "#d9e4e4"],
];
const CLEAR = ["#f4efd9", "#e2e8da"], LEAD = "#100d0d", TURN = Math.PI * 2;
const at = (angle, radius) => [radius * Math.sin(angle), -radius * Math.cos(angle)];

function polygon(points) { const p = new Path2D(); points.forEach(([x, y], i) => (i ? p.lineTo(x, y) : p.moveTo(x, y))); p.closePath(); return p; }
function sector(a0, a1, r0, r1) { const p = new Path2D(), q = -Math.PI / 2; p.arc(0, 0, r1, a0 + q, a1 + q); p.arc(0, 0, Math.max(r0, 0), a1 + q, a0 + q, true); p.closePath(); return p; }
function disc(x, y, r) { const p = new Path2D(); p.arc(x, y, r, 0, TURN); return p; }
function petal(a, r0, r1, wide, belly = .6) { const p = new Path2D(), m = mix(r0, r1, belly), s = at(a, r0), e = at(a, r1), l = at(a - wide, m), k = at(a + wide, m), l2 = at(a - wide * .45, mix(m, r1, .72)), k2 = at(a + wide * .45, mix(m, r1, .72)); p.moveTo(...s); p.bezierCurveTo(...at(a - wide * .9, mix(r0, m, .35)), ...l, ...at(a - wide, m)); p.quadraticCurveTo(...l2, ...e); p.quadraticCurveTo(...k2, ...k); p.bezierCurveTo(...k, ...at(a + wide * .9, mix(r0, m, .35)), ...s); p.closePath(); return p; }

/** Cells around points: every cell is cut from a square by the middle lines to its neighbours. */
function cellsAround(points) {
  return points.map(([x, y], i) => {
    let cell = [[-1.1, -1.1], [1.1, -1.1], [1.1, 1.1], [-1.1, 1.1]];
    const near = points.map(([u, v], j) => [(u - x) ** 2 + (v - y) ** 2, j]).filter(([d, j]) => j !== i && d > 1e-9).sort((a, b) => a[0] - b[0]).slice(0, 26);
    for (const [, j] of near) {
      const [u, v] = points[j], nx = u - x, ny = v - y, c = (u * u + v * v - x * x - y * y) / 2, side = ([a, b]) => a * nx + b * ny - c, next = [];
      cell.forEach((p, k) => { const q = cell[(k + 1) % cell.length], s = side(p), t = side(q); if (s <= 0) next.push(p); if (s * t < 0) next.push([p[0] + (q[0] - p[0]) * s / (s - t), p[1] + (q[1] - p[1]) * s / (s - t)]); });
      cell = next; if (cell.length < 3) break;
    }
    return cell;
  });
}

/** tools: {r, put(path, color, lead), color(shade), next()} */
const WINDOWS = {
  petals({ r, put, color, next }) {
    const n = r.pick([8, 10, 12, 16]), layers = r.whole(4, 6), belly = r.range(.52, .74), clear = r.whole(0, layers - 1); put(disc(0, 0, 1), color(1, next()));
    for (let i = 0; i < n * 2; i++) put(sector(i * TURN / n / 2, (i + 1) * TURN / n / 2, .5, 1), color(1));
    for (let k = 0; k < layers; k++) { const r1 = 1.02 - k * .82 / layers, r0 = r1 * r.range(.12, .3), wide = TURN / n * r.range(.44, .6), net = next(), inner = next(net), half = k % 2 ? .5 : 0;
      for (let i = 0; i < n; i++) { const a = (i + half) * TURN / n; put(petal(a, r0, r1, wide, belly), color(k % 2 ? 0 : 1, net)); put(petal(a, mix(r0, r1, .25), mix(r0, r1, .86), wide * .56, belly), k === clear ? CLEAR[0] : color(2, inner)); } }
    const net = next(); put(disc(0, 0, .15), color(1, net)); for (let i = 0; i < n; i++) put(petal(i * TURN / n, .02, .14, TURN / n * .4), color(2, net)); put(disc(0, 0, .045), CLEAR[0]);
  },
  star({ r, put, color, next }) { // cut stones: every ray has a light and a dark side
    const n = r.pick([6, 8, 9, 10, 12]), layers = r.whole(4, 6), sharp = r.range(.5, .72); const ground = next(); for (let i = 0; i < n * 4; i++) put(sector(i * TURN / n / 4, (i + 1) * TURN / n / 4, .3, 1), color(i % 2 ? 1 : 0, ground));
    let last = ground; for (let k = 0; k < layers; k++) { const R = 1.0 - k * .84 / layers, q = R * sharp, half = k % 2 ? .5 : 0, net = last = next(last);
      for (let i = 0; i < n; i++) { const a = (i + half) * TURN / n, b = TURN / n / 2; put(polygon([[0, 0], at(a - b, q), at(a, R)]), color(k % 3 === 2 ? 3 : 2, net)); put(polygon([[0, 0], at(a, R), at(a + b, q)]), color(k % 3 === 2 ? 2 : 0, net)); }
      if (k === 1) for (let i = 0; i < n; i++) { const [x, y] = at((i + half + .5) * TURN / n, (q + 1) / 2 * .98); put(disc(x, y, .055), CLEAR[0]); } }
    put(disc(0, 0, .09), CLEAR[0]); put(disc(0, 0, .05), color(0));
  },
  kaleidoscope({ r, put, color, next }) {
    const n = r.pick([5, 6, 7, 8]), seeds = r.whole(9, 15), points = [], dyes = [], step = TURN / n;
    for (let s = 0; s < seeds; s++) { const a = r.range(.06, .94) * step / 2, d = Math.sqrt(r.range(.015, 1)), net = next(), dye = r() < .14 ? CLEAR[s % 2] : color(r.pick([0, 0, 1, 2, 3]), net); for (let i = 0; i < n; i++) for (const m of [-1, 1]) { points.push(at(i * step + m * a, d)); dyes.push(dye); } }
    cellsAround(points).forEach((c, i) => c.length > 2 && put(polygon(c), dyes[i]));
    const net = next(); for (let i = 0; i < n; i++) put(petal(i * step, .01, .26, step * .3), color(i % 2 ? 0 : 2, net)); put(disc(0, 0, .05), CLEAR[0]);
  },
  landscape({ r, put, color, next }) { // a picture: sun, sky, land and one thing standing in it
    const sx = r.range(-.45, .45), sy = r.range(-.45, -.12), rays = r.whole(9, 15) * 2, sky = next(), glow = next(sky), turn = r();
    for (let i = 0; i < rays; i++) { const p = (k) => [sx + 2.4 * Math.cos((i + k + turn) * TURN / rays), sy + 2.4 * Math.sin((i + k + turn) * TURN / rays)]; put(polygon([[sx, sy], p(0), p(1)]), color(i % 2 ? 0 : 2, sky)); }
    for (const [q, s] of [[.62, 2], [.44, 3]]) for (let i = 0; i < rays; i++) { const a = (i + turn) * TURN / rays, b = a + TURN / rays; put(polygon([[sx, sy], [sx + q * Math.cos(a), sy + q * Math.sin(a)], [sx + q * 1.05 * Math.cos((a + b) / 2), sy + q * 1.05 * Math.sin((a + b) / 2)], [sx + q * Math.cos(b), sy + q * Math.sin(b)]]), color(i % 2 ? s : s === 3 ? 2 : 0, i % 2 ? glow : s === 3 ? glow : sky)); }
    put(disc(sx, sy, .27), color(2, glow)); put(disc(sx, sy, .19), CLEAR[0]);
    const hills = r.whole(4, 6), thing = r.pick(["peaks", "tree", "boat"]), waves = Array.from({ length: hills }, () => [r.range(1.4, 3.6), r() * 7, r.range(.03, .11)]); let last = sky;
    if (thing === "peaks") for (const [x, h] of [[-sx * 1.2 - .1, .85], [-sx * 1.2 + .42, .6], [-sx * 1.2 - .55, .55]]) { const net = next(last), top = .35 - h, w = h * .62; put(polygon([[x, top], [x - w, .5], [x + w * .1, .5]]), color(2, net)); put(polygon([[x, top], [x + w * .1, .5], [x + w, .5]]), color(1, net)); put(polygon([[x, top], [x - w * .3, top + h * .33], [x - w * .08, top + h * .24], [x + w * .1, top + h * .36], [x + w * .3, top + h * .33]]), CLEAR[1]); }
    for (let k = 0; k < hills; k++) { const [f, o, h] = waves[k], y = (x) => .16 + k * .78 / hills + h * Math.sin(x * f + o), parts = r.whole(5, 8), net = last = next(last), shift = r();
      for (let i = -1; i <= parts; i++) { const x0 = -1.1 + (i + shift) * 2.2 / parts, x1 = x0 + 2.2 / parts, top = Array.from({ length: 9 }, (_, m) => { const x = mix(x0, x1, m / 8); return [x, y(x)]; }); put(polygon([...top, [x1 + .12, 1.2], [x0 + .12, 1.2]]), color([0, 1, 2][(i + k + 3) % 3], net)); } }
    if (thing === "boat") { const x = -sx * .8, y = .30, net = next(last); put(polygon([[x, y - .62], [x + .02, y - .04], [x + .40, y - .04]]), CLEAR[0]); put(polygon([[x - .03, y - .54], [x - .03, y - .04], [x - .30, y - .04]]), color(2, net)); put(polygon([[x - .40, y], [x + .46, y], [x + .30, y + .15], [x - .26, y + .15]]), color(1, net)); }
    if (thing === "tree") { const x = -sx * .9 || .3, y = .34, net = next(last), leaf = next(net); put(polygon([[x - .035, y - .5], [x + .035, y - .5], [x + .09, y + .3], [x - .09, y + .3]]), color(1, net)); for (let k = 0; k < 26; k++) { const a = k * 2.39996, d = .31 * Math.sqrt(k / 26 + .02); put(disc(x + d * Math.cos(a) * 1.1, y - .55 + d * Math.sin(a), .085), color(k % 5 ? [0, 2, 3][k % 3] : 2, k % 5 ? leaf : next(leaf))); } }
  },
  sunflower({ r, put, color, next }) {
    const n = r.whole(190, 280), arms = r.pick([8, 13, 21]), nets = Array.from({ length: arms }, () => next()), points = Array.from({ length: n }, (_, i) => at(i * 2.399963, Math.sqrt((i + .5) / n) * 1.04)), shades = r.pick([[0, 2], [0, 1, 2], [1, 0, 2, 3]]), hand = r.whole(3, 7);
    cellsAround(points).forEach((c, i) => c.length > 2 && put(polygon(c), i < 9 ? CLEAR[0] : color(shades[Math.floor(i / arms / (hand / 4)) % shades.length], nets[i % arms]), .011));
  },
  foils({ r, put, color, next }) { // round lights with leaves of three to six in them
    const n = r.pick([6, 7, 8, 9]), ground = next(), rows = 5; for (let k = rows; k--;) for (let i = 0; i < n * 4; i++) put(sector((i + k / 2) * TURN / n / 4, (i + 1 + k / 2) * TURN / n / 4, k / rows, (k + 1) / rows), color((i + k) % 2, ground));
    const light = (x, y, q, turn) => { const leaves = light.leaves, a = next(ground), b = next(a); put(disc(x, y, q), color(0, a)); put(disc(x, y, q * .86), color(1, b)); for (let i = 0; i < leaves; i++) { const [u, v] = at(turn + i * TURN / leaves, q * .46); put(disc(x + u, y + v, q * .34), color(i % 2 && leaves % 2 === 0 ? 3 : 2, b)); } put(disc(x, y, q * .24), CLEAR[0]); put(disc(x, y, q * .12), color(0, a)); };
    const big = Math.min(.30, Math.sin(Math.PI / n) * .70), save = r; light.leaves = save.whole(3, 6);
    const same = [next(ground)]; for (let i = 0; i < n; i++) { const a = i * TURN / n, [x, y] = at(a, .67); same.length = 1; light(x, y, big, a); } light.leaves = save.whole(3, 6); for (let i = 0; i < n; i++) { const a = (i + .5) * TURN / n, [x, y] = at(a, .90); light(x, y, .085, a); }
    light.leaves = n; light(0, 0, .66 - big, 0);
  },
  feathers({ r, put, color, next }) { // rows of feathers with eyes, like a peacock
    const n = r.pick([7, 9, 12, 16, 20]), rows = r.whole(3, 7), belly = r.range(.42, .8), slim = r.range(.44, .6), round = r() < .5, nets = Array.from({ length: 3 }, () => next()); put(disc(0, 0, 1), color(1, nets[0]));
    for (let k = 0; k < rows; k++) { const R = 1.06 - k * .9 / rows, len = .9 / rows * 1.9, half = k % 2 ? .5 : 0, a0 = nets[k % 3], b0 = next(a0), eye = next(b0);
      for (let i = 0; i < n; i++) { const a = (i + half) * TURN / n, w = TURN / n * slim, f = (g0, g1, s) => petal(a, R - len * g0, R - len * g1, w * s, belly); put(f(1, 0, 1), color(k % 2 ? 1 : 0, a0)); put(f(.8, .09, .72), color(2, b0)); put(f(.62, .17, .46), color(1, eye)); const [x, y] = at(a, R - len * .34); if (round) { put(disc(x, y, len * .15), color(3, a0)); put(disc(x, y, len * .07), color(1, eye)); } else put(petal(a, R - len * .5, R - len * .24, w * .2), CLEAR[0]); } }
    const net = next(); put(disc(0, 0, .15), color(0, net)); for (let i = 0; i < n; i++) put(petal(i * TURN / n, .02, .14, TURN / n * .4), color(3, net)); put(disc(0, 0, .04), color(1, net));
  },
};

/** shares: [{color, share}]; color is the number of the network. g: radius 1 around 0,0. */
function paintGlass(g, hex, shares) {
  const r = randomFrom(hex), names = Object.keys(WINDOWS), family = names[parseInt(hex.slice(0, 2), 16) % names.length];
  const weights = shares.map((s) => Math.pow(s.share, .6)), sum = weights.reduce((a, b) => a + b, 0);
  const next = (not = -1) => { for (let k = 0; k < 8; k++) { let x = r() * sum, i = 0; while (i < shares.length - 1 && (x -= weights[i]) > 0) i++; if (shares.length === 1 || shares[i].color !== not) return shares[i].color; } return shares.find((s) => s.color !== not).color; };
  const color = (shade, net = next()) => { const c = rgb(JEWELS[net % JEWELS.length][shade]), k = r.range(.90, 1.10); return `rgb(${c.map((v) => Math.min(255, v * k) | 0)})`; }; // hand-made glass is never quite even
  const put = (path, dye, lead = .013) => { g.fillStyle = dye; g.fill(path); g.lineJoin = "round"; g.strokeStyle = "#00000030"; g.lineWidth = lead * 3.4; g.stroke(path); g.strokeStyle = LEAD; g.lineWidth = lead; g.stroke(path); };
  WINDOWS[family]({ r, put, color, next }); return family;
}
/** Plain pale glass in diamonds, for a file without a checksum. */
function paintPlain(g) {
  const r = randomFrom("0123456789abcdef".repeat(4)), s = .125; g.lineJoin = "round";
  for (let j = -9; j <= 9; j++) for (let i = -9; i <= 9; i++) { const x = (i + (j & 1) / 2) * s * 1.5, y = j * s, p = polygon([[x, y - s], [x + s * .75, y], [x, y + s], [x - s * .75, y]]), v = r.range(-10, 8); g.fillStyle = `rgb(${212 + v},${217 + v},${200 + v})`; g.fill(p); g.strokeStyle = "#3a3a36"; g.lineWidth = .010; g.stroke(p); }
}
