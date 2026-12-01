/* HeatMind (MoPreCont) — minimal Lovelace card for the HACS integration (fase 3).
 *
 * Manual install (a separate HACS plugin repo follows later):
 *   1. copy this file to /config/www/heatmind/heatmind-card.js
 *   2. Settings -> Dashboards -> Resources -> Add resource: /local/heatmind/heatmind-card.js (module)
 *   3. add to a view (raw editor):  - type: custom:heatmind-card
 *
 * Shows: mode (shadow/active), marker switch, per-zone shadow plan, kWh/cost, and buttons
 * for the marker, fit_now and refresh. Data: sensor.mpc_heating_status, sensor.mpc_heating_plan,
 * switch.mpc_heating_active.
 */
class HeatmindCard extends HTMLElement {
  set hass(h) {
    this._hass = h;
    if (!this._rendered) { this._rendered = true; this._render(); }
    else this._update();
  }
  setConfig(cfg) { this._title = cfg.title || "HeatMind"; if (!this._rendered) this._render(); }
  getCardSize() { return 4; }

  _st(eid) { return this._hass.states[eid]; }
  _call(domain, service, data) { this._hass.callService(domain, service, data); }

  _render() {
    this.innerHTML = `<ha-card><div class="card" style="padding:12px">
      <div style="font-weight:600" class="t"></div><div class="body"></div></div></ha-card>`;
    this._update();
  }

  _update() {
    const h = this._hass; if (!h) return;
    const status = this._st("sensor.mpc_heating_status") || {};
    const plan = this._st("sensor.mpc_heating_plan") || {};
    const marker = this._st("switch.mpc_heating_active");
    const markerOn = marker && marker.state === "on";
    const a = status.attributes || {};
    const p = plan.attributes || {};
    const zones = Object.entries(p.zones || {}).map(([n, z]) =>
      `<tr><td>${n}</td><td>${(p.measured && p.measured[n] != null) ? p.measured[n] + " °C" : "—"}</td>` +
      `<td>${z.sp_now != null ? z.sp_now + " °C" : "—"}</td></tr>`).join("");
    const mode = markerOn ? "active (HACS)" : "shadow";
    this.querySelector(".t").textContent = `${this._title || "HeatMind"} — ${mode}` +
      (markerOn ? "" : " (AppDaemon MPC in control)");
    this.querySelector(".body").innerHTML = `
      <table style="border-collapse:collapse;font-size:13px">
        <tr><th align="left">zone</th><th align="left">measured</th><th align="left">plan sp</th></tr>${zones}
      </table>
      <div style="margin-top:6px;font-size:12px;opacity:.8">
        plan: ${plan.state || "—"} · ${p.kwh != null ? p.kwh.toFixed(1) + " kWh" : ""} ·
        ${p.cost != null ? "€" + p.cost.toFixed(2) : ""} · sup ${p.sup_now ?? "—"} °C ·
        need ${p.need_w ?? "—"} W · fit ${a.fit ? JSON.stringify(a.fit.time || "") : "—"}
      </div>
      <div style="margin-top:8px;display:flex;gap:6px">
        <mwc-button id="mk">${markerOn ? "Hand over to AppDaemon (marker off)" : "Take control (marker on)"}</mwc-button>
        <mwc-button id="fit">fit_now</mwc-button>
        <mwc-button id="ref">refresh</mwc-button>
      </div>`;
    this.querySelector("#mk").onclick = () =>
      this._call("switch", markerOn ? "turn_off" : "turn_on", { entity_id: "switch.mpc_heating_active" });
    this.querySelector("#fit").onclick = () => this._call("mpc_heating", "fit_now", {});
    this.querySelector("#ref").onclick = () => this._call("mpc_heating", "refresh", {});
  }
}
customElements.define("heatmind-card", HeatmindCard);
window.customCards = window.customCards || [];
window.customCards.push({ type: "heatmind-card", name: "HeatMind (MoPreCont)", description: "Shadow MPC plan + marker control" });
