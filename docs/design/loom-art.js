/*
 * The tapestry of one file. Pure: the same SHA-256 and the same shares always give the
 * same cloth, on every screen. Needs randomFrom() and rgb() from stage.js.
 *
 * SHA-256 -> family, symmetry, measures, weave of each area, border.
 * Networks -> thread colours. Each network's colour covers about its share of the picture.
 */
"use strict";

// Four dyes of each network's colour: middle, deep, light, pale.
const DYES = [
  ["#2f5fb8", "#16336f", "#7fa6e0", "#c3d5ee"], ["#c4283f", "#7a1428", "#e8808a", "#f3c3c0"], ["#e6a417", "#a5660c", "#f4cb66", "#f8e5b0"],
  ["#2a8f78", "#125044", "#79c4ad", "#c3e2d3"], ["#8a5a36", "#54331c", "#bf9068", "#dfc6aa"], ["#7d8790", "#474f57", "#adb6bd", "#d6dbde"],
];
const PALE = "#efe9dc", INK = "#1b1e29";
const LINEN_AREA = -1, INK_AREA = -2, LEVELS = 8;

const wrap = (x, n) => ((x % n) + n) % n;
const zigzag = (x) => Math.abs(wrap(x, 2) - 1);

/** Folds the picture, so one part repeats: this is its symmetry. */
const FOLDS = {
  fourfold: (x, y) => [Math.abs(x), Math.abs(y)],
  mirror: (x, y) => [Math.abs(x), y],
  turned: (x, y) => (y < 0 ? [-x, -y] : [x, y]),
  none: (x, y) => [x, y],
};

/* Each family gets the random numbers and returns a function (x, y) -> area.
   y runs from -1 to 1, x from -A to A. A is the width of the cloth divided by its height. */
const FAMILIES = {
  /** Lobed rings around one centre. */
  medallion(r, A) {
    const lobes = r.whole(3, 8), deep = r.range(.1, .3), second = r.range(-.12, .12), bands = r.range(5, 9), corner = r.whole(0, 7), line = r.range(.1, .22), twist = r.pick([0, 0, r.range(-1.4, 1.4)]);
    const order = Array.from({ length: 24 }, () => r.whole(0, LEVELS - 1));
    const rings = (x, y, size) => {
      const a = Math.atan2(y, x), d = Math.hypot(x, y) / size, v = d * (1 + deep * Math.cos(lobes * a + twist * d * 4) + second * Math.cos(2 * lobes * a)) * bands;
      return v % 1 < line && v > 1 ? INK_AREA : order[Math.floor(v) % 24];
    };
    return (x, y) => {
      if (Math.hypot(x / 1.05, y) < .97) return rings(x, y, 1);
      const u = A - Math.abs(x), v = 1 - Math.abs(y);
      return Math.hypot(u, v) < .62 ? rings(u, v, .8) : corner;
    };
  },
  /** Stepped diamonds in a lattice, like a flat-woven rug. */
  diamonds(r, A) {
    const w = A / r.pick([.5, 1, 1.5, 2, 2.5]), h = 1 / r.pick([.5, 1, 1.5]), step = r.pick([.04, .06, .08]), count = r.whole(4, 8), hook = r.range(0, .5), drop = r.pick([0, 1]);
    const order = Array.from({ length: 12 }, () => r.whole(0, LEVELS - 1));
    return (x, y) => {
      x = Math.round(x / step) * step; y = Math.round(y / step) * step;
      const column = Math.floor(x / w + .5);
      const u = Math.abs(wrap(x / w + .5, 1) - .5) * 2, v = Math.abs(wrap(y / h + .5 + (drop ? column * .5 : 0), 1) - .5) * 2;
      const d = u + v + hook * (Math.abs(u - v) < .16 ? .5 : 0), k = Math.floor(d * count);
      return d * count % 1 < .16 ? INK_AREA : order[k % 12];
    };
  },
  /** Serrated stripes that make the eyes jump. */
  dazzler(r, A) {
    const teeth = r.whole(1, 5), height = r.range(.25, .8), notch = r.range(6, 16), small = r.range(.03, .1), around = r.pick([true, false]);
    const stripes = []; let sum = 0;
    while (sum < 5) { const w = r.pick([.04, .07, .1, .16, .22]); stripes.push([sum += w, r() < .13 ? LINEN_AREA : r() < .12 ? INK_AREA : r.whole(0, LEVELS - 1)]); }
    return (x, y) => {
      const base = around ? Math.max(Math.abs(x) / A, Math.abs(y)) * .4 + Math.abs(y) * .6 : y + 1;
      const v = base + height * zigzag(x / A * teeth) + small * zigzag(x * notch) + .3;
      return (stripes.find(([end]) => v < end) ?? stripes[0])[1];
    };
  },
  /** Height lines of a land that does not exist. */
  strata(r) {
    const field = noiseField(r), size = r.range(.7, 1.7), bend = r.range(.3, 1.3), bands = r.range(9, 17), tilt = r.range(-.9, .9), stretch = r.range(1, 2.6), order = Array.from({ length: 40 }, () => r.whole(0, LEVELS - 1));
    return (x, y) => {
      const u = x * size, v = y * size * stretch, k = field(u + 9, v + 4) * bend;
      const height = (field(u + k, v - k) + .4 * field(u * 2 + 5, v * 2) + tilt * y * .3 + .8) * bands / 1.6;
      return height % 1 < .13 ? INK_AREA : order[wrap(Math.floor(height), 40)];
    };
  },
  /** Endless ribbons. Every loop is one colour. */
  ribbons(r, A) {
    const n = r.whole(2, 5) * 2, m = Math.round(n * A / 2) * 2, size = 2 / n, width = r.range(.2, .32), ground = r.pick([7, LINEN_AREA, r.whole(0, 3)]);
    const mirror = r() < .65, tiles = Array.from({ length: n }, () => Array.from({ length: m }, () => r() < .5));
    if (mirror) for (let j = 0; j < n; j++) for (let i = m / 2; i < m; i++) tiles[j][i] = !tiles[j][m - 1 - i];
    // Join the edge middles that an arc connects; each group is one ribbon.
    const parent = new Map(), find = (k) => { while (parent.has(k) && parent.get(k) !== k) k = parent.get(k); return k; };
    const edges = (i, j) => [`h${i},${j}`, `v${i + 1},${j}`, `h${i},${j + 1}`, `v${i},${j}`]; // bottom, right, top, left
    const join = (a, b) => parent.set(find(a), find(b));
    tiles.forEach((row, j) => row.forEach((t, i) => { const [b, right, top, left] = edges(i, j); if (t) { join(b, left); join(top, right); } else { join(b, right); join(top, left); } }));
    const colors = new Map(), colorOfLoop = (k) => { if (!colors.has(k)) colors.set(k, colors.size % LEVELS); return colors.get(k); };
    return (x, y) => {
      const gx = (x / size) + m / 2, gy = (y + 1) / size, i = clamp(Math.floor(gx), 0, m - 1), j = clamp(Math.floor(gy), 0, n - 1), u = gx - i, v = gy - j, t = tiles[j][i], [b, , top] = edges(i, j);
      const first = t ? Math.hypot(u, v) : Math.hypot(1 - u, v), second = t ? Math.hypot(1 - u, 1 - v) : Math.hypot(u, 1 - v);
      for (const [d, edge] of [[first, b], [second, top]]) {
        const off = Math.abs(d - .5); if (off < width) return off > width - .07 ? INK_AREA : off < .045 ? LINEN_AREA : colorOfLoop(find(edge));
      }
      return ground;
    };
  },
  /** Large discs and halves that lie over each other. */
  discs(r, A) {
    const shapes = Array.from({ length: r.whole(5, 9) }, () => ({ x: r.range(-A, A) * .8, y: r.range(-.8, .8), size: r.range(.28, .95), hole: r() < .45 ? r.range(.35, .7) : 0, half: r.pick([null, null, 0, 1, 2, 3]), add: r.whole(1, 5) }));
    const ground = r.pick([LINEN_AREA, INK_AREA, 0]);
    return (x, y) => {
      let sum = 0;
      for (const s of shapes) {
        const u = x - s.x, v = y - s.y, d = Math.hypot(u, v) / s.size;
        if (d > 1 || d < s.hole || (s.half !== null && [u < 0, v < 0, u > 0, v > 0][s.half])) continue;
        sum += s.add;
      }
      return sum ? sum % LEVELS : ground;
    };
  },
  /** A cellular automaton: the code is the rule that decides every next row. */
  automaton(r, A) {
    const rule = r.pick([30, 45, 60, 90, 110, 126, 150, 182, 22]), cell = r.pick([.03, .04, .055]), columns = Math.ceil(2 * A / cell) + 2, rows = Math.ceil(2 / cell) + 2, single = r() < .4, mirror = r() < .6;
    let line = Array.from({ length: columns }, (_, i) => (single ? Number(i === columns >> 1) : Number(r() < .35)));
    if (mirror) line = line.map((_, i) => line[Math.min(i, columns - 1 - i)]);
    const grid = [line], part = r.whole(8, 20), empty = r.pick([INK_AREA, LINEN_AREA]);
    for (let j = 1; j < rows; j++) grid.push(grid[j - 1].map((c, i, l) => (rule >> (4 * l[wrap(i - 1, columns)] + 2 * c + l[wrap(i + 1, columns)])) & 1));
    const order = Array.from({ length: 40 }, () => r.whole(0, LEVELS - 1));
    return (x, y) => {
      const i = clamp(Math.floor((x + A) / cell), 0, columns - 1), j = clamp(Math.floor((1 - y) / cell), 0, rows - 1);
      return grid[j][i] ? order[Math.floor(j / part)] : empty === LINEN_AREA && Math.floor(j / part) % 2 ? order[20 + Math.floor(j / part)] : empty;
    };
  },
  /** A plant that grows by the code, with leaves and flowers. */
  tree(r, A) {
    const marks = [], ground = r.pick([LINEN_AREA, INK_AREA, 0]), leaf = r.range(.05, .1), spread = r.range(.4, .85), shrink = r.range(.66, .8), depth = r.whole(4, 6), bow = r.range(-.25, .25), petals = r.whole(4, 8);
    const grow = (x, y, a, length, k) => {
      const x2 = x + Math.sin(a) * length, y2 = y + Math.cos(a) * length;
      marks.push({ x, y, x2, y2, w: .009 + .011 * k, area: ground === INK_AREA ? 6 : INK_AREA });
      const side = r() < .5 ? 1 : -1; marks.push({ leaf: true, x: (x + x2) / 2 + side * leaf * .8 * Math.cos(a), y: (y + y2) / 2 - side * leaf * .8 * Math.sin(a), a: a + side * .9, size: leaf, area: r.whole(1, 3) });
      if (k === 0) { marks.push({ flower: true, x: x2, y: y2, size: r.range(.07, .14), area: r.whole(3, 7), heart: r.whole(1, 5) }); return; }
      const next = length * shrink; grow(x2, y2, a + spread * r.range(.7, 1.2) + bow, next, k - 1); grow(x2, y2, a - spread * r.range(.6, 1.1) + bow, next, k - 1);
    };
    grow(0, -.86, r.range(.12, .5), r.range(.38, .5), depth); marks.push({ x: 0, y: -1, x2: 0, y2: r.range(.1, .5), w: .05, area: ground === INK_AREA ? 6 : INK_AREA }, { flower: true, x: 0, y: r.range(.3, .55), size: r.range(.2, .3), area: 4, heart: 2 });
    marks.reverse();
    for (const m of marks) { // only marks near a point are measured, which is much quicker
      const reach = m.leaf || m.flower ? m.size : m.w, x2 = m.x2 ?? m.x, y2 = m.y2 ?? m.y;
      Object.assign(m, { left: Math.min(m.x, x2) - reach, right: Math.max(m.x, x2) + reach, low: Math.min(m.y, y2) - reach, high: Math.max(m.y, y2) + reach });
    }
    return (x, y) => {
      if (y < -.86) return Math.floor((y + 1) * 28) % 2 ? 1 : 5;
      for (const m of marks) {
        if (x < m.left || x > m.right || y < m.low || y > m.high) continue;
        if (m.flower) { const u = x - m.x, v = y - m.y, d = Math.hypot(u, v) / m.size; if (d < .34) return m.heart; if (d < .72 + .28 * Math.cos(petals * Math.atan2(v, u))) return m.area; continue; }
        if (m.leaf) { const u = x - m.x, v = y - m.y, l = u * Math.sin(m.a) + v * Math.cos(m.a), c = u * Math.cos(m.a) - v * Math.sin(m.a); if ((l / m.size) ** 2 + (c / m.size / .42) ** 2 < 1) return m.area; continue; }
        const dx = m.x2 - m.x, dy = m.y2 - m.y, t = clamp(((x - m.x) * dx + (y - m.y) * dy) / (dx * dx + dy * dy)); if (Math.hypot(x - m.x - t * dx, y - m.y - t * dy) < m.w) return m.area;
      }
      return ground;
    };
  },
  /** Blocks of quarter circles, halves and stripes, each with its own turn. */
  blocks(r, A) {
    const n = r.whole(3, 6), m = Math.round(n * A), kinds = Array.from({ length: n }, () => Array.from({ length: m }, () => ({ kind: r.whole(0, 5), turn: r.whole(0, 3), a: r.whole(0, LEVELS - 1), b: r() < .3 ? LINEN_AREA : r.whole(0, LEVELS - 1), c: r() < .4 ? INK_AREA : r.whole(0, LEVELS - 1) })));
    return (x, y) => {
      const gx = clamp((x / A + 1) / 2 * m, 0, m - .001), gy = clamp((y + 1) / 2 * n, 0, n - .001), b = kinds[Math.floor(gy)][Math.floor(gx)]; let u = gx % 1, v = gy % 1;
      for (let k = 0; k < b.turn; k++) [u, v] = [1 - v, u];
      const d = Math.hypot(u, v), e = Math.hypot(u - .5, v - .5);
      return [d < .5 ? b.a : d < 1 ? b.b : b.c, u > v ? b.a : b.b, Math.floor(u * 6) % 2 ? b.a : b.c, e < .22 ? b.c : e < .44 ? b.a : b.b, Math.max(Math.abs(u - .5), Math.abs(v - .5)) < .24 ? b.a : b.b, u > .5 !== v > .5 ? b.a : b.b][b.kind];
    };
  },
};

function noiseField(r) {
  const grid = Array.from({ length: 1024 }, () => r());
  const at = (i, j) => grid[wrap(i, 32) * 32 + wrap(j, 32)];
  return (x, y) => { x += 16; y += 16; const i = Math.floor(x), j = Math.floor(y), u = smooth(x - i), v = smooth(y - j); return mix(mix(at(i, j), at(i + 1, j), u), mix(at(i, j + 1), at(i + 1, j + 1), u), v); };
}

/** Gives every area to a network, so that the painted surface follows the shares. */
function dyeAreas(areas, networks, r) {
  const size = Array(LEVELS).fill(0); for (const a of areas) if (a >= 0) size[a]++;
  const total = size.reduce((a, b) => a + b, 0) || 1, wanted = networks.map((n) => n.share), used = networks.map(() => 0), owner = Array(LEVELS).fill(0);
  const byLargest = [...size.keys()].sort((a, b) => size[b] - size[a] || a - b);
  for (const a of byLargest) { let best = 0; networks.forEach((_, k) => { if (wanted[k] - used[k] > wanted[best] - used[best] + 1e-9) best = k; }); owner[a] = best; used[best] += size[a] / total; }
  networks.forEach((n, k) => { // even a small share must be seen
    if (used[k] > 0) return;
    const spare = byLargest.filter((a) => size[a] && owner.filter((o, b) => o === owner[a] && size[b]).length > 1).sort((a, b) => Math.abs(size[a] / total - n.share) - Math.abs(size[b] / total - n.share))[0];
    if (spare !== undefined) owner[spare] = k;
  });
  const turn = networks.map(() => r.whole(0, 1)), seen = networks.map(() => 0);
  return byLargest.reduce((dye, a) => { const k = owner[a]; dye[a] = { network: k, color: DYES[networks[k].color % DYES.length][[[0, 1, 2, 3], [1, 0, 2, 3]][turn[k]][seen[k]++ % 4]] }; return dye; }, []);
}

/** networks: [{color, share}]. Returns {data, family, symmetry, used}; 4 bytes for each crossing of threads. */
function weaveArt(hex, networks, width, height) {
  const r = randomFrom(hex), A = width / height, names = Object.keys(FAMILIES);
  const family = names[parseInt(hex.slice(0, 2), 16) % names.length];
  const symmetry = r.pick(["ribbons", "blocks"].includes(family) ? ["none", "turned", "fourfold"] : ["tree"].includes(family) ? ["mirror"] : ["strata", "discs"].includes(family) ? ["none", "turned", "mirror"] : ["automaton", "medallion"].includes(family) ? ["mirror"] : ["fourfold", "mirror"]);
  const at = FAMILIES[family](r, A), fold = FOLDS[symmetry], areas = new Int8Array(width * height);
  const frame = r.whole(3, 7), edge = r.pick(["teeth", "checks", "lines", "plain"]), edgeArea = r.whole(0, LEVELS - 1), edgeOther = r.pick([LINEN_AREA, INK_AREA]);
  for (let j = 0; j < height; j++) for (let i = 0; i < width; i++) {
    const near = Math.min(i, j, width - 1 - i, height - 1 - j), along = near === i || near === width - 1 - i ? j : i;
    let area;
    if (near < frame) area = { teeth: Math.abs(along % (frame * 2) - frame) > near, checks: (Math.floor(along / 3) + Math.floor(near / 3)) % 2 === 0, lines: near % 3 === 1, plain: true }[edge] ? edgeArea : edgeOther;
    else if (near === frame) area = INK_AREA;
    else area = at(...fold(((i + .5) / width * 2 - 1) * A, (j + .5) / height * 2 - 1));
    areas[j * width + i] = area;
  }
  const dyes = dyeAreas(areas, networks, r), weaves = Array.from({ length: LEVELS + 2 }, () => r.pick([1, 1, 2, 2, 3, 4, 6]));
  const data = new Uint8Array(width * height * 4), used = networks.map(() => 0); let colored = 0;
  areas.forEach((a, k) => {
    const color = a === LINEN_AREA ? PALE : a === INK_AREA ? INK : dyes[a].color;
    if (a >= 0) { used[dyes[a].network]++; colored++; }
    data.set([...rgb(color), weaves[a + 2] * 16 + 2], k * 4);
  });
  return { data, family, symmetry, used: used.map((u) => u / colored) };
}
