/*
 * PROTOTYPE ONLY. The texts of a page: a file name in at most two lines, and sizes that fit the board.
 * The page needs #board (texts in normal flow), #file and #fullname. Load stage.js first.
 */
"use strict";
const testName = new URLSearchParams(location.search).get("name"); // ?name= gives the file another name, to test long names

const board = {
  name: "", key: "",
  /** The full name if it fits in two lines, or else its start and its ending: "blender-5.0.0...x64.tar.xz". */
  writeName() {
    const h = document.querySelector("#file"), letters = Array.from(this.name), fits = () => h.getBoundingClientRect().height <= parseFloat(getComputedStyle(h).lineHeight) * 2 + 1;
    const cut = (keep) => { const tail = Math.max(10, Math.round(keep * .4)); return `${letters.slice(0, keep - tail).join("")}...${letters.slice(-tail).join("")}`; };
    h.textContent = this.name; let low = 12, high = letters.length;
    if (!fits()) { while (low < high) { const middle = Math.ceil((low + high) / 2); h.textContent = cut(middle); if (fits()) low = middle; else high = middle - 1; } h.textContent = cut(low); }
    if (h.textContent !== this.name) { h.tabIndex = 0; h.setAttribute("aria-label", this.name); } else { h.removeAttribute("tabindex"); h.removeAttribute("aria-label"); this.showName(false); }
  },
  showName(on) {
    const tip = document.querySelector("#fullname"), h = document.querySelector("#file"), show = on && h.tabIndex === 0; tip.classList.toggle("on", show); if (!show) return;
    const b = h.getBoundingClientRect(), wide = Math.min(460, innerWidth - 24); setText(tip, this.name); Object.assign(tip.style, { left: `${Math.min(b.left, innerWidth - wide - 12)}px`, top: `${b.bottom + 6}px`, width: `${wide}px` });
  },
  /** First a smaller title, then all texts smaller. Works only if key changed. Returns true if it did. */
  fit(key) {
    if (key === this.key) return false; this.key = key; const b = document.querySelector("#board");
    for (const [title, fit] of [[1, 1], [.88, 1], [.76, 1], [.76, .93], [.76, .86], [.76, .8], [.76, .74], [.76, .68], [.76, .62]]) { b.style.setProperty("--title", title); b.style.setProperty("--fit", fit); this.writeName(); if (b.scrollHeight <= b.clientHeight) break; } return true;
  },
};
const fullName = () => board.name;
for (const [event, on] of [["pointerenter", true], ["focus", true], ["pointerleave", false], ["blur", false]]) document.querySelector("#file").addEventListener(event, () => board.showName(on));
addEventListener("keydown", (k) => { if (k.key === "Escape") board.showName(false); });
