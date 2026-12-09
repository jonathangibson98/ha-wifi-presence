// WiFi Presence sidebar page: a scanner-style list of devices.
const esc = (v) =>
  String(v ?? "").replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

const TYPES = {
  wifi: { label: "WiFi", icon: "mdi:wifi", color: "#43a047" },
  bluetooth: { label: "Bluetooth", icon: "mdi:bluetooth", color: "#f57c00" },
  ibeacon: { label: "iBeacon", icon: "mdi:access-point", color: "#d81bce" },
};
const FILTERS = [["all", "All"], ["tracked", "Tracked"], ["wifi", "WiFi"], ["bluetooth", "Bluetooth"]];
const SORTS = [["signal", "Signal"], ["name", "Name"], ["recent", "Last seen"]];

const ago = (s) =>
  s == null ? "" : s < 60 ? `${s}s ago` : s < 3600 ? `${Math.floor(s / 60)}m ago` : `${Math.floor(s / 3600)}h ago`;

const STYLE = `
:host { display:block; min-height:100vh; background:var(--primary-background-color);
  color:var(--primary-text-color); font-family:var(--ha-font-family-body, Roboto, sans-serif); }
header { background:var(--primary-background-color);
  padding-top:env(safe-area-inset-top); border-bottom:1px solid var(--divider-color); }
.top { display:flex; align-items:center; gap:8px; padding:8px 12px 0; min-height:44px; }
h1 { margin:0; padding:0 16px 8px; font-size:34px; }
.controls { display:flex; flex-direction:column; gap:8px; padding:0 12px 10px; }
.row { display:flex; gap:8px; flex-wrap:wrap; align-items:center; }
input { flex:1; min-width:0; font:inherit; font-size:16px; padding:10px 12px; border-radius:10px;
  border:1px solid var(--divider-color); background:var(--card-background-color); color:inherit; }
button { font:inherit; font-size:14px; padding:8px 14px; border:0; border-radius:10px; cursor:pointer;
  background:var(--secondary-background-color); color:inherit; }
button.on, button.primary { background:var(--primary-color); color:var(--text-primary-color, #fff); }
button.danger { background:var(--error-color); color:#fff; }
.device { display:flex; gap:14px; padding:16px 14px; border-bottom:1px solid var(--divider-color); }
.badge { flex:none; width:56px; height:56px; border-radius:50%; display:flex; align-items:center;
  justify-content:center; color:#fff; --mdc-icon-size:30px; }
.body { flex:1; min-width:0; overflow-wrap:anywhere; }
.head { display:flex; justify-content:space-between; gap:8px; align-items:flex-start; }
.name { font-size:20px; font-weight:700; }
.name.na { color:var(--secondary-text-color); }
.line { font-size:14px; margin-top:3px; }
.foot { display:flex; flex-wrap:wrap; gap:14px; align-items:center; margin-top:12px;
  font-size:14px; color:var(--secondary-text-color); }
.bars { display:inline-flex; gap:2px; align-items:flex-end; height:16px; margin-right:6px; vertical-align:middle; }
.bars i { width:5px; border-radius:2px; background:var(--divider-color); }
.bars i.lit { background:#e8b931; }
.state { font-weight:700; }
.home { color:var(--success-color, #43a047); }
.away { color:var(--error-color, #db4437); }
.edit { display:flex; gap:8px; margin-top:10px; }
.msg { padding:24px 16px; color:var(--secondary-text-color); }
`;

class WifiPresencePanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._devices = null;
    this._filter = "all";
    this._sort = "signal";
    this._search = "";
    this._editing = null;
    this._confirm = null;
    this._error = "";
  }

  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    if (this._menu) this._menu.hass = hass;
    if (first && this.isConnected) this._start();
  }

  set narrow(narrow) {
    this._narrow = narrow;
    if (this._menu) this._menu.narrow = narrow;
  }

  connectedCallback() {
    if (!this._list) this._build();
    if (this._hass) this._start();
  }

  disconnectedCallback() {
    clearInterval(this._timer);
    this._timer = null;
  }

  _start() {
    if (this._timer) return;
    this._refresh();
    this._timer = setInterval(() => this._refresh(), 5000);
  }

  _build() {
    this.shadowRoot.innerHTML = `<style>${STYLE}</style>
      <header>
        <div class="top"><ha-menu-button></ha-menu-button></div>
        <h1>Scanner</h1>
        <div class="controls">
          <div class="row"><input type="search" placeholder="Search name, MAC, IP, room"></div>
          <div class="row filters"></div>
          <div class="row sorts"></div>
        </div>
      </header>
      <main></main>`;
    const root = this.shadowRoot;
    this._menu = root.querySelector("ha-menu-button");
    this._menu.hass = this._hass;
    this._menu.narrow = this._narrow;
    this._list = root.querySelector("main");
    root.querySelector("input[type=search]").addEventListener("input", (e) => {
      this._search = e.target.value.toLowerCase();
      this._render();
    });
    root.addEventListener("click", (e) => this._click(e));
    this._render();
  }

  async _refresh() {
    try {
      const result = await this._hass.callWS({ type: "wifi_presence/devices" });
      this._devices = result.devices;
      this._error = "";
    } catch (err) {
      this._error = err.message || "Couldn't load devices";
    }
    // Don't redraw under someone's thumbs while they're typing a name.
    if (!this._editing) this._render();
  }

  async _send(message) {
    try {
      await this._hass.callWS(message);
    } catch (err) {
      this._error = err.message || "That didn't work";
      this._render();
      return;
    }
    // The integration reloads after a change, so give it a moment.
    setTimeout(() => this._refresh(), 1000);
  }

  _click(event) {
    const button = event.target.closest("button");
    if (!button) return;
    const { action, key, value } = button.dataset;
    if (action === "filter") this._filter = value;
    if (action === "sort") this._sort = value;
    if (action === "rename") this._editing = key;
    if (action === "cancel") this._editing = null;
    if (action === "save") {
      const name = this.shadowRoot.querySelector(".edit input").value;
      this._editing = null;
      this._send({ type: "wifi_presence/rename", key, name });
    }
    if (action === "track") this._send({ type: "wifi_presence/track", key, tracked: true });
    if (action === "remove") {
      if (this._confirm === key) {
        this._confirm = null;
        this._send({ type: "wifi_presence/track", key, tracked: false });
      } else {
        this._confirm = key;
      }
    } else {
      this._confirm = null;
    }
    this._render();
  }

  _visible() {
    const q = this._search;
    const list = (this._devices || []).filter((d) => {
      if (this._filter === "tracked" && !d.tracked) return false;
      if (this._filter === "wifi" && d.type !== "wifi") return false;
      if (this._filter === "bluetooth" && d.type === "wifi") return false;
      return !q || [d.name, d.mac, d.address, d.ip, d.manufacturer, d.room]
        .some((v) => String(v ?? "").toLowerCase().includes(q));
    });
    const by = {
      signal: (d) => -(d.rssi ?? -999),
      name: (d) => (d.name === "N/A" ? "￿" : d.name.toLowerCase()),
      recent: (d) => d.seen_seconds ?? 1e9,
    }[this._sort];
    return list.sort((a, b) => (by(a) > by(b) ? 1 : by(a) < by(b) ? -1 : a.key.localeCompare(b.key)));
  }

  _chips(selector, action, options, current) {
    this.shadowRoot.querySelector(selector).innerHTML = options
      .map(([v, label]) =>
        `<button data-action="${action}" data-value="${v}" class="${v === current ? "on" : ""}">${label}</button>`)
      .join("");
  }

  _card(d) {
    const type = TYPES[d.type];
    const key = esc(d.key);
    const line = (label, value) =>
      value ? `<div class="line"><b>${label}:</b> ${esc(value)}</div>` : "";
    let bars = "";
    if (d.rssi != null) {
      const lit = d.rssi >= -65 ? 3 : d.rssi >= -85 ? 2 : 1;
      bars = `<span><span class="bars">${[7, 11, 16]
        .map((h, i) => `<i style="height:${h}px" class="${i < lit ? "lit" : ""}"></i>`)
        .join("")}</span>${esc(d.rssi)} dBm</span>`;
    }
    const state = !d.tracked ? "" : d.connected
      ? `<span class="state home">Home</span>` : `<span class="state away">Away</span>`;
    const actions = d.tracked
      ? `<button data-action="remove" data-key="${key}" class="${this._confirm === d.key ? "danger" : ""}">${this._confirm === d.key ? "Tap to confirm" : "Remove"}</button>`
      : `<button data-action="track" data-key="${key}" class="primary">Track</button>`;
    const edit = this._editing === d.key
      ? `<div class="edit"><input maxlength="60" value="${esc(d.custom_name)}" placeholder="New name">
           <button data-action="save" data-key="${key}" class="primary">Save</button>
           <button data-action="cancel">Cancel</button></div>` : "";
    return `<div class="device">
      <div class="badge" style="background:${type.color}"><ha-icon icon="${type.icon}"></ha-icon></div>
      <div class="body">
        <div class="head"><div class="name ${d.name === "N/A" ? "na" : ""}">${esc(d.name)}</div>${actions}</div>
        ${line("Type", type.label + (d.random_mac ? " (random MAC)" : ""))}
        ${line("IP", d.ip)}
        ${line("MAC", d.mac)}
        ${line("Address", d.address)}
        ${line("Manufacturer", d.manufacturer)}
        ${line("Manufacturer Data", d.data.join(" "))}
        ${line("Services", d.services.join(", "))}
        ${line("Nearest room", d.room)}
        ${line("Distance", d.distance_ft != null ? `about ${Math.round(d.distance_ft)} ft` : "")}
        <div class="foot">${bars}${d.seen_seconds != null ? `<span>${ago(d.seen_seconds)}</span>` : ""}${state}
          <button data-action="rename" data-key="${key}">Rename</button></div>
        ${edit}
      </div></div>`;
  }

  _render() {
    if (!this._list) return;
    this._chips(".filters", "filter", FILTERS, this._filter);
    this._chips(".sorts", "sort", SORTS, this._sort);
    const error = this._error ? `<div class="msg">${esc(this._error)}</div>` : "";
    if (!this._devices) {
      this._list.innerHTML = error || `<div class="msg">Scanning...</div>`;
      return;
    }
    const list = this._visible();
    this._list.innerHTML = error + (list.length
      ? list.map((d) => this._card(d)).join("")
      : `<div class="msg">Nothing matches.</div>`);
  }
}

customElements.define("wifi-presence-panel", WifiPresencePanel);
