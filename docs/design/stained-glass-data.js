/*
 * PROTOTYPE ONLY. What the final design needs beyond the simulator in stage.js. Load stage.js first.
 *
 * 1. A file without a checksum is also read to the end, so its own SHA-256 is known. NOT IN THE API YET.
 * 2. If every network is gone, the state is waiting_for_network, as in docs/api.md.
 * 3. The download can have 1, 2, 3 or 5 networks.
 */
"use strict";
const PIXEL = { id: 2, label: "Pixel 8", name: "usb0", type: "USB tether", low: 1.8, high: 2.2 };
const WIFI = { id: 1, label: "Home Wi-Fi", name: "wlan0", type: "Wi-Fi", low: 4, high: 7 };
const GALAXY = { id: 3, label: "Galaxy A54", name: "usb1", type: "USB tether", low: 1.35, high: 1.65 };
const NETWORK_SETS = {
  1: [PIXEL], 2: [WIFI, PIXEL], 3: [WIFI, PIXEL, GALAXY],
  5: [{ id: 4, label: "Office LAN", name: "eth0", type: "Ethernet", low: 7, high: 9 }, WIFI, PIXEL, GALAXY, { id: 5, label: "Redmi Note 13", name: "usb2", type: "USB tether", low: 1, high: 1.3 }],
};
function useNetworks(count) { NETWORKS.splice(0, NETWORKS.length, ...NETWORK_SETS[count]); }

{
  const stage = StageSimulator.prototype, view = stage.view;
  stage.view = function () {
    const v = view.call(this), plugged = this.nets.some((n) => n.plugged);
    if (this.state === "completed" && this.what?.outcome === "none") v.sha256 = CODES[this.what.code];
    if (this.state === "downloading" && !plugged) v.state = "waiting_for_network";
    return v;
  };
  stage.download = Simulator.prototype.download; // also without a checksum, "verifying" comes next
  stage.toCheck = function () {
    if (!this.nets.some((n) => n.plugged)) this.plug(this.nets[0].id);
    const send = this.send; this.send = () => {};
    if (!this.ended) for (let i = 0; i < 30000 && ["checking", "downloading"].includes(this.state) && !this.nearEnd(); i++) this.step(1 / 60);
    this.send = send;
    if (!(this.nearEnd() && this.state === "downloading")) { this.ended = false; this.state = "verifying"; this.verified = 0; }
    this.sent = null; this.message();
  };
}
