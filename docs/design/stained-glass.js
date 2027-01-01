/*
 * PROTOTYPE ONLY. The Downloads screen in the final design. All rules are in docs/design.md.
 *
 * Layers, from back to front:
 *   close  the wall and the window while downloading. A pane is painted only when it changes.
 *   night, light  the whole church, dark and with the sun. Painted once; only the ending shows them.
 *   art    the picture in the window. Empty until the download is complete.
 *   flow   everything that moves: streams, hot glass, falling glass.
 */
"use strict";
const $ = (s) => document.querySelector(s), calmNow = () => calm.matches;
/* sharp: picture points for one point of the page. widest: limit for large screens. halo: soft light around streams.
   light: sharpness of the sunlit church. glints: bright drops that run in the whole stream, or only in its visible first and last part. */
const LEVELS_OF_QUALITY = {
  High: { sharp: 2, widest: 2560, halo: true, light: .8, glints: true },
  Medium: { sharp: 1.25, widest: 1920, halo: true, light: .7, glints: true },
  Low: { sharp: 1, widest: 1366, halo: false, light: .5, glints: false },
};
// Without a graphics chip the processor paints everything. Then 30 frames are enough: the download needs the processor too.
const chip = !!document.createElement("canvas").getContext("webgl2", { failIfMajorPerformanceCaveat: true });
let quality = LEVELS_OF_QUALITY.High, W = 0, H = 0, ratio = 1, rim = rimFor(3), view = null, scene = null, near = null, dawn = null, grain = null;
let live = null, clock = 0, end = null, notice = null, index = new Map();
let panes = [], streams = [], drops = new Map(), leaving = [], hot = new Map(), glints = [], shards = [], checked = 0;
let chosen = null; // the network that the user watches, chosen with a click
const wall = $("#close").getContext("2d", { alpha: false }), flow = $("#flow").getContext("2d"), glows = [];
const numberOf = (id) => index.get(id) ?? 5, dyeOf = (id) => JEWELS[numberOf(id) % JEWELS.length], watched = () => (end ? null : chosen);

/* ================= places ================= */
/** view: the window while downloading. scene: the same window in the church, seen from further away. near: where things move. */
function placeAll() {
  W = $("#view").clientWidth; H = $("#view").clientHeight; const narrow = W < 820; document.body.classList.toggle("narrow", narrow);
  ratio = chip ? Math.min(devicePixelRatio || 1, quality.sharp, quality.widest / W) : Math.min(1, 1920 / W); // without a chip: exact size, because stretching costs more than it saves
  const board = $("#board").style;
  if (narrow) {
    const R = Math.min(W * .47, H * .255) / rim; view = { x: W / 2, y: H - R * rim - 8, R }; scene = { x: W / 2, y: view.y - R * .10, r: R * .80 };
    Object.assign(board, { left: "4%", top: "10px", width: "92%", height: `${view.y - R * rim - 30}px` }); near = { x: 0, y: Math.max(0, view.y - R * rim - 70) };
  } else {
    const R = Math.min(H * .485, W * .305) / rim, x = Math.min(W * .968 - R * rim, W * .668), wide = Math.min(W * .33, x - R * rim - W * .055); view = { x, y: H * .5, R }; scene = { x, y: H * .365, r: Math.min(H * .47, W * .30) / 1.1 * .69 };
    Object.assign(board, { left: "2.8%", top: "3.4%", width: `${wide}px`, height: "93.5%" }); near = { x: Math.max(0, W * .028 + wide - 50), y: 0 };
  }
  near.w = Math.ceil(Math.min(W, view.x + view.R * rim + 30) - near.x); near.h = Math.ceil(H - near.y); scene.floor = Math.min(scene.y + scene.r * 1.30, H * .9);
}
const size = (canvas, x, y, w, h, s) => { canvas.width = Math.round(w * s); canvas.height = Math.round(h * s); Object.assign(canvas.style, { left: `${x}px`, top: `${y}px`, width: `${w}px`, height: `${h}px` }); return canvas.getContext("2d"); };
const lightScale = () => (chip ? quality.light : ratio); // without a chip, a picture of the exact size is the cheapest one
function resize() {
  placeAll(); const zoom = view.R / scene.r, s = chip ? Math.min(ratio * 1.1, 1920 / W) : ratio, box = scene.r * rim;
  const night = size($("#night"), 0, 0, W, H, s); night.scale(s, s); paintNave(night, W, H, scene); size($("#close"), 0, 0, W, H, Math.min(ratio, 1.5));
  size($("#art"), scene.x - box, scene.y - box, box * 2, box * 2, ratio * zoom); size($("#light"), 0, 0, W, H, lightScale()); size($("#flow"), near.x, near.y, near.w, near.h, ratio);
  $("#world").style.transformOrigin = `${scene.x}px ${scene.y}px`; grain ??= glassGrain(900); dawn = null; board.key = ""; moved = ""; if (!live) return;
  paintAll(); if (end) { paintEnd(); if (end.at !== null) while (end.steps?.length) end.steps.shift()(); } // another size must not start the ending again
}
/** Radius 1 = the panes, and 0,0 = the middle of the window. */
const onWindow = (g) => { const q = g.canvas.width / W; g.setTransform(q * view.R, 0, 0, q * view.R, q * view.x, q * view.y); };
const onArt = (g) => { const k = g.canvas.width / 2 / rim; g.setTransform(k, 0, 0, k, k * rim, k * rim); };
/** A dark side behind the text. Painted into the walls, so that it is not one more layer to mix in every frame. */
function paintShade(g) {
  const narrow = document.body.classList.contains("narrow"), l = narrow ? g.createLinearGradient(0, 0, 0, H * .56) : g.createLinearGradient(0, 0, W * .46, 0); for (const [k, c] of [[0, "#080605e8"], [narrow ? .68 : .52, "#080605c8"], [1, "#08060500"]]) l.addColorStop(k, c); g.fillStyle = l; g.fillRect(0, 0, narrow ? W : W * .46, narrow ? H * .56 : H);
}

/* ================= the window ================= */
/** Pieces lie in rings, in file order: from the middle outwards, clockwise. Panes are about square, for any number of pieces. */
function layPanes(count) {
  const heart = count > 6 ? .11 : 0, side = Math.sqrt(Math.PI * (1 - heart * heart) / count), rings = clamp(Math.round((1 - heart) / side), 1, count), middle = (k) => heart + (k + .5) * (1 - heart) / rings;
  const total = Array.from({ length: rings }, (_, k) => middle(k)).reduce((a, b) => a + b, 0); panes = []; let from = 0, area = 0;
  for (let k = 0; k < rings; k++) {
    area += middle(k) / total; const to = k === rings - 1 ? count : Math.max(from + 1, Math.round(count * area)), n = to - from, r0 = heart + k * (1 - heart) / rings;
    for (let i = 0; i < n; i++) panes.push(makePane(i * TURN / n, (i + 1) * TURN / n, r0, r0 + (1 - heart) / rings, n)); from = to;
  }
}
function makePane(a0, a1, r0, r1, n) {
  const gap = .0085, bar = .0125, p = new Path2D(), low = r0 + bar, high = r1 - bar, turn = (q) => Math.min(gap / Math.max(q, .03), (a1 - a0) * .3), c = Math.min((high - low) * .34, (a1 - a0) * high * .3), q = -Math.PI / 2, outline = [];
  if (n === 1) p.arc(0, 0, high, 0, TURN);
  else {
    const s = high - c, w = c / high * .95; p.moveTo(...at(a0 + turn(low), low)); p.lineTo(...at(a0 + turn(s), s)); p.quadraticCurveTo(...at(a0 + turn(high), high), ...at(a0 + turn(high) + w, high)); p.arc(0, 0, high, a0 + turn(high) + w + q, a1 - turn(high) - w + q);
    p.quadraticCurveTo(...at(a1 - turn(high), high), ...at(a1 - turn(s), s)); p.lineTo(...at(a1 - turn(low), low)); p.arc(0, 0, low, a1 - turn(low) + q, a0 + turn(low) + q, true); p.closePath();
  }
  for (let i = 0; i <= 6; i++) for (const r of [low, high]) outline.push(at(mix(a0, a1, i / 6), r)); const ys = outline.map((o) => o[1]), xs = outline.map((o) => o[0]), a = (a0 + a1) / 2, deep = (low + high) / 2;
  return { a0, a1, a, r0, r1, deep, path: p, top: Math.min(...ys), foot: Math.max(...ys), left: Math.min(...xs), right: Math.max(...xs), mid: at(a, deep), pour: at(a, deep), pool: Math.min(high - low, (a1 - a0) * deep) * .33, shown: null, back: null };
}
function paintAll() {
  const g = wall, q = g.canvas.width / W, zoom = view.R / scene.r, r = randomFrom("1f2e3d4c".repeat(8));
  g.setTransform(q * zoom, 0, 0, q * zoom, q * (view.x - scene.x * zoom), q * (view.y - scene.y * zoom)); g.drawImage($("#night"), 0, 0, W, H); g.setTransform(q, 0, 0, q, 0, 0); paintShade(g); onWindow(g);
  const face = g.createRadialGradient(-.3, .5, .1, 0, 0, 1.2); face.addColorStop(0, "#7d6a55"); face.addColorStop(1, "#4a3f35"); g.fillStyle = face; g.fill(disc(0, 0, rim)); g.save(); g.clip(disc(0, 0, rim));
  for (let i = 0; i < 1500; i++) { const [x, y] = at(r() * TURN, Math.sqrt(r()) * rim); g.fillStyle = r() < .5 ? "#0000001c" : "#ffffff12"; g.fillRect(x, y, r.range(.003, .02), r.range(.002, .008)); } g.restore(); g.strokeStyle = "#0008"; g.lineWidth = .012; g.stroke(disc(0, 0, rim - .006));
  live.networks.forEach((n, k) => { const o = disc(0, 0, laneOf(k)); g.strokeStyle = "#130d0a"; g.lineWidth = LANE * .72; g.stroke(o); g.strokeStyle = blend(dyeOf(n.id)[1], "#130d0a", .62); g.lineWidth = LANE * .46; g.stroke(o); }); // one channel for each network, lightly in its colour
  panes.forEach((p) => { p.shown = null; g.strokeStyle = "#b39b7d66"; g.lineWidth = .011; g.save(); g.translate(.002, .0035); g.stroke(p.path); g.restore(); g.strokeStyle = "#120c09"; g.lineWidth = .009; g.stroke(p.path); });
  if (panes.length > 6) { g.fillStyle = "#8a7459"; g.fill(disc(0, 0, .092)); g.strokeStyle = "#1a120d"; g.lineWidth = .008; g.stroke(disc(0, 0, .092)); for (let i = 0; i < 6; i++) { g.fillStyle = i % 2 ? "#a58c6c" : "#5c4c3b"; g.fill(petal(i * TURN / 6, .008, .082, .5)); } }
  panes.forEach((_, i) => paintPane(i));
}
/** One pane at rest. Painted again only if its state changed. */
function paintPane(i) {
  const p = panes[i], piece = live.map[i], h = hot.get(i), done = piece.state === DONE && (!h || clock - h.at > POUR.set - .1), gold = i < checked && !p.gone, key = `${done} ${done && piece.network} ${p.back} ${gold} ${p.gone}`; if (p.shown === key) return; p.shown = key;
  const g = wall, box = [p.left - .01, p.top - .01, p.right - p.left + .02, p.foot - p.top + .02]; onWindow(g); g.save(); g.clip(p.path);
  if (done && !p.gone) {
    const dye = dyeOf(piece.network), vary = (i * 7919 % 13) / 13 - .5, c = blend(dye[0], vary > 0 ? dye[2] : dye[1], Math.abs(vary) * .6), [x, y] = p.mid, q = (p.r1 - p.r0) * .95, l = g.createRadialGradient(x - q * .2, y - q * .25, 0, x, y, q);
    l.addColorStop(0, blend(c, "#ffffff", .10)); l.addColorStop(.55, blend(c, "#0a0808", .20)); l.addColorStop(1, blend(c, "#0a0808", .50)); g.fillStyle = l; g.fillRect(...box);
    g.globalCompositeOperation = "overlay"; g.globalAlpha = .8; const turn = i * 37 % 5 * .13; g.drawImage(grain, 900 * turn, 900 * (i * 17 % 6) * .1, 300, 300, box[0], box[1], box[2], box[2] + box[3]); g.globalAlpha = 1; g.globalCompositeOperation = "source-over";
  } else { // empty: the night outside
    const sky = g.createLinearGradient(0, -1, 0, 1); sky.addColorStop(0, "#101a30"); sky.addColorStop(1, "#2a3c58"); g.fillStyle = sky; g.fillRect(...box);
    for (let k = 0; k < 3; k++) { const s = Math.sin(i * 91.7 + k * 47.3) * 4375.5, u = s - Math.floor(s), v = (s * 7.31) - Math.floor(s * 7.31); g.fillStyle = `rgba(226,234,255,${.25 + .5 * u})`; g.fill(disc(mix(p.left, p.right, v), mix(p.top, p.foot, u), .0022 + .0016 * v)); }
    if (p.back) { g.strokeStyle = p.back; g.lineWidth = .02; g.setLineDash([.022, .016]); g.stroke(p.path); g.setLineDash([]); } // a network left this pane unfinished
  }
  g.strokeStyle = "#0006"; g.lineWidth = .022; g.stroke(p.path); if (p.crack && !p.gone) { g.strokeStyle = "#07060a"; g.lineWidth = .0065; g.stroke(p.crack); g.strokeStyle = "#ffffff70"; g.lineWidth = .002; g.translate(.003, .003); g.stroke(p.crack); } g.restore();
  g.strokeStyle = gold ? "#f0cf86" : "#120c09"; g.lineWidth = gold ? .0085 : .007; g.stroke(p.path);
}

/* ================= streams ================= */
/** The order that avoids crossings: the mouth that the clockwise streams pass first belongs to the inner channel. */
const laneOf = (k) => { const n = live.networks.length, slot = document.body.classList.contains("narrow") ? k : n - 1 - k; return RIM_START + LANE * (slot + .5); };
/** Finds the numbered mouths beside the list, and where each stream enters the window. */
function placeMouths() {
  const box = $("#view").getBoundingClientRect(), narrow = document.body.classList.contains("narrow"), n = live.networks.length;
  streams = live.networks.map((net, k) => {
    const b = $("#networks").children[k].querySelector("i").getBoundingClientRect(), old = streams[k], lane = laneOf(k), x = (b.left + b.width / 2 - box.left - view.x) / view.R, y = (b.top + b.height / 2 - box.top - view.y) / view.R;
    const s = narrow ? clamp(x / rim, -.62 + k * .05, .62 - (n - 1 - k) * .05) : Math.min(y / rim, .84 - (n - 1 - k) * .11), start = narrow ? Math.asin(s) : -Math.PI / 2 - Math.asin(clamp(s, -.8, .9));
    return { id: net.id, x, y, lane, start, pipe: old?.pipe ?? 0, reach: old?.reach ?? 0, run: old?.run ?? 0, cold: old?.cold ?? null };
  });
}
/** A place in the pane for the drop, away from other drops. */
function choosePour(p) {
  const others = [...drops.values()].map((d) => d.a), room = (p.a1 - p.a0) * .22, space = (a) => Math.min(9, ...others.map((b) => Math.abs(near0(a - b)))); let best = p.a; for (const a of [p.a - room, p.a + room]) if (space(a) > space(best) + .02 && space(best) < .09) best = a; p.pour = at(best, p.deep); return best;
}
const near0 = (a) => a - Math.round(a / TURN) * TURN; // the same angle, between minus half a turn and half a turn
function moveStreams(d, dt) {
  const still = calmNow();
  d.map.forEach((m, i) => {
    const busy = d.state === "downloading" && (m.state === FETCHING || m.state === SAVING), old = drops.get(i);
    if (old && (!busy || old.id !== m.network)) { drops.delete(i); if (!still) leaving.push({ ...old, gone: clock, cold: m.state !== DONE }); }
    if (busy && !drops.has(i)) { const a = choosePour(panes[i]); drops.set(i, { id: m.network, pane: i, a, pour: panes[i].pour, long: 0, grown: 0 }); }
  });
  leaving = leaving.filter((o) => clock - o.gone < (o.cold ? .9 : .35));
  for (const s of streams) {
    const n = d.networks.find((x) => x.id === s.id), mine = [...drops.values()].filter((o) => o.id === s.id), need = Math.max(0, ...mine.map((o) => clockwise(s.start, o.a)));
    if (n.status === "disconnected") s.cold ??= clock; else if (s.cold !== null) Object.assign(s, { cold: null, pipe: 0, reach: 0 });
    if (s.cold !== null) continue; const on = mine.length > 0 || (d.state === "downloading" && s.pipe > 0);
    if (still) { s.pipe = on ? 1 : 0; s.reach = need; for (const o of mine) o.long = o.grown = 1; continue; }
    s.pipe = clamp(s.pipe + (on ? dt / .35 : -dt / .6)); if (s.pipe === 1 || !on) s.reach += clamp((need - s.reach) * (1 - Math.exp(-dt * 6)) + Math.sign(need - s.reach) * dt * .3, -Math.abs(need - s.reach), Math.abs(need - s.reach)); s.run += (.045 + n.speed / MB * .045) * dt;
    for (const o of mine) if (s.reach >= clockwise(s.start, o.a) - .03) { o.long = clamp(o.long + dt / .3); if (o.long === 1) o.grown = clamp(o.grown + dt / .4); }
  }
}
/** The line of a stream, from its mouth and along its channel. */
function streamPath(g, s) {
  const [x, y] = at(s.start, s.lane), q = -Math.PI / 2; g.beginPath(); g.moveTo(s.x, s.y); g.lineTo(mix(s.x, x, s.pipe), mix(s.y, y, s.pipe)); if (s.reach > .001) g.arc(0, 0, s.lane, s.start + q, s.start + s.reach + q);
}
/** For the level Low: the glints run only from the mouth to the channel, which is a short line and cheap to draw. */
function lineOf(g, s) { const path = () => streamPath(g, s); path.long = true; path.short = () => streamPath(g, { ...s, reach: 0 }); return path; }
function strokeStream(g, s, n, path, look) {
  const wide = LANE * (.42 + .26 * clamp(n.speed / MB / 8)) * (look === "watched" ? 1.18 : 1), dye = dyeOf(s.id), cold = s.cold !== null; path();
  if (look === "watched") { g.strokeStyle = "#fff6dc"; g.lineWidth = wide * 1.75; g.stroke(); } else if (quality.halo && !cold && look !== "dim") { const a = g.globalAlpha; g.globalAlpha = a * .20; g.strokeStyle = blend(dye[0], "#ff8a30", .35); g.lineWidth = wide * 3.2; g.stroke(); g.globalAlpha = a; }
  g.strokeStyle = "#0d0806"; g.lineWidth = wide * 1.42; g.stroke(); g.strokeStyle = cold ? blend(dye[1], "#3a3632", .6) : look === "dim" ? blend(dye[1], "#17100c", .35) : dye[0]; g.lineWidth = wide; g.stroke(); if (cold || look === "dim") return;
  g.strokeStyle = blend(dye[2], "#ffe2a0", .30); g.lineWidth = wide * .42; g.stroke(); if (calmNow()) return; if (!quality.glints && s.reach > .001 && path.long) path.short();
  g.strokeStyle = "#fffbe9"; g.lineWidth = wide * .40; g.setLineDash([.05, .25]); g.lineDashOffset = -s.run; g.stroke(); g.setLineDash([]);
}
function drawDrop(g, o, s, n, look) {
  const since = o.gone === undefined ? 0 : (clock - o.gone) / (o.cold ? .9 : .35), from = at(o.a, mix(s.lane, panes[o.pane].deep, o.gone !== undefined && !o.cold ? since : 0)), to = at(o.a, mix(s.lane, panes[o.pane].deep, o.long));
  g.save(); if (o.cold) g.globalAlpha = 1 - smooth(since); strokeStream(g, { ...s, cold: o.cold ? 1 : s.cold }, n, () => { g.beginPath(); g.moveTo(...from); g.lineTo(...to); }, look); g.restore();
}
function drawFlow(d) {
  const g = flow; g.setTransform(1, 0, 0, 1, 0, 0); g.clearRect(0, 0, g.canvas.width, g.canvas.height); if (end?.done) return; const k = view.R * ratio; g.setTransform(k, 0, 0, k, (view.x - near.x) * ratio, (view.y - near.y) * ratio); g.lineJoin = "round"; g.lineCap = "round";
  const who = watched(), look = (id) => (who === null ? "plain" : id === who ? "watched" : "dim"), order = [...streams].sort((a, b) => (a.id === who) - (b.id === who)), netOf = (id) => d.networks.find((n) => n.id === id);
  if (who !== null) showPanesOf(g, d, who);
  if (!end) {
    for (const s of streams) { const [x, y] = at(s.start, s.lane); for (const [w, c] of [[1.06, "#120c09"], [.9, "#5d4c3c"], [.62, "#1c1410"]]) { g.strokeStyle = c; g.lineWidth = LANE * w; g.beginPath(); g.moveTo(s.x, s.y); g.lineTo(x, y); g.stroke(); } } // stone gutters
    for (const s of order) { if (!s.pipe) continue; const age = s.cold === null ? 0 : (clock - s.cold) / 1.1; if (age >= 1 || (s.cold !== null && calmNow())) continue; g.globalAlpha = 1 - smooth(age); strokeStream(g, s, netOf(s.id), lineOf(g, s), look(s.id)); g.globalAlpha = 1; }
    for (const s of order) { const n = netOf(s.id), mine = [...leaving, ...drops.values()].filter((o) => o.id === s.id); for (const o of mine) if (o.long > 0) drawDrop(g, o, s, n, look(s.id)); for (const o of mine) { const fade = o.gone === undefined ? 1 : o.cold ? 1 - smooth((clock - o.gone) / .8) : 0; if (fade && o.grown) { g.globalAlpha = look(s.id) === "dim" ? .45 : 1; drawPool(g, panes[o.pane], easeOut(o.grown) * fade, o.cold ? [dyeOf(o.id)[1], "#2a2420", "#6b6058"] : dyeOf(o.id), calmNow() ? 0 : clock * 2.2 + o.pane, String(numberOf(o.id) + 1)); g.globalAlpha = 1; } } }
  }
  for (const [i, h] of hot) drawPour(g, { ...panes[i], pour: h.pour }, clock - h.at, dyeOf(h.id), glows[numberOf(h.id)] ??= glowPicture(blend(dyeOf(h.id)[2], "#ffa64a", .55)));
  for (const s of glints) { g.globalAlpha = (1 - (clock - s.at) / .45) * .55; g.fillStyle = "#ffeebc"; g.fill(panes[s.pane].path); } g.globalAlpha = 1;
  for (const s of shards) { const t = clock - (end.at ?? clock) - s.wait, p = panes[s.pane]; if (t < 0) { g.fillStyle = s.color; g.fill(p.path); continue; } const [x, y] = p.mid; g.save(); g.translate(x + s.vx * t, y + 2.4 * t * t); g.rotate(s.spin * t); g.translate(-x, -y); g.fillStyle = s.color; g.fill(p.path); g.strokeStyle = "#ffffff50"; g.lineWidth = .004; g.stroke(p.path); g.restore(); }
}
/** Watching a network: its finished panes get a light edge, all other finished panes step back. */
function showPanesOf(g, d, who) {
  const key = `${who} ${d.map.filter((m) => m.state === DONE).length}`; if (showPanesOf.key !== key) { const mine = new Path2D(), rest = new Path2D(); d.map.forEach((m, i) => m.state === DONE && (m.network === who ? mine : rest).addPath(panes[i].path)); Object.assign(showPanesOf, { key, mine, rest }); }
  g.fillStyle = "#080605a0"; g.fill(showPanesOf.rest); g.strokeStyle = "#fff2cf"; g.lineWidth = .010; g.stroke(showPanesOf.mine);
}

/* ================= endings ================= */
const PULL = [1.5, 4.6]; // seconds after the end: we step back from the window
function ending() {
  const e = { t: 0, sun: 0, pull: 0, light: 0 }; if (!end) return e; if (end.at === null || end.steps?.length) end.at = clock; e.t = calmNow() ? 99 : clock - end.at; if (end.kind === "wrong") return e; // the clock starts when the ending is first seen
  return { t: e.t, sun: clamp((e.t - .35) / 2.3), pull: smooth((e.t - PULL[0]) / (PULL[1] - PULL[0])), light: smooth((e.t - 1.5) / 2.4) };
}
/** Plans the picture and its light: small steps, one for each frame, so that nothing ever stops. The sun waits for them. */
function paintEnd() {
  if (end.kind === "wrong") { crackAll(); return; }
  const soft = end.kind === "none"; let glass = null, beams = null;
  end.steps = [paintArt, () => { finishArt(soft); }, () => { glass = shineOnStone(soft); }, paintNight, () => { beams = paintBeams(glass, soft); }, () => dawnWall(), () => paintMorning(beams)];
}
function paintArt() {
  const g = $("#art").getContext("2d"), full = g.canvas.width;
  const shares = live.networks.map((n, i) => ({ color: i, share: n.saved_bytes / live.total_bytes })).filter((n) => n.share);
  g.setTransform(1, 0, 0, 1, 0, 0); g.globalAlpha = 1; g.globalCompositeOperation = "source-over"; g.clearRect(0, 0, full, full); onArt(g); g.save(); g.clip(disc(0, 0, .992)); paintGlass(g, live.sha256, shares); g.restore();
}
/** Hand-made glass with the sun behind it, or frosted glass under a grey sky if nobody has checked the file. */
function finishArt(soft) {
  const g = $("#art").getContext("2d"), all = new Path2D(), full = g.canvas.width; panes.forEach((p) => all.addPath(p.path)); if (panes.length > 6) all.addPath(disc(0, 0, .084));
  const tint = (mode, a, b, x, y) => { g.globalCompositeOperation = mode; const l = g.createRadialGradient(x, y, 0, x, y, 1.35); l.addColorStop(0, a); l.addColorStop(1, b); g.fillStyle = l; g.fillRect(-1, -1, 2, 2); }; g.save(); g.clip(disc(0, 0, .992));
  if (soft) { const copy = sheet(full, full), q = copy.getContext("2d"); q.filter = `saturate(.62) brightness(1.10) blur(${(full / 260).toFixed(1)}px)`; q.drawImage(g.canvas, 0, 0); g.save(); g.setTransform(1, 0, 0, 1, 0, 0); g.drawImage(copy, 0, 0); g.restore(); g.fillStyle = "#dfe6e42e"; g.fillRect(-1, -1, 2, 2); }
  g.globalCompositeOperation = "overlay"; g.globalAlpha = .75; g.drawImage(grain, -1, -1, 2, 2); tint("soft-light", soft ? "#e8eef060" : "#fff7dc", soft ? "#10161c70" : "#3a281858", .1, .35); g.globalAlpha = 1; if (!soft) tint("color-dodge", "#5c5344", "#3a342c", 0, .25); g.restore();
  g.strokeStyle = "#0d090877"; g.lineWidth = .006; g.stroke(all); g.strokeStyle = "#0d0908"; g.lineWidth = .014; g.stroke(disc(0, 0, .994)); // the pieces stay visible as fine bars
}
/** Light on the stone beside the glass. Returns a small picture of the window for the beams. */
function shineOnStone(soft) {
  const g = $("#art").getContext("2d"), full = g.canvas.width, copy = sheet(400, 400), glass = sheet(300, 300), cut = 200 / rim; copy.getContext("2d").drawImage(g.canvas, 0, 0, 400, 400); glass.getContext("2d").drawImage(copy, 200 - cut, 200 - cut, cut * 2, cut * 2, 0, 0, 300, 300);
  const spill = sheet(200, 200), q = spill.getContext("2d"); q.filter = "blur(3px)"; q.drawImage(copy, 0, 0, 200, 200); g.save(); g.setTransform(1, 0, 0, 1, 0, 0); g.globalCompositeOperation = "lighter"; g.globalAlpha = soft ? .12 : .30; g.drawImage(spill, 0, 0, full, full); g.restore(); return glass;
}
/** Both churches get the window and its picture, so the ending only has to mix two finished pictures. */
function putWindow(g) {
  const box = view.R * rim, q = wall.canvas.width / W, r = scene.r * rim; g.save(); g.beginPath(); g.arc(scene.x, scene.y, r - .5, 0, TURN); g.clip();
  g.drawImage(wall.canvas, (view.x - box) * q, (view.y - box) * q, box * 2 * q, box * 2 * q, scene.x - r, scene.y - r, r * 2, r * 2); g.drawImage($("#art"), scene.x - r, scene.y - r, r * 2, r * 2); g.restore(); paintShade(g);
}
function paintNight() { const g = $("#night").getContext("2d"), k = g.canvas.width / W; g.setTransform(k, 0, 0, k, 0, 0); putWindow(g); }
/** The light is soft, so it is painted very small and enlarged only once. */
function paintBeams(glass, soft) {
  const small = sheet(W / 4, H / 4), g = small.getContext("2d"); g.fillStyle = "#000"; g.fillRect(0, 0, small.width, small.height); g.scale(small.width / W, small.height / H); paintLight(g, W, H, scene, glass, soft ? .45 : 1); return small;
}
function paintMorning(beams) {
  const g = $("#light").getContext("2d"), k = g.canvas.width / W; g.setTransform(k, 0, 0, k, 0, 0); g.globalCompositeOperation = "source-over"; g.drawImage(dawnWall(), 0, 0, W, H);
  g.globalCompositeOperation = "screen"; g.imageSmoothingQuality = "high"; g.drawImage(beams, 0, 0, W, H); g.globalCompositeOperation = "source-over"; putWindow(g);
}
/** The same church in the morning. Painted while the file is read, so the ending starts without a jerk. */
function dawnWall() { if (!dawn) { const k = lightScale(); dawn = sheet(W * k, H * k); const g = dawn.getContext("2d"); g.scale(k, k); paintNave(g, W, H, scene, true); } return dawn; }
function crackAll() {
  const r = randomFrom("9d3b71c5".repeat(8)), fall = shards.length === 0 && !end.done;
  panes.forEach((p, i) => { const c = new Path2D(), [x, y] = p.mid, q = (p.r1 - p.r0) * .8, arms = r.whole(3, 5), turn = r() * 6; for (let k = 0; k < arms; k++) { let a = turn + k * TURN / arms, u = x, v = y; c.moveTo(u, v); for (let m = 0; m < 4; m++) { a += r.range(-.5, .5); u += Math.cos(a) * q * .3; v += Math.sin(a) * q * .3; c.lineTo(u, v); } } p.crack = c; p.gone = r() < .36; if (p.gone && fall) shards.push({ pane: i, color: blend(dyeOf(live.map[i].network)[0], "#0a0808", .2), wait: .25 + r() * .75, vx: r.range(-.12, .12), spin: r.range(-2.4, 2.4) }); }); checked = 0; panes.forEach((_, i) => paintPane(i));
}

/* ================= one frame ================= */
let moved = "";
function draw(dt, time, model) {
  clock = time; const d = model.main; if (!view || !d) return false; if (calmNow()) { hot.clear(); leaving = []; glints = []; } writeText(d, model);
  for (const [i, h] of hot) if (clock - h.at > POUR.end) hot.delete(i); glints = glints.filter((s) => clock - s.at < .45);
  if (d.map.length && !end) {
    moveStreams(d, dt);
    if (d.state === "verifying") { dawnWall(); const to = Math.floor((d.verified_bytes ?? 0) / d.total_bytes * panes.length); for (; checked < to; checked++) if (!calmNow()) glints.push({ pane: checked, at: clock }); }
    d.map.forEach((_, i) => paintPane(i));
  }
  if (end?.steps?.length) do end.steps.shift()(); while (calmNow() && end.steps.length);
  const e = ending(); if (end) end.done = end.kind !== "wrong" || e.t > 2.6; if (!end?.cleared) { drawFlow(d); if (end?.done) end.cleared = true; }
  setScene(e); return !calmNow() && (["downloading", "verifying"].includes(d.state) || hot.size > 0 || leaving.length > 0 || streams.some((s) => s.cold !== null && clock - s.cold < 1.2) || (end !== null && e.t < 5.2));
}
/** The ending only moves and fades finished pictures. */
function setScene(e) {
  const zoom = mix(view.R / scene.r, 1, e.pull), key = [zoom.toFixed(4), e.sun.toFixed(3), e.light.toFixed(3)].join(" "); if (key === moved) return; moved = key; const show = (id, on) => { $(id).style.visibility = on ? "visible" : "hidden"; };
  show("#close", !e.pull); show("#night", e.pull && e.light < 1); show("#light", e.pull && e.light); show("#art", e.sun && (chip ? e.pull < 1 : !e.pull)); // never more layers than needed
  $("#world").style.transform = e.pull === 1 ? "none" : `translate(${((view.x - scene.x) * (1 - e.pull)).toFixed(2)}px, ${((view.y - scene.y) * (1 - e.pull)).toFixed(2)}px) scale(${zoom.toFixed(4)})`; $("#light").style.opacity = e.light;
  const art = $("#art").style; art.opacity = smooth(e.sun * 2.2); art.clipPath = e.sun < 1 ? `circle(${(easeOut(e.sun) * 112).toFixed(1)}% at 50% 100%)` : "none";
}

/* ================= words ================= */
const NAMES = { sha256: "SHA-256", sha1: "SHA-1", md5: "MD5", sha512: "SHA-512" };
function stateText(d) {
  const who = watched(), n = d.networks.find((x) => x.id === who), read = Math.round((d.verified_bytes ?? 0) / d.total_bytes * 100);
  if (n && d.state === "downloading") { const busy = [...drops.values()].filter((o) => o.id === who).length; return n.status === "disconnected" ? `${n.label} is unplugged. It set ${n.pieces} panes before.` : `${n.label} set ${n.pieces} panes and is pouring ${busy}. They have a light edge.`; }
  if (notice && clock < notice.until && d.state === "downloading") return notice.text;
  return { checking: "Checking the link on every network.", downloading: "It is night. The window shows its picture only when light comes through it.", waiting_for_network: "No network is connected. The finished panes are safe. Connect one to go on.", verifying: d.checksum ? `Every pane is set. Comparing the checksum: ${read}% read.` : `Every pane is set. Reading the file for its fingerprint: ${read}%.` }[d.state] ?? "";
}
function networkText(d, n) {
  if (end && end.kind !== "wrong") return `${Math.round(n.saved_bytes / d.total_bytes * 100)}%`;
  return { disconnected: "Unplugged", checking: "Checking", waiting: "Done" }[n.status] ?? (n.status === null ? "Done" : `${inMB(n.speed, 1)} <small>MB/s</small>`);
}
function writeText(d, model) {
  setText($("#percent"), String(percent(d))); setText($("#amount"), d.total_bytes ? `${inMB(d.done_bytes)} of ${inMB(d.total_bytes)} MB` : "Size not known yet"); setText($("#left"), d.state === "downloading" ? `${inMB(d.speed, 1)} MB/s, ${about(model.secondsLeft())}` : ""); setText($("#state"), stateText(d));
  const who = watched(); d.networks.forEach((n, i) => { const li = $("#networks").children[i], text = networkText(d, n); if (li.dataset.text !== text) { li.dataset.text = text; li.querySelector(".speed").innerHTML = text; } li.classList.toggle("out", n.status === "disconnected" && !end); li.classList.toggle("watched", n.id === who); li.firstChild.setAttribute("aria-pressed", String(n.id === who)); });
  if (end) { const t = end.at === null ? 0 : clock - end.at; if (calmNow() || t > (end.kind === "wrong" ? .7 : 3)) $("#result").classList.add("on"); }
  const b = document.body.classList; b.toggle("over", !!end); b.toggle("told", !!end && end.kind !== "wrong"); b.toggle("bad", end?.kind === "wrong"); b.toggle("many", d.networks.length > 3); b.toggle("watching", who !== null);
  board.name = testName ?? d.name; if (board.fit([board.name, end?.kind, document.body.className, d.state, $("#left").textContent.length > 26, $("#state").textContent.length > 80, d.networks.length].join("|")) && !end) placeMouths();
}
function sayEnd(d) {
  const print = `${d.sha256?.slice(0, 8)}...`, text = {
    match: [`${NAMES[d.checksum] ?? "Checksum"} matches`, `Verified. This window was made from the file's own fingerprint: ${print}`],
    none: ["Complete", `Not verified, because no checksum was given. The pale window comes from the file's own fingerprint: ${print}`],
    wrong: ["Wrong checksum", "This is not the file you expected. Do not open it. There is no artwork."],
  }[end.kind]; setText($("#verdict"), text[0]); setText($("#detail"), text[1]); $("#result").classList.toggle("bad", end.kind === "wrong");
}

/* ================= watching a network ================= */
function listNetworks(d) {
  $("#networks").innerHTML = d.networks.map((_, i) => `<li><button type="button"><b></b><span class="speed"></span><i style="--dye:${JEWELS[i % JEWELS.length][0]};--ink:${INKS[i % INKS.length]}">${i + 1}</i></button></li>`).join("");
  d.networks.forEach((n, i) => { const b = $("#networks").children[i].firstChild; setText(b.firstChild, n.label); b.title = n.label; b.addEventListener("click", () => watch(n.id)); });
}
/** The same network again, or null, stops watching. */
function watch(id) { if (end) return; chosen = id === chosen ? null : id; prototype.wake(); }
/** A click on a pane watches the network that fetched it. A click on anything else, or Escape, stops watching. */
function networkAt(px, py) {
  const box = $("#view").getBoundingClientRect(), x = (px - box.left - view.x) / view.R, y = (py - box.top - view.y) / view.R, r = Math.hypot(x, y), a = (Math.atan2(x, -y) + TURN) % TURN;
  const i = r < 1 ? panes.findIndex((p) => r >= p.r0 && r < p.r1 && a >= p.a0 && a < p.a1) : -1; return i < 0 ? null : live.map[i].network || null;
}
$("#view").addEventListener("click", (e) => { if (!live || e.target.closest("#networks button, #file")) return; watch(e.target.closest("#board") ? null : networkAt(e.clientX, e.clientY)); });
addEventListener("keydown", (k) => { if (k.key === "Escape") watch(null); });

/* ================= start ================= */
function begin(d) { live = d; end = null; notice = null; streams = []; drops.clear(); leaving = []; hot.clear(); glints = []; shards = []; checked = 0; panes = []; chosen = null; showPanesOf.key = null; index = new Map(d.networks.map((n, i) => [n.id, i])); rim = rimFor(d.networks.length); $("#result").classList.remove("on"); }
let waiting = 0; addEventListener("resize", () => { clearTimeout(waiting); waiting = setTimeout(() => { resize(); prototype.wake(); }, 150); });
const first = Number(new URLSearchParams(location.search).get("networks")) || 3; useNetworks(NETWORK_SETS[first] ? first : 3);
startStage({
  onReset(d) { begin(d); listNetworks(d); resize(); }, // the panes come next, in onPieces
  onPieces(count) { layPanes(count); paintAll(); },
  onPiece(i, now, before) { const p = panes[i]; if (!p) return; if (now.state === DONE && before.state !== WAITING && !calmNow()) hot.set(i, { at: clock, id: now.network, pour: p.pour }); p.back = now.state === WAITING && before.state !== WAITING ? dyeOf(before.network)[0] : now.state === WAITING ? p.back : null; },
  onNetwork(n) { if (n.status === "disconnected") notice = { until: clock + 8, text: `${n.label} was unplugged. Its glass went cold, and its unfinished panes went back for the others.` }; },
  onState(state) { if (!["completed", "failed"].includes(state)) return; end = { at: null, kind: state === "failed" ? "wrong" : live.checksum ? "match" : "none", done: false }; hot.clear(); drops.clear(); leaving = []; glints = []; if (panes.length) { panes.forEach((_, i) => paintPane(i)); paintEnd(); } sayEnd(live); }, // only now does the page learn the SHA-256
}, draw, {
  tools: [1, 2, 3, 5].map((n) => [String(n), () => { useNetworks(n); prototype.sim.reset(); }]),
  quality: { levels: ["High", "Medium", "Low"], first: chip ? "High" : "Low", cap: () => (chip ? 60 : 30), set(name) { quality = LEVELS_OF_QUALITY[name]; if (live && !(end && !calmNow() && (end.at === null || clock - end.at < 5.2))) resize(); } /* never repaint during the ending; the next download uses the new level */ },
});
{ const b = [...$("#bar").children].find((x) => x.textContent === "1"), tag = document.createElement("span"); tag.textContent = "Networks"; b.before(tag); }
