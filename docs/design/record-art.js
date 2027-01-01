/*
 * PROTOTYPE ONLY. The moving picture on the record, made from a SHA-256. Load stage.js first.
 *
 * It works like a real zoetrope record. The same figure stands n times around the disc, and each
 * one is a little further in its movement. The page turns the disc by exactly one figure, twelve
 * times a second: the eye sees a ring of figures that stand still and move. Bands with one part
 * more or less than a multiple of n seem to travel.
 */
"use strict";
// For each network: middle, deep, light, pale.
const VINYL = [
  ["#ff5a36", "#b32a12", "#ff9a78", "#ffd9c9"], ["#2b8cf0", "#114a96", "#7fbdfb", "#d3e8ff"], ["#ffcb2e", "#c2830a", "#ffe07c", "#fff3c9"],
  ["#ff8fbd", "#b83c74", "#ffbdd8", "#ffe4ef"], ["#7ed957", "#2f7d25", "#b4ee96", "#e0f9d4"], ["#b39ae8", "#5f43a0", "#d1c1f4", "#ece5fb"],
];
const PAPER = "#f6f2e6", INK = "#17191a", TURN = Math.PI * 2, LABEL = .40;
const wave = (p, k = 1) => Math.sin(p * TURN * k), rise = (p) => .5 - .5 * Math.cos(p * TURN);

/** Figures. g: 0,0 is the middle of the figure, 1 is half its height, up is outwards. p: 0…1, how far in the movement. c: colours. */
const FIGURES = {
  bird(g, p, c) {
    const f = wave(p), y = -.12 * f; const wing = (m) => { g.beginPath(); g.moveTo(.02 * m, y - .04); g.quadraticCurveTo(.42 * m, y - .75 * f - .22, .98 * m, y - .62 * f + .05); g.quadraticCurveTo(.50 * m, y - .28 * f + .12, .08 * m, y + .20); g.fill(); };
    g.fillStyle = c.b; wing(-1); g.fillStyle = c.a; wing(1); g.beginPath(); g.ellipse(0, y + .06, .17, .40, 0, 0, TURN); g.fill(); g.beginPath(); g.moveTo(-.16, y + .62); g.lineTo(.16, y + .62); g.lineTo(0, y + .25); g.fill();
    g.fillStyle = c.pale; g.beginPath(); g.arc(0, y - .34, .17, 0, TURN); g.fill(); g.fillStyle = c.c; g.beginPath(); g.moveTo(-.07, y - .47); g.lineTo(.07, y - .47); g.lineTo(0, y - .72); g.fill(); g.fillStyle = INK; for (const m of [-1, 1]) { g.beginPath(); g.arc(.07 * m, y - .36, .035, 0, TURN); g.fill(); }
  },
  flower(g, p, c, v) {
    const o = rise(p), n = v.petals; g.strokeStyle = c.c; g.lineWidth = .09; g.lineCap = "round"; g.beginPath(); g.moveTo(0, .98); g.quadraticCurveTo(.12 * wave(p), .5, 0, 0); g.stroke(); g.fillStyle = c.c; for (const m of [-1, 1]) { g.save(); g.translate(0, .72); g.rotate(m * (.5 + .5 * o)); g.beginPath(); g.ellipse(0, -.26, .10, .26, 0, 0, TURN); g.fill(); g.restore(); }
    g.save(); g.translate(0, -.22); for (const [size, dye, turn] of [[1, c.b, 0], [.74, c.a, .5]]) for (let i = 0; i < n; i++) { g.save(); g.rotate((i + turn) * TURN / n + o * .4); g.fillStyle = dye; const l = (.22 + .52 * o) * size; g.beginPath(); g.ellipse(0, -l * .62, .10 + .12 * o * size, l * .62, 0, 0, TURN); g.fill(); g.restore(); } g.fillStyle = c.pale; g.beginPath(); g.arc(0, 0, .13 + .07 * (1 - o), 0, TURN); g.fill(); g.restore();
  },
  ball(g, p, c) {
    const h = Math.abs(Math.sin(p * Math.PI)), flat = 1 - .34 * Math.pow(1 - h, 6), y = .40 - .86 * h; g.fillStyle = "#0004"; g.beginPath(); g.ellipse(0, .94, .56 - .3 * h, .07, 0, 0, TURN); g.fill(); g.save(); g.translate(0, y + (1 - flat) * .52); g.scale(1 / flat, flat); g.rotate(p * TURN);
    for (let i = 0; i < 6; i++) { g.fillStyle = [c.a, c.pale, c.b][i % 3]; g.beginPath(); g.moveTo(0, 0); g.arc(0, 0, .54, i * TURN / 6, (i + 1.03) * TURN / 6); g.fill(); } g.fillStyle = c.c; g.beginPath(); g.arc(0, 0, .13, 0, TURN); g.fill(); g.restore();
  },
  fish(g, p, c) {
    const s = wave(p), at = (t) => .16 * Math.sin(p * TURN - t * 3.2) * t; g.save(); g.rotate(-.25); g.fillStyle = c.b; g.beginPath(); g.moveTo(.42, at(.8)); g.lineTo(.96, at(1.2) - .36); g.quadraticCurveTo(.80, at(1), .96, at(1.2) + .36); g.fill(); g.beginPath(); g.moveTo(-.12, -.26); g.quadraticCurveTo(.05, -.72 - .08 * s, .36, -.52); g.lineTo(.24, -.14); g.fill();
    g.fillStyle = c.a; g.beginPath(); g.moveTo(-.86, 0); g.bezierCurveTo(-.55, -.46, .10, -.42, .52, at(.9)); g.bezierCurveTo(.10, .42, -.55, .46, -.86, 0); g.fill(); g.fillStyle = c.pale; for (const x of [-.18, .06, .26]) { g.beginPath(); g.ellipse(x, at((x + .9) * .5), .045, .25 - Math.abs(x) * .22, 0, 0, TURN); g.fill(); } g.fillStyle = PAPER; g.beginPath(); g.arc(-.52, -.08, .10, 0, TURN); g.fill(); g.fillStyle = INK; g.beginPath(); g.arc(-.54, -.08, .055, 0, TURN); g.fill(); g.restore();
    g.strokeStyle = c.pale; g.lineWidth = .045; for (const k of [0, .5]) { const q = (p + k) % 1; g.globalAlpha = 1 - q; g.beginPath(); g.arc(-.72 + .1 * wave(q * 2), -.30 - .7 * q, .05 + .07 * q, 0, TURN); g.stroke(); } g.globalAlpha = 1;
  },
  eye(g, p, c) {
    const o = Math.max(.04, Math.min(1, 1.5 * rise(p))), look = .22 * wave(p); const lens = () => { g.beginPath(); g.moveTo(-.94, 0); g.quadraticCurveTo(0, -1.15 * o, .94, 0); g.quadraticCurveTo(0, 1.15 * o, -.94, 0); g.closePath(); };
    g.fillStyle = c.b; g.beginPath(); g.ellipse(0, 0, .98, .74, 0, 0, TURN); g.fill(); g.save(); lens(); g.fillStyle = PAPER; g.fill(); g.clip(); g.fillStyle = c.a; g.beginPath(); g.arc(look, 0, .40, 0, TURN); g.fill(); g.fillStyle = INK; g.beginPath(); g.arc(look, 0, .20, 0, TURN); g.fill(); g.fillStyle = PAPER; g.beginPath(); g.arc(look + .11, -.12, .07, 0, TURN); g.fill(); g.restore();
    g.strokeStyle = INK; g.lineWidth = .07; lens(); g.stroke(); g.lineWidth = .06; g.lineCap = "round"; for (let i = -2; i <= 2; i++) { const x = i * .30; g.beginPath(); g.moveTo(x, -.56 * o * (1 - x * x)); g.lineTo(x * 1.28, -.56 * o * (1 - x * x) - .26); g.stroke(); }
  },
  star(g, p, c, v) {
    const n = v.points; for (const [q, dye, m] of [[1, c.b, 1], [.74, c.a, -1], [.46, c.pale, 1], [.22, c.c, -1]]) { g.save(); g.rotate(m * p * TURN / n); const s = q * (.80 + .20 * wave(p + q)); g.fillStyle = dye; g.beginPath(); for (let i = 0; i < n * 2; i++) { const a = i * Math.PI / n, r = s * (i % 2 ? v.sharp : 1); g.lineTo(r * Math.sin(a), -r * Math.cos(a)); } g.closePath(); g.fill(); g.restore(); }
  },
  moon(g, p, c) {
    g.fillStyle = c.b; g.beginPath(); g.arc(0, 0, .80, 0, TURN); g.fill(); const k = Math.cos(p * TURN), right = p < .5; g.fillStyle = c.pale; g.beginPath(); g.arc(0, 0, .80, -Math.PI / 2, Math.PI / 2, !right); g.ellipse(0, 0, Math.abs(k) * .80, .80, 0, Math.PI / 2, -Math.PI / 2, right ? k > 0 : k < 0); g.fill(); // the edge of the light
    g.fillStyle = c.a; for (const [x, y, q] of [[-.28, -.22, .13], [.24, .10, .17], [-.10, .38, .09]]) { g.globalAlpha = .5; g.beginPath(); g.arc(x, y, q, 0, TURN); g.fill(); } g.globalAlpha = 1; for (let i = 0; i < 3; i++) { const s = .06 + .09 * rise(p + i / 3), x = [-.92, .90, .62][i], y = [-.72, -.60, .86][i]; g.fillStyle = c.c; g.beginPath(); for (let j = 0; j < 8; j++) { const a = j * TURN / 8, r = j % 2 ? s * .35 : s * 1.4; g.lineTo(x + r * Math.sin(a), y - r * Math.cos(a)); } g.fill(); }
  },
  walker(g, p, c) {
    const hop = .06 * Math.cos(p * TURN * 2), leg = (q, dye) => { const a = .62 * wave(q), lift = Math.max(0, Math.cos(q * TURN)) * .34; g.strokeStyle = dye; g.lineWidth = .15; g.lineCap = g.lineJoin = "round"; const x = Math.sin(a) * .62, y = .86 - lift; g.beginPath(); g.moveTo(0, .20 + hop); g.quadraticCurveTo(x * .3 - .20, (y + .2) / 2, x, y); g.lineTo(x - .20, y + .02); g.stroke(); }; leg(p + .5, c.b); g.fillStyle = c.a; g.beginPath(); g.ellipse(0, -.22 + hop, .52, .60, 0, 0, TURN); g.fill(); g.fillStyle = c.pale; g.beginPath(); g.ellipse(-.12, -.02 + hop, .30, .34, 0, 0, TURN); g.fill();
    g.fillStyle = PAPER; g.beginPath(); g.arc(-.22, -.42 + hop, .17, 0, TURN); g.fill(); g.fillStyle = INK; g.beginPath(); g.arc(-.27, -.42 + hop, .08, 0, TURN); g.fill(); g.fillStyle = c.c; g.beginPath(); g.moveTo(-.48, -.30 + hop); g.lineTo(-.84, -.20 + hop); g.lineTo(-.46, -.12 + hop); g.fill(); g.strokeStyle = c.c; g.lineWidth = .08; for (const k of [-.2, 0, .2]) { g.beginPath(); g.moveTo(.06, -.78 + hop); g.quadraticCurveTo(.10 + k, -.95, .16 + k + .1 * wave(p), -1.02 + hop); g.stroke(); } leg(p, c.a);
  },
  jelly(g, p, c) {
    const s = wave(p), w = .62 + .16 * s, h = .66 - .14 * s, y = -.12 - .14 * wave(p - .15); g.lineCap = "round"; for (let i = -2; i <= 2; i++) { g.strokeStyle = i % 2 ? c.c : c.b; g.lineWidth = .085; g.beginPath(); for (let k = 0; k <= 8; k++) { const t = k / 8; g.lineTo(i * w * .36 * (1 - .15 * t) + .12 * t * Math.sin(p * TURN - t * 5 + i), y + t * (.98 - y)); } g.stroke(); }
    g.fillStyle = c.a; g.beginPath(); g.moveTo(-w, y + .06); g.bezierCurveTo(-w * .98, y - h * 1.25, w * .98, y - h * 1.25, w, y + .06); for (let i = 5; i >= 0; i--) { const x = mix(-w, w, i / 6), x1 = mix(-w, w, (i + 1) / 6); g.quadraticCurveTo((x + x1) / 2, y + .22, x, y + .06); } g.fill(); g.fillStyle = c.pale; for (const [x, q] of [[-.34, .10], [0, .13], [.34, .09]]) { g.beginPath(); g.arc(x * w * 1.3, y - h * .42, q, 0, TURN); g.fill(); }
  },
};
const KINDS = Object.keys(FIGURES);

/** Paints a record with radius 1 around 0,0. shares: [{color, share}]. Returns {frames, kind}: how many figures stand around. */
function paintRecord(g, hex, shares) {
  const r = randomFrom(hex), kind = KINDS[parseInt(hex.slice(0, 2), 16) % KINDS.length], order = [...shares].sort((a, b) => b.share - a.share).map((s) => s.color);
  // The code picks the ground. If the largest network is the ground, the others give the figures;
  // on any other ground the largest network gives the main figures. So the shares can always be seen.
  const top = VINYL[order[0] % 6], next = VINYL[(order[1] ?? order[0]) % 6], pick = r.pick(["deep", "bright", "black", "paper", "black", "paper", "second"]), own = pick === "deep" || pick === "bright";
  const [base, second] = { deep: [top[1], top[0]], bright: [top[0], top[2]], black: ["#1b1f1e", "#39413e"], paper: ["#f0e5c8", "#dccb9f"], second: [next[1], next[0]] }[pick], white = pick === "paper" ? "#ffffff" : PAPER;
  const other = (k) => order[(k + (own ? 1 : 0)) % order.length], skip = pick === "second" && order.length > 2 ? order[1] : null; // figures never have the colour of the ground
  const dyes = (k) => { const list = order.filter((x) => x !== skip && !(own && x === order[0])), use = list.length ? list : order, a = VINYL[use[k % use.length] % 6], b = VINYL[use[(k + 1) % use.length] % 6]; return use.length > 1 ? { a: a[0], b: pick === "paper" ? b[0] : b[2], c: pick === "paper" ? b[1] : b[0], pale: white } : own ? { a: a[2], b: a[3], c: INK, pale: white } : { a: a[0], b: a[2], c: a[1], pale: white }; };
  const layout = r.pick(["one", "two", "rows"]), n = layout === "one" ? r.pick([8, 9, 10]) : layout === "two" ? r.pick([11, 12, 13]) : r.pick([14, 15, 16]), v = { petals: r.whole(5, 9), points: r.whole(4, 8), sharp: r.range(.42, .72) };
  const disc = (q, dye) => { g.fillStyle = dye; g.beginPath(); g.arc(0, 0, q, 0, TURN); g.fill(); };
  /** A band of count parts. count = k·n + 1 or − 1 makes it travel. */
  const rays = (r0, r1, count, dye, lean = 0) => { g.fillStyle = dye; for (let i = 0; i < count; i++) { const a = i * TURN / count, b = a + TURN / count / 2, p = (t, q) => [q * Math.sin(t), -q * Math.cos(t)]; g.beginPath(); g.moveTo(...p(a, r0)); g.lineTo(...p(a + lean, r1)); g.lineTo(...p(b + lean, r1)); g.lineTo(...p(b, r0)); g.fill(); } };
  const ripple = (q, high, count, dye, wide) => { g.strokeStyle = dye; g.lineWidth = wide; g.beginPath(); for (let i = 0; i <= 720; i++) { const a = i * TURN / 720, s = q + high * Math.sin(a * count); g.lineTo(s * Math.sin(a), -s * Math.cos(a)); } g.closePath(); g.stroke(); };
  const dots = (q, size, count, dye) => { g.fillStyle = dye; for (let i = 0; i < count; i++) { const a = i * TURN / count; g.beginPath(); g.arc(q * Math.sin(a), -q * Math.cos(a), size, 0, TURN); g.fill(); } };
  const row = (name, q, room, k, shift = 0) => { const s = Math.min(room, Math.PI / n * q * .98); for (let i = 0; i < n; i++) { g.save(); g.rotate((i + shift) * TURN / n); g.translate(0, -q); g.scale(s, s); FIGURES[name](g, i / n, dyes(k), v); g.restore(); } };
  const way = () => r.pick([-1, 1]), third = VINYL[other(0) % 6];
  disc(.985, base); const back = r.pick(["rays", "swirl", "ripples", "dots"]);
  if (back === "rays") rays(LABEL, .985, n * r.whole(1, 2) + way(), second); if (back === "swirl") rays(LABEL, .985, n + way(), second, r.range(.4, .9) * way());
  if (back === "ripples") for (let k = 0; k < 6; k++) ripple(.46 + k * .095, .016, n * 2 + (k % 2 ? 1 : -1), second, .022); if (back === "dots") for (let k = 0; k < 7; k++) dots(.46 + k * .078, .012 + .0028 * k, n * 3 + (k % 2 ? 1 : -1), second);
  disc(LABEL + .035, base); if (layout === "one") { row(kind, .705, .235, 0); }
  if (layout === "two") { row(kind, .775, .165, 0); ripple(.592, .012, n * 2 + way(), third[2], .014); row(r.pick(["star", "ball", "moon", "flower", "eye"].filter((x) => x !== kind)), .508, .068, 1); }
  if (layout === "rows") { row(kind, .815, .135, 0); row(kind, .575, .11, 1, .5); }
  const edge = r.pick(["beads", "teeth", "wave"]); g.strokeStyle = INK; g.lineWidth = .052; g.beginPath(); g.arc(0, 0, .962, 0, TURN); g.stroke(); if (edge === "beads") dots(.962, .013, n * 4 + way(), third[2]); if (edge === "teeth") rays(.940, .984, n * 4 + way(), third[0]); if (edge === "wave") ripple(.962, .012, n * 4 + way(), PAPER, .009);
  // The label.
  const face = r.pick([PAPER, third[0], VINYL[other(1) % 6][2]]), mark = face === PAPER ? third[0] : INK; disc(LABEL + .012, INK); disc(LABEL, face); rays(.23, .37, n * 2 + way(), mark, r.range(-.3, .3)); disc(.30, face); dots(.255, .017, n, base); g.save(); g.scale(.20, .20); FIGURES.star(g, 0, { a: base, b: mark, c: PAPER, pale: face === PAPER ? third[2] : PAPER }, { points: n, sharp: v.sharp }); g.restore(); return { frames: n, kind };
}
