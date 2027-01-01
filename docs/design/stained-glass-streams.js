/*
 * PROTOTYPE ONLY. The streams of hot glass, and how a pane is poured. Load glass-art.js first.
 *
 * Every network has its own channel around the window. All glass runs clockwise, and the channels
 * are ordered so that a stream never has to cross the mouth of another one. From its channel the
 * glass drops straight towards the middle, into the pane. A drop may cross an inner channel; its
 * dark edge then shows that it goes over it, like a bridge.
 */
"use strict";
const LANE = .037, RIM_START = 1.026; // width of a channel, and where the first one begins; the window has radius 1
const rimFor = (count) => RIM_START + LANE * count + .022;
const clockwise = (from, to) => (((to - from) % TURN) + TURN) % TURN;
const blend = (a, b, t) => { const c = rgb(b); return `#${rgb(a).map((v, i) => Math.round(mix(v, c[i], t)).toString(16).padStart(2, "0")).join("")}`; };
const INKS = ["#ffffff", "#ffffff", "#221605", "#221605", "#ffffff", "#221605"]; // numbers that are easy to read on the colours of the networks

/** A soft round light. Painted once; drawing a picture costs much less than drawing a gradient. */
function glowPicture(color) {
  const c = document.createElement("canvas"); c.width = c.height = 96; const g = c.getContext("2d"), l = g.createRadialGradient(48, 48, 0, 48, 48, 48);
  for (const [k, a] of [[0, "b0"], [.3, "62"], [.62, "1e"], [1, "00"]]) l.addColorStop(k, color + a); g.fillStyle = l; g.fillRect(0, 0, 96, 96); return c;
}

/** Hot glass is pale yellow, then orange, then it only embers. Out of the ember comes the colour of its network. t: 0 hot … 1 cold */
function heat(t, dye) {
  const steps = [[0, "#ffe9ae"], [.20, "#ffc04d"], [.42, "#f47a22"], [.64, blend("#a8360f", dye[1], .45)], [.84, blend(dye[0], dye[2], .35)], [1, blend(dye[0], "#0a0808", .14)]]; t = clamp(t);
  for (let k = steps.length - 1; k--;) if (t >= steps[k][0]) return blend(steps[k][1], steps[k + 1][1], (t - steps[k][0]) / (steps[k + 1][0] - steps[k][0]));
}

/** A round pool with a soft, moving edge. */
function pool(g, x, y, r, uneven, phase) {
  g.beginPath(); const n = 14, p = Array.from({ length: n }, (_, i) => { const a = i * TURN / n, q = r * (1 + uneven * (.6 * Math.sin(a * 3 + phase) + .4 * Math.sin(a * 5 - phase * 1.4))); return [x + q * Math.cos(a), y + q * Math.sin(a)]; });
  const half = (a, b) => [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2]; g.moveTo(...half(p[n - 1], p[0])); p.forEach((q, i) => g.quadraticCurveTo(...q, ...half(q, p[(i + 1) % n]))); g.closePath();
}

const POUR = { spread: .85, cool: 1.75, set: 1.85, end: 2.35 }; // seconds after a piece is safe on the disk
/** A finished piece: hot glass runs slowly into every corner, glows for a moment, and cools from the edge to the middle. */
function drawPour(g, p, t, dye, glow) {
  const [mx, my] = p.mid, [px, py] = p.pour, full = Math.hypot(p.right - p.left, p.foot - p.top) * .62, s = smooth(t / POUR.spread * .5 + .5) * 2 - 1, cold = clamp((t - .30) / POUR.cool), x = mix(px, mx, s), y = mix(py, my, s), r = mix(p.pool, full * 1.2, s);
  const light = smooth(t / .35) * (1 - smooth((t - .55) / 1.0)), q = full * 2.5; if (light > .01) { g.save(); g.globalCompositeOperation = "lighter"; g.globalAlpha = light * .75; g.drawImage(glow, mx - q, my - q, q * 2, q * 2); g.restore(); } // its light falls on the stone around it
  g.save(); g.globalAlpha = 1 - smooth((t - POUR.set) / (POUR.end - POUR.set)); g.clip(p.path);
  const l = g.createRadialGradient(x, y, 0, x, y, Math.min(r, full)); l.addColorStop(0, heat(cold * .95, dye)); l.addColorStop(.45, heat(.10 + cold * 1.1, dye)); l.addColorStop(.80, heat(.26 + cold * 1.3, dye)); l.addColorStop(1, heat(.42 + cold * 1.4, dye)); g.fillStyle = l; // the edge touches the cold stone first
  if (s < .97) { pool(g, x, y, r, .11 * (1 - s), 2 + t * 4); g.fill(); g.strokeStyle = "#ffdf94"; g.lineWidth = .007; g.stroke(); } else g.fillRect(p.left, p.top, p.right - p.left, p.foot - p.top);
  if (cold < .62) { // folds in the thick glass, pulled outwards while it runs
    const shown = g.globalAlpha * (1 - cold / .62); for (let k = 0; k < 3; k++) { const d = r * (.26 + .24 * k), a = k * 2.3 + p.a * 5 + t * .8; g.globalAlpha = shown * .34; g.strokeStyle = k % 2 ? "#d2580f" : "#fff3c6"; g.lineWidth = full * (k % 2 ? .13 : .07); g.beginPath(); g.ellipse(x, y, d, d * .8, a, 0, 3.9); g.stroke(); } g.globalAlpha = 1;
  }
  const shine = (t - 1.45) / .55; if (shine > 0 && shine < 1) { g.globalAlpha = .42 * Math.sin(shine * Math.PI); g.strokeStyle = "#fff6dc"; g.lineWidth = full * .18; const o = mix(-1.3, 1.3, shine) * full; g.beginPath(); g.moveTo(mx + o - full * .5, my + full); g.lineTo(mx + o + full * .5, my - full); g.stroke(); } // one gleam when it sets
  g.restore();
}
/** Text at a normal font size, then made small: browsers draw fonts below one point badly. */
function letter(g, text, x, y, size, color) { g.save(); g.translate(x, y); g.scale(size / 100, size / 100); g.font = "900 100px Shoulders"; g.textAlign = "center"; g.textBaseline = "middle"; g.fillStyle = color; g.fillText(text, 0, 0); g.restore(); }

/** A piece that is being fetched. The pool has a fixed size, because the API does not say how far a piece is. */
function drawPool(g, p, grown, dye, phase, number) {
  const [x, y] = p.pour, r = p.pool * grown; if (r < .004) return; g.save(); g.clip(p.path); pool(g, x, y, r * 1.16, .05, phase); g.fillStyle = blend(dye[1], "#000000", .25); g.fill();
  pool(g, x, y, r, .05, phase); const l = g.createRadialGradient(x, y - r * .2, 0, x, y, r); l.addColorStop(0, "#fff3c9"); l.addColorStop(.5, blend(dye[2], "#ffd27a", .45)); l.addColorStop(1, dye[0]); g.fillStyle = l; g.fill();
  if (grown > .9) { letter(g, number, x, y + r * .08, r * 1.5, "#1a0f08"); } g.restore();
}
