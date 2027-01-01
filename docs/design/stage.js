/*
 * PROTOTYPE ONLY. Shared by the second round of prototypes. Load sim.js first.
 *
 * Adds to the simulator: a checksum that matches, is wrong or is missing, and twelve
 * example SHA-256 codes. Also holds the prototype buttons and the frame counter.
 */
"use strict";

// SHA-256 of the texts "splice-…"; chosen so that every pattern family can be seen.
const CODES = [
  "9251a9ec702ae8ac917edb41efa5dc447727327a51673167b43805df96a769ea",
  "6c475919a7d084c013264b7fa06e723710695633c2b04dcfb952ba29efe9c9e2",
  "4cbb5749fe16e8b58bb5604a4babf75dd97647997415728c0432a79aa4886852",
  "85281c0efee7bf951bd2531d817855d1748e5b3a963d937b1891c9b1d2614844",
  "7ffd24a8826917781bca7132eec362b7c2b93922b3baed3aab829e0935ad4d8b",
  "d58276e308e5c0ab316d0e49815335f6f2926192f6244bdb5ef32c0ccd6f64a2",
  "4dadcfb281a50eb11e9e8bd11a277eaf93b4fc95b25c2457cc65598dd599e6f8",
  "c9606c785a0804927fd65bc01c449a057b9a006133880a9c24136fce2e036e8f",
  "472d7f04344ce35e5e4e7f4d1524b1f08b141a19e43c306c11b5a311cbd91017",
  "9010ebe9eebd0c458b521a223181d6eb528d61a8309996e486ec554f4dc21579",
  "81327d491b2f3de55159d8942862035f3879569238d4cff54cfe8a835f0633aa",
  "d42a8a30a85ca6b78f94e35436b812b646af743be24087a2c59ef020de47a141",
];

class StageSimulator extends Simulator {
  /** what: {code: 0…11, outcome: "match" | "wrong" | "none"} */
  constructor(send, what) { super(() => {}); this.what = what; this.send = send; } // reset() starts it

  view() {
    const v = super.view(), { code, outcome } = this.what ?? { code: 0, outcome: "match" }; // the first call comes from super()
    v.checksum = outcome === "none" ? null : "sha256";
    // NOT IN THE API YET. Sent only after the match, so the page cannot show the art too early.
    v.sha256 = this.state === "completed" && outcome === "match" ? CODES[code] : null;
    if (this.state === "failed") {
      v.error = { code: "wrong_checksum", message: "The file is not the one that you expected.", action: "Check the checksum." };
      v.networks.forEach((n) => { n.status = null; });
    }
    return v;
  }

  download(dt) {
    super.download(dt);
    if (this.state === "verifying" && this.what.outcome === "none") {
      this.state = "completed"; this.verified = null; this.message(); this.ended = true;
    }
  }

  verify(dt) {
    if (this.what.outcome !== "wrong") { super.verify(dt); return; }
    this.verified = Math.min(FILE_SIZE, this.verified + VERIFY_SPEED * dt);
    if (this.verified === FILE_SIZE) { this.state = "failed"; this.message(); this.ended = true; }
  }

  /** Jump to the last seconds, keeping what each network has really fetched. */
  toCheck() {
    const send = this.send; this.send = () => {};
    if (!this.ended) for (let i = 0; i < 30000 && ["checking", "downloading"].includes(this.state) && !this.nearEnd(); i++) this.step(1 / 60);
    this.send = send;
    if (this.nearEnd() && this.state === "downloading") { this.sent = null; this.message(); return; }
    this.ended = false; this.state = "verifying"; this.verified = 0;
    if (this.what.outcome === "none") { this.state = "completed"; this.verified = null; }
    this.sent = null; this.message();
    if (this.what.outcome === "none") this.ended = true;
  }
  // Stop just before the end, so that the last pieces are still seen arriving.
  nearEnd() { return this.pieces.length > 0 && this.pieces.filter((p) => p.state !== DONE).length <= 3; }
}

/** Random numbers that depend on all 256 bits, and on nothing else. */
function randomFrom(hex) {
  const words = hex.match(/.{8}/g).map((w) => parseInt(w, 16) | 0);
  let a = 0x9e3779b9 | 0, b = 0x243f6a88 | 0, c = 0xb7e15162 | 0, d = 1;
  const next = () => { // sfc32
    const t = (((a + b) | 0) + d) | 0; d = (d + 1) | 0;
    a = b ^ (b >>> 9); b = (c + (c << 3)) | 0; c = (c << 21) | (c >>> 11); c = (c + t) | 0;
    return (t >>> 0) / 4294967296;
  };
  for (const w of words) { a ^= w; b = (b + w) | 0; for (let i = 0; i < 6; i++) next(); }
  const random = next;
  random.range = (low, high) => low + random() * (high - low);
  random.whole = (low, high) => low + Math.floor(random() * (high - low + 1));
  random.pick = (list) => list[Math.floor(random() * list.length)];
  return random;
}

/**
 * Simulator, model, buttons and frame loop.
 *
 * draw(dt, time, model) paints one frame and returns true while something still moves.
 * When it returns false, or when the tab is hidden, no frame is drawn until news arrives.
 * The data has its own timer. Slow drawing can therefore never hold up the messages.
 *
 * quality: {levels, set(name), cap()} - set() changes the level, cap() is the highest useful
 * frame rate. "Auto" begins with quality.first and goes one level down if frames are slow.
 */
function startStage(handlers, draw, { tools = [], quality }) {
  const PHONE = 2, bar = document.querySelector("#bar"), what = { code: 0, outcome: "match" };
  const sim = new StageSimulator((m) => { model.receive(m); wake(); }, what), model = new LiveModel(handlers);
  const add = (tag, text, parent = bar) => { const e = document.createElement(tag); e.textContent = text; parent.append(e); return e; };
  const button = (text, click, parent = bar) => { const b = add("button", text, parent); b.type = "button"; b.addEventListener("click", () => { click(b); refresh(); wake(); }); return b; };
  const press = (b, on) => b.setAttribute("aria-pressed", String(on));

  add("span", "Prototype").className = "tag";
  button("Restart", () => sim.reset());
  const phone = button("", () => { const n = sim.nets.find((x) => x.id === PHONE); n.plugged ? sim.unplug(PHONE) : sim.plug(PHONE); sim.message(); });
  tools.forEach(([text, click]) => button(text, click));
  add("span", "SHA-256");
  const choose = (outcome, code = what.code) => { Object.assign(what, { outcome, code }); sim.toCheck(); refresh(); wake(); };
  const group = add("span", ""); group.className = "codes";
  const codes = CODES.map((c, i) => { const b = button(String(i + 1), () => choose("match", i), group); b.setAttribute("aria-label", `SHA-256 code ${i + 1}`); return b; });
  const wrong = button("Wrong", () => choose("wrong")), none = button("None", () => choose("none"));
  wrong.setAttribute("aria-label", "Wrong checksum"); none.setAttribute("aria-label", "No checksum");
  add("span", "Quality");
  let auto = true, level = quality.first; const levels = {};
  const setLevel = (name) => { level = name; quality.set(name); slow = 0; settle = 0; };
  const pick = (name) => { auto = name === "Auto"; setLevel(auto ? quality.first : name); };
  for (const name of ["Auto", ...quality.levels]) levels[name] = button(name, () => pick(name));
  let showRate = false;
  const rateSwitch = button("Frame rate", () => { showRate = !showRate; frames = 0; since = performance.now(); setText(rate, showRate ? "…" : ""); });
  const rate = add("span", ""); rate.className = "rate";
  const refresh = () => {
    setText(phone, sim.nets.find((n) => n.id === PHONE).plugged ? "Unplug Pixel 8" : "Plug Pixel 8 in");
    phone.disabled = !["checking", "downloading"].includes(sim.state);
    codes.forEach((b, i) => press(b, what.outcome === "match" && what.code === i)); press(wrong, what.outcome === "wrong"); press(none, what.outcome === "none");
    for (const [name, b] of Object.entries(levels)) press(b, name === (auto ? "Auto" : level)); setText(levels.Auto, auto ? `Auto: ${level}` : "Auto"); press(rateSwitch, showRate);
  };

  // The data: real time in small steps, also while nothing is drawn.
  let manual = false, lastData = performance.now();
  setInterval(() => {
    const now = performance.now(); let left = Math.min((now - lastData) / 1000, 3); lastData = now; if (manual) return;
    for (; left > 0; left -= 1 / 60) sim.step(Math.min(left, 1 / 60)); refresh();
  }, 50);

  // The picture.
  let time = 0, last = null, asleep = true, frames = 0, since = 0, slow = 0, settle = 0, sum = 0, count = 0;
  const frame = (now) => {
    if (manual) { asleep = true; return; }
    if (last !== null && now - last < 1000 / quality.cap() * .8) { requestAnimationFrame(frame); return; }
    const gap = last === null ? 16 : now - last; last = now;
    const dt = Math.min(gap / 1000, .05); time += dt; const moving = draw(dt, time, model);
    watch(gap); frames++;
    if (showRate && now - since >= 1000) { setText(rate, `${Math.round(frames * 1000 / (now - since))} fps`); frames = 0; since = now; }
    if (moving && !document.hidden) requestAnimationFrame(frame); else { asleep = true; last = null; if (showRate) setText(rate, "at rest"); }
  };
  function wake() { if (!asleep || manual || document.hidden || !ready) return; asleep = false; frames = 0; since = performance.now(); requestAnimationFrame(frame); }
  /** Auto: two slow periods, one after the other, mean one level less. It never goes up again by itself. */
  function watch(gap) {
    if (gap > 400 || (settle += gap) < 500) return; // start-up and changes of level are not counted
    sum += gap; count++; if (sum < 700) return;
    slow = sum / count > 1000 / Math.min(60, quality.cap()) * 1.22 ? slow + 1 : 0; sum = count = 0;
    const next = quality.levels[quality.levels.indexOf(level) + 1]; if (auto && slow >= 2 && next) { setLevel(next); refresh(); }
  }
  let ready = false; document.fonts.ready.then(() => { ready = true; sim.reset(); refresh(); wake(); });
  document.addEventListener("visibilitychange", wake); addEventListener("resize", wake);
  window.prototype = {
    sim, model, choose, pick, wake, level: () => level,
    hold() { manual = true; }, play() { manual = false; lastData = performance.now(); last = null; asleep = true; wake(); },
    advance(seconds) { for (let i = 0; i < Math.round(seconds * 60); i++) { sim.step(1 / 60); time += 1 / 60; draw(1 / 60, time, model); } refresh(); },
    skip(seconds) { for (let i = 0; i < Math.round(seconds * 60); i++) sim.step(1 / 60); time += seconds; draw(1 / 60, time, model); refresh(); },
    until(test) { for (let i = 0; i < 30000 && !test(model.main); i++) { sim.step(1 / 60); time += 1 / 60; } draw(1 / 60, time, model); refresh(); },
  };
}

/** WebGL2 program with its uniforms by name. */
function makeProgram(gl, vertex, fragment) {
  const program = gl.createProgram();
  for (const [type, source] of [[gl.VERTEX_SHADER, vertex], [gl.FRAGMENT_SHADER, fragment]]) {
    const shader = gl.createShader(type);
    gl.shaderSource(shader, `#version 300 es\nprecision highp float;\nprecision highp int;\n${source}`); gl.compileShader(shader);
    if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(shader));
    gl.attachShader(program, shader);
  }
  gl.linkProgram(program);
  if (!gl.getProgramParameter(program, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(program));
  const at = {};
  for (let i = 0; i < gl.getProgramParameter(program, gl.ACTIVE_UNIFORMS); i++) {
    const { name } = gl.getActiveUniform(program, i); at[name] = gl.getUniformLocation(program, name);
  }
  return { program, at };
}
const rgb = (hex) => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16));
const smooth = (x) => { x = clamp(x); return x * x * (3 - 2 * x); };
