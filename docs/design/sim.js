/*
 * PROTOTYPE ONLY. Simulated data for the three design prototypes.
 *
 * Simulator: behaves like the engine (src/downloader/engine/pieces.py) and sends
 *            the messages of GET /api/live: one snapshot, then changes 4 times a second.
 * LiveModel: the page's side. It follows the rules under "Live updates" in docs/api.md
 *            and knows nothing except what those messages contain.
 */
"use strict";

const MB = 1024 * 1024; // like format_size() in the command line
const WAITING = 0, FETCHING = 1, SAVING = 2, DONE = 3;

const CONNECTIONS = 2;
const PIECE = 4 * MB;
const FILE_SIZE = 378 * MB;
const CHECK_SECONDS = 1.6;
const SAVE_SECONDS = 0.2;
const VERIFY_SPEED = 150 * MB; // slower than a real laptop, so the moment can be seen
const DUPLICATE_AFTER = 1;

// Speeds from the owner's tests, in MB/s.
const NETWORKS = [
  { id: 1, label: "Home Wi-Fi", name: "wlan0", type: "Wi-Fi", low: 4, high: 7 },
  { id: 2, label: "Pixel 8", name: "usb0", type: "USB tether", low: 1.8, high: 2.2 },
  { id: 3, label: "Galaxy A54", name: "usb1", type: "USB tether", low: 1.35, high: 1.65 },
];

class Simulator {
  constructor(send) {
    this.send = send;
    this.reset();
  }

  reset() {
    this.time = 0; this.sinceMessage = 0; this.seq = 0; this.random = 7;
    this.state = "checking"; this.verified = null; this.ended = false;
    this.pieces = [];
    this.queue = [];
    this.nets = NETWORKS.map((n, i) => ({
      ...n, phase: i * 2.1, status: "checking", plugged: true, shown: 0, bytes: 0,
      saved: 0, pieces: 0, seconds: 0, joinAt: 0, jobs: [],
    }));
    this.sent = null;
    this.message();
  }

  // The same "random" numbers every time, so screenshots can be repeated.
  rand() { this.random = (this.random * 16807) % 2147483647; return this.random / 2147483647; }

  realSpeed(n) {
    const wave = 0.5 + 0.32 * Math.sin(this.time * 0.55 + n.phase) + 0.18 * Math.sin(this.time * 1.7 + n.phase * 3);
    return (n.low + (n.high - n.low) * wave) * MB;
  }

  step(dt) {
    if (this.ended) return;
    this.time += dt;
    if (this.state === "checking" && this.time > CHECK_SECONDS) this.begin();
    else if (this.state === "downloading") this.download(dt);
    else if (this.state === "verifying") this.verify(dt);
    this.sinceMessage += dt;
    if (this.sinceMessage >= 0.25) { this.sinceMessage %= 0.25; this.message(); }
  }

  begin() {
    this.state = "downloading";
    const count = Math.ceil(FILE_SIZE / PIECE);
    this.pieces = Array.from({ length: count }, (_, i) => ({
      size: Math.min(PIECE, FILE_SIZE - i * PIECE), state: WAITING, network: null, saveIn: 0,
    }));
    this.queue = this.pieces.map((_, i) => i);
    this.nets.forEach((n) => { if (n.plugged) n.status = "downloading"; });
  }

  download(dt) {
    for (const n of this.nets) {
      if (n.plugged && n.status === "checking" && this.time >= n.joinAt) n.status = "downloading";
      const working = n.status === "downloading";
      if (working) n.seconds += dt;
      while (working && n.jobs.length < CONNECTIONS) {
        const job = this.nextJob(n);
        if (!job) break;
        n.jobs.push(job);
      }
      const speed = working && n.jobs.length ? this.realSpeed(n) * (n.jobs.length / CONNECTIONS) : 0;
      for (const job of [...n.jobs]) {
        const got = (speed / n.jobs.length) * dt * job.pace;
        job.got += got; n.bytes += got;
        if (job.got >= this.pieces[job.piece].size) this.claim(n, job);
      }
      // SmoothedSpeed in engine/stats.py works like this.
      n.shown += (1 - Math.exp(-dt / 1.2)) * (speed - n.shown);
      if (!n.plugged) n.shown = 0;
    }
    for (const p of this.pieces) {
      if (p.state !== SAVING || (p.saveIn -= dt) > 0) continue;
      p.state = DONE;
      const n = this.nets.find((x) => x.id === p.network);
      n.saved += p.size; n.pieces += 1;
    }
    if (this.pieces.every((p) => p.state === DONE)) {
      this.state = "verifying"; this.verified = 0;
      this.nets.forEach((n) => { n.shown = 0; if (n.plugged) n.status = "waiting"; });
    }
  }

  nextJob(n) {
    const job = (piece) => ({ piece, got: 0, since: this.time, pace: 0.88 + this.rand() * 0.24 });
    if (this.queue.length) {
      const i = this.queue.shift();
      Object.assign(this.pieces[i], { state: FETCHING, network: n.id });
      return job(i);
    }
    // At the end a quick network also fetches the piece that would finish last.
    let best = null, longest = 0;
    for (const other of this.nets) for (const j of other.jobs) {
      if (other === n || this.time - j.since < DUPLICATE_AFTER || this.holders(j.piece) > 1) continue;
      const left = (this.pieces[j.piece].size - j.got) / (this.realSpeed(other) / CONNECTIONS);
      if (left > this.pieces[j.piece].size / (this.realSpeed(n) / CONNECTIONS) && left > longest) {
        best = j.piece; longest = left;
      }
    }
    return best === null ? null : job(best);
  }

  holders(piece) { return this.nets.reduce((sum, n) => sum + n.jobs.filter((j) => j.piece === piece).length, 0); }

  claim(n, job) {
    Object.assign(this.pieces[job.piece], { state: SAVING, network: n.id, saveIn: SAVE_SECONDS });
    for (const other of this.nets) other.jobs = other.jobs.filter((j) => j.piece !== job.piece);
  }

  verify(dt) {
    this.verified = Math.min(FILE_SIZE, this.verified + VERIFY_SPEED * dt);
    if (this.verified === FILE_SIZE) { this.state = "completed"; this.message(); this.ended = true; }
  }

  unplug(id) {
    const n = this.nets.find((x) => x.id === id);
    if (!n.plugged || this.ended) return;
    n.plugged = false; n.status = "disconnected"; n.shown = 0;
    for (const job of n.jobs) {
      const keeper = this.nets.find((x) => x !== n && x.jobs.some((j) => j.piece === job.piece));
      if (keeper) { this.pieces[job.piece].network = keeper.id; continue; }
      Object.assign(this.pieces[job.piece], { state: WAITING, network: null });
      this.queue.push(job.piece); // to the back, like PieceBoard.release()
    }
    n.jobs = [];
  }

  plug(id) {
    const n = this.nets.find((x) => x.id === id);
    if (n.plugged || this.ended) return;
    n.plugged = true; n.status = "checking"; n.joinAt = this.time + 1.2;
  }

  view() {
    const done = this.pieces.reduce((sum, p) => sum + (p.state === DONE ? p.size : 0), 0);
    const live = this.state !== "completed";
    return {
      id: 12, state: this.state, in_terminal: false, name: "blender-5.0.0-linux-x64.tar.xz",
      folder: "/home/me/Downloads", url: "https://download.blender.org/release/Blender5.0/blender-5.0.0-linux-x64.tar.xz",
      connections: CONNECTIONS, checksum: "sha256", done_bytes: done,
      total_bytes: this.state === "checking" ? null : FILE_SIZE,
      speed: Math.round(this.nets.reduce((s, n) => s + n.shown, 0)),
      verified_bytes: this.state === "verifying" ? Math.round(this.verified) : null,
      networks: this.nets.map((n) => ({
        id: n.id, label: n.label, name: n.name, type: n.type, status: live ? n.status : null, note: null,
        speed: Math.round(n.shown), average_speed: n.seconds ? Math.round(n.bytes / n.seconds) : 0,
        bytes_used: Math.round(n.bytes), saved_bytes: n.saved,
        extra_bytes: Math.max(0, Math.round(n.bytes - n.saved)), pieces: n.pieces,
      })),
      messages: [], error: null, piece_count: this.pieces.length,
      pieces: this.pieces.map((p) => [p.state, p.network]),
    };
  }

  message() {
    const now = this.view(), before = this.sent;
    this.sent = now;
    const run = (i) => [i, 1, ...now.pieces[i]];
    this.seq += 1;
    if (!before) {
      // A second, paused download, because the real screen shows more than one.
      const other = { id: 9, state: "paused", name: "fedora-workstation-43.iso", done_bytes: 1480 * MB, total_bytes: 2410 * MB, networks: [], piece_count: 0, pieces: [], speed: 0 };
      this.send({ type: "snapshot", seq: this.seq, networks: [], downloads: [{ ...now, pieces: now.pieces.map((_, i) => run(i)) }, other] });
      return;
    }
    const change = { id: now.id };
    for (const key of Object.keys(now)) {
      if (key !== "pieces" && JSON.stringify(now[key]) !== JSON.stringify(before[key])) change[key] = now[key];
    }
    const fresh = "piece_count" in change;
    const runs = now.pieces.map((_, i) => i)
      .filter((i) => fresh || String(now.pieces[i]) !== String(before.pieces[i])).map(run);
    if (runs.length) change.pieces = runs;
    const gone = now.state === "completed" ? [now.id] : [];
    if (Object.keys(change).length > 1 || gone.length) this.send({ type: "changes", seq: this.seq, downloads: [change], gone });
  }
}

class LiveModel {
  /** onPiece(index, {state, network}, before) runs for every piece that changed. */
  constructor({ onReset, onPieces, onPiece, onState, onNetwork }) {
    Object.assign(this, { onReset, onPieces, onPiece, onState, onNetwork });
    this.main = null; this.others = [];
  }

  receive(message) {
    if (message.type === "snapshot") {
      const [main, ...others] = message.downloads;
      this.main = { ...main, map: [] }; this.others = others;
      this.onReset?.(this.main);
      this.apply(main, true);
      return;
    }
    for (const change of message.downloads) if (change.id === this.main.id) this.apply(change, false);
    // `gone` takes the finished download off the live list. The page keeps showing its last state.
  }

  apply(change, first) {
    const d = this.main, state = d.state, networks = d.networks;
    const { pieces, ...fields } = change;
    Object.assign(d, fields);
    if (change.piece_count) {
      d.map = Array.from({ length: d.piece_count }, () => ({ state: WAITING, network: null }));
      this.onPieces?.(d.piece_count);
    }
    for (const [start, count, pieceState, network] of pieces ?? []) {
      for (let i = start; i < start + count; i++) {
        const before = d.map[i];
        d.map[i] = { state: pieceState, network };
        if (before.state !== pieceState || before.network !== network) this.onPiece?.(i, d.map[i], before);
      }
    }
    if (change.networks && !first) for (const n of d.networks) {
      const old = networks.find((x) => x.id === n.id);
      if (old && old.status !== n.status) this.onNetwork?.(n, old.status);
    }
    if (first || state !== d.state) this.onState?.(d.state, state);
  }

  secondsLeft() {
    const d = this.main;
    return d.speed > 0 && d.total_bytes ? (d.total_bytes - d.done_bytes) / d.speed : null;
  }
}

/** Connects simulator, model and page, and the prototype buttons. draw(dt, time) runs every frame. */
function startPrototype(handlers, draw) {
  const model = new LiveModel(handlers);
  const PHONE = 2;
  const button = document.querySelector("#unplug");
  let time = 0, last = null, manual = false;
  const sim = new Simulator((m) => model.receive(m));
  const refresh = () => {
    const plugged = sim.nets.find((n) => n.id === PHONE).plugged;
    button.textContent = plugged ? "Unplug Pixel 8" : "Plug Pixel 8 back in";
    button.disabled = !["checking", "downloading"].includes(sim.state);
  };
  button.addEventListener("click", () => {
    const phone = sim.nets.find((n) => n.id === PHONE);
    phone.plugged ? sim.unplug(PHONE) : sim.plug(PHONE);
    sim.message(); refresh();
  });
  document.querySelector("#restart").addEventListener("click", () => { sim.reset(); refresh(); });
  const tick = (dt) => { time += dt; sim.step(dt); draw(dt, time, model); refresh(); };
  const frame = (now) => {
    // A hidden tab must not jump ahead when it comes back.
    if (!manual) tick(last === null ? 0 : Math.min((now - last) / 1000, 0.05));
    last = now;
    requestAnimationFrame(frame);
  };
  document.fonts.ready.then(() => requestAnimationFrame(frame));
  // For screenshots: stop the clock and move it by hand.
  window.prototype = {
    sim, model,
    hold() { manual = true; },
    play() { manual = false; },
    advance(seconds) { for (let i = 0; i < Math.round(seconds * 60); i++) tick(1 / 60); },
    until(test) { for (let i = 0; i < 9000 && !test(model.main); i++) tick(1 / 60); },
  };
}

const calm = matchMedia("(prefers-reduced-motion: reduce)");
const clamp = (x, low = 0, high = 1) => Math.min(high, Math.max(low, x));
const easeOut = (x) => 1 - Math.pow(1 - clamp(x), 3);
const mix = (a, b, t) => a + (b - a) * t;
const inMB = (bytes, digits = 0) => (bytes / MB).toFixed(digits);
const percent = (d) => (d.total_bytes ? Math.floor((d.done_bytes / d.total_bytes) * 100) : 0);
const about = (s) => (s === null ? "" : s >= 90 ? `about ${Math.round(s / 60)} min left` : `about ${Math.max(1, Math.round(s))} s left`);

/** Sharp canvas that follows its element's size. Calls onSize(width, height). */
function fitCanvas(canvas, onSize) {
  const context = canvas.getContext("2d");
  new ResizeObserver(() => {
    const box = canvas.getBoundingClientRect(), ratio = Math.min(devicePixelRatio || 1, 2);
    canvas.width = Math.round(box.width * ratio); canvas.height = Math.round(box.height * ratio);
    context.setTransform(ratio, 0, 0, ratio, 0, 0);
    onSize(box.width, box.height, ratio);
  }).observe(canvas);
  return context;
}

/** Changes the text only when it is different, so nothing is laid out again for nothing. */
function setText(element, text) { if (element.textContent !== text) element.textContent = text; }
