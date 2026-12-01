// Bedieningsbalk voor bewoners, gedeeld door het huisoverzicht (house.html) en de Regeling-pagina (mpc.html).
// Eén component, zodat beide pagina's dezelfde knoppen, dezelfde uitleg en dezelfde toestand laten zien.
//   <div id="ctl"></div>
//   <script src="huis_bediening.js" data-page="huis" data-other="regeling" data-other-label="Regeling"></script>
// data-other is het pad van de andere dashboard-view (zelfde dashboard); de knop rechts gaat erheen.
// Pas de entiteiten hieronder aan als jouw helpers anders heten; een ontbrekende entiteit wordt overgeslagen.
(function () {
  const script = document.currentScript || { dataset: {} };
  const E = {
    status: "sensor.mpc_status",
    mpc: "input_boolean.mpc_active",
    profile: "input_select.mpc_profiel",
    cv: "input_select.mpc_cv_modus",           // fase 3: Auto / Verwarmen / Koelen / Uit
    night: "input_boolean.mpc_nachtverlaging",
    visitors: "input_number.visitors",
    offset: "input_number.mpc_voorkeur_offset",
    zonePref: id => `input_number.mpc_voorkeur_${id}`,     // 0 = volg het weekpatroon
  };
  const MAIN = ["Comfort", "Balans", "Zuinig"];             // als knop; de rest in het keuzemenu
  const HINT = {
    Comfort: "Zo dicht mogelijk bij je voorkeurstemperatuur",
    Balans: "Een beetje ruimte rond je voorkeur, voor lagere kosten",
    Zuinig: "Meer ruimte rond je voorkeur, zo weinig mogelijk energie",
    Goedkoop: "Stookt als stroom goedkoop is",
    "Gezonde lucht": "Ventileert meer, ook als dat wat warmte kost",
    Zon: "Gebruikt eigen zonnestroom om warmte op te slaan",
    Eigen: "Eigen instellingen (Regeling > Doelen)",
  };

  const css = `
  #ctl{font-size:13px;color:#EAF0F4;padding:10px 12px 4px}
  #ctl[data-page=regeling]{padding:12px 0 2px}
  #ctl .row{display:flex;flex-wrap:wrap;align-items:center;gap:8px 14px}
  #ctl .msg{display:flex;align-items:center;gap:8px;flex:1 1 320px;min-width:0;line-height:1.35}
  #ctl .dot{flex:none;width:9px;height:9px;border-radius:50%;background:#8FA5B4}
  #ctl .dot[data-s=on]{background:#FF8A3D;box-shadow:0 0 0 3px rgba(255,138,61,.18)}
  #ctl .dot[data-s=off]{background:#8CCB9B}
  #ctl .grp{display:flex;align-items:center;gap:6px;flex-wrap:wrap}
  #ctl .lab{color:#9DB0BF}
  #ctl button,#ctl select{font:inherit;font-size:13px;color:#9DB0BF;background:#22303B;border:1px solid #3B4955;
    border-radius:16px;padding:5px 12px;cursor:pointer}
  #ctl select{padding:5px 8px}
  #ctl button:hover,#ctl select:hover{border-color:#8FA5B4}
  #ctl button[aria-pressed=true]{color:#1C2630;background:#EAF0F4;border-color:#EAF0F4}
  #ctl button.sw{display:inline-flex;align-items:center;gap:8px}
  #ctl button.sw .tr{width:30px;height:16px;border-radius:8px;background:#3B4955;position:relative;flex:none}
  #ctl button.sw .tr::after{content:"";position:absolute;top:2px;left:2px;width:12px;height:12px;border-radius:50%;
    background:#9DB0BF;transition:left .15s}
  #ctl button.sw[aria-checked=true]{color:#EAF0F4}
  #ctl button.sw[aria-checked=true] .tr{background:#FF8A3D}
  #ctl button.sw[aria-checked=true] .tr::after{left:16px;background:#1C2630}
  #ctl button.step{width:28px;padding:5px 0;text-align:center}
  #ctl .num{min-width:3.6em;text-align:center;font-variant-numeric:tabular-nums}
  #ctl button.go{margin-left:auto;color:#EAF0F4}
  #ctl button.more[aria-expanded=true]{color:#EAF0F4;border-color:#8FA5B4}
  #ctl .rooms{margin-top:10px;border-top:1px solid #3B4955;padding-top:8px;display:grid;
    grid-template-columns:minmax(90px,auto) minmax(64px,auto) auto 1fr;gap:6px 14px;align-items:center}
  #ctl .rooms .nm{font-weight:600}
  #ctl .rooms .t{color:#9DB0BF;font-variant-numeric:tabular-nums}
  #ctl .rooms .note{color:#FFB27D;display:flex;gap:8px;align-items:center;flex-wrap:wrap}
  #ctl .rooms .note.pat{color:#9DB0BF}
  #ctl .rooms .help{grid-column:1/-1;color:#9DB0BF;font-size:12px;margin:2px 0 0}
  #ctl :focus-visible{outline:2px solid #FF8A3D;outline-offset:2px}
  #ctl [hidden]{display:none!important}
  @media (max-width:560px){#ctl .rooms{grid-template-columns:1fr auto}#ctl .rooms .t{text-align:right}
    #ctl .rooms .note{grid-column:1/-1}}
  @media (prefers-reduced-motion:reduce){#ctl button.sw .tr::after{transition:none}}`;
  const st = document.createElement("style"); st.textContent = css; document.head.appendChild(st);

  const root = document.getElementById("ctl");
  if (!root) return;
  root.dataset.page = script.dataset.page || "huis";
  const el = (tag, attrs = {}, kids = []) => {
    const n = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs)) k === "text" ? (n.textContent = v) : n.setAttribute(k, v);
    kids.forEach(c => n.append(c)); return n;
  };
  const hass = () => { try { return parent.document.querySelector("home-assistant").hass; } catch (e) { return null; } };
  const call = (domain, service, data) => { const h = hass(); if (h) h.callService(domain, service, data); };
  const cmd = data => { const h = hass(); if (h) h.callWS({ type: "fire_event", event_type: "mpc_command", event_data: data }); };
  const nl = (v, d = 1) => Number(v).toLocaleString("nl-NL", { minimumFractionDigits: d, maximumFractionDigits: d });
  const signed = v => (v > 0 ? "+" : v < 0 ? "−" : "±") + nl(Math.abs(v)) + " K";
  const hhmm = t => new Date(t * 1000).toLocaleTimeString("nl-NL", { hour: "2-digit", minute: "2-digit" });
  const store = { get: k => { try { return sessionStorage.getItem(k); } catch (e) { return null; } },
                  set: (k, v) => { try { sessionStorage.setItem(k, v); } catch (e) {} } };
  const switchBtn = (label, title) => el("button", { class: "sw", role: "switch", "aria-checked": "false", title },
                                         [el("span", { class: "tr" }), el("span", { text: label })]);

  // --- first row: status sentence + link to the other page
  const dot = el("span", { class: "dot" }), msg = el("span", { text: "Verwarming laden…" });
  const msgBox = el("div", { class: "msg", role: "status" }, [dot, msg]);
  const other = script.dataset.other;
  const goBtn = el("button", { class: "go", text: (script.dataset.otherLabel || other || "") + " ›",
                               title: "Naar de andere pagina van dit dashboard" });
  goBtn.hidden = !other;
  goBtn.onclick = () => {
    try {
      const p = parent.location.pathname.split("/"); p[p.length - 1] = other;
      parent.history.pushState(null, "", p.join("/"));
      parent.dispatchEvent(new CustomEvent("location-changed", { detail: { replace: false } }));
    } catch (e) {}
  };
  // --- second row: the controls
  const mpcBtn = switchBtn("Slim regelen", "Uit: de gewone thermostaatregeling stuurt. Aan: MPC plant vooruit op weer, zon en prijs.");
  mpcBtn.onclick = () => call("input_boolean", "toggle", { entity_id: E.mpc });

  const offNum = el("span", { class: "num", "aria-live": "polite", text: "±0,0 K" });
  const offMinus = el("button", { class: "step", "aria-label": "Hele huis koeler", text: "−" });
  const offPlus = el("button", { class: "step", "aria-label": "Hele huis warmer", text: "+" });
  const offGrp = el("div", { class: "grp", title: "Verschuift de voorkeur van alle ruimtes tegelijk" },
                    [el("span", { class: "lab", text: "Warmer/koeler" }), offMinus, offNum, offPlus]);
  // + / − respond at once: the new value shows immediately (optimistic), quick clicks add up, and the service
  // call goes out 350 ms after the last click. The local value is dropped once HA reports it (or after 8 s).
  const pending = {}, timers = {};
  const numVal = ent => {
    const h = hass(), s = h && h.states[ent], p = pending[ent];
    if (p) {
      if ((!timers[ent] && s && Math.abs(Number(s.state) - p.v) < 1e-6) || Date.now() - p.t > 8000) delete pending[ent];
      else return p.v;
    }
    return s ? Number(s.state) : null;
  };
  const setNum = (ent, v) => {
    pending[ent] = { v, t: Date.now() };
    clearTimeout(timers[ent]);
    timers[ent] = setTimeout(() => { timers[ent] = null; pending[ent].t = Date.now();
      call("input_number", "set_value", { entity_id: ent, value: v }); }, 350);
    render();
  };
  const stepNum = (ent, d) => { const h = hass(), s = h && h.states[ent]; if (!s) return;
    const a = s.attributes, step = Number(a.step || 0.5);
    const v = Math.min(Number(a.max ?? 2), Math.max(Number(a.min ?? -2), Math.round((numVal(ent) + d * step) / step) * step));
    setNum(ent, v); };
  offMinus.onclick = () => stepNum(E.offset, -1); offPlus.onclick = () => stepNum(E.offset, 1);

  const profGrp = el("div", { class: "grp", role: "group", "aria-label": "Stand" }, [el("span", { class: "lab", text: "Stand" })]);
  const profBtns = MAIN.map(o => { const b = el("button", { "aria-pressed": "false", title: HINT[o] || "", text: o });
    b.onclick = () => call("input_select", "select_option", { entity_id: E.profile, option: o }); profGrp.append(b); return b; });
  const more = el("select", { "aria-label": "Andere stand" });
  more.onchange = () => { if (more.value) call("input_select", "select_option", { entity_id: E.profile, option: more.value }); };
  profGrp.append(more);

  // CV-modus (fase 3): Auto / Verwarmen / Koelen / Uit, dezelfde chips als Regeling > Doelen
  const CV = ["Auto", "Verwarmen", "Koelen", "Uit"];
  const CVHINT = {
    Auto: "MPC kiest zelf: verwarmen of zomerbeheersing, op seizoen en dauwpunt",
    Verwarmen: "Altijd verwarmen, ook als het buiten warm is",
    Koelen: "Zomerbeheersing: koelvloer, geen verwarmplan",
    Uit: "Geen kleppen en geen koelen, de warmtepomp maakt alleen nog tapwater",
  };
  const cvGrp = el("div", { class: "grp", role: "group", "aria-label": "CV-modus" }, [el("span", { class: "lab", text: "CV" })]);
  const cvBtns = CV.map(o => { const b = el("button", { "aria-pressed": "false", title: CVHINT[o] || "", text: o });
    b.onclick = () => call("input_select", "select_option", { entity_id: E.cv, option: o }); cvGrp.append(b); return b; });

  const nightBtn = switchBtn("Nacht koeler", "'s Nachts mag het koeler worden (tijden en ondergrens: Regeling > Doelen)");
  nightBtn.onclick = () => call("input_boolean", "toggle", { entity_id: E.night });

  const vNum = el("span", { class: "num", "aria-live": "polite", text: "0" });
  vNum.style.minWidth = "1.5em";
  const vMinus = el("button", { class: "step", "aria-label": "Eén bezoeker minder", text: "−" });
  const vPlus = el("button", { class: "step", "aria-label": "Eén bezoeker meer", text: "+" });
  const visGrp = el("div", { class: "grp", title: "Extra mensen in huis: MPC ventileert daarop" },
                    [el("span", { class: "lab", text: "Bezoek" }), vMinus, vNum, vPlus]);
  vMinus.onclick = () => stepNum(E.visitors, -1); vPlus.onclick = () => stepNum(E.visitors, 1);

  const roomsBtn = el("button", { class: "more", "aria-expanded": "false", text: "Per ruimte" });
  const rooms = el("div", { class: "rooms", id: "ctl-rooms" });
  roomsBtn.setAttribute("aria-controls", "ctl-rooms");
  let open = store.get("mpc_rooms_open") === "1";
  roomsBtn.onclick = () => { open = !open; store.set("mpc_rooms_open", open ? "1" : "0"); render(); };

  root.append(el("div", { class: "row" }, [msgBox, goBtn]),
              el("div", { class: "row" }, [mpcBtn, offGrp, profGrp, cvGrp, nightBtn, visGrp, roomsBtn]), rooms);

  // --- per-room rows (built once per set of zones, updated every render)
  let roomRows = null, roomKey = "";
  function buildRooms(zones) {
    rooms.replaceChildren();
    roomRows = zones.map(z => {
      const nm = el("span", { class: "nm", text: z.name });
      const t = el("span", { class: "t" });
      const val = el("span", { class: "num", "aria-live": "polite" });
      const minus = el("button", { class: "step", "aria-label": `${z.name} voorkeur lager`, text: "−" });
      const plus = el("button", { class: "step", "aria-label": `${z.name} voorkeur hoger`, text: "+" });
      const note = el("span", { class: "note" });
      const setFixed = d => { const cur = roomRows.find(r => r.id === z.id).z, f = fixedOf(z.id);
        const base = f != null ? f : Math.round((cur.pattern ?? 20) * 2) / 2;
        setNum(E.zonePref(z.id), Math.min(25, Math.max(10, base + d * 0.5))); };
      minus.onclick = () => setFixed(-1); plus.onclick = () => setFixed(1);
      rooms.append(nm, t, el("span", { class: "grp" }, [minus, val, plus]), note);
      return { id: z.id, z, t, val, note, minus, plus };
    });
    rooms.append(el("p", { class: "help", text:
      "Voorkeur = de temperatuur waar MPC omheen regelt. Zonder vaste waarde volgt een ruimte het weekpatroon " +
      "(wat er vorige week op dit tijdstip gold). Een thermostaat met de hand verstellen geldt tot de volgende " +
      "wijziging in het patroon en telt niet mee voor volgende week." }));
  }
  const fixedOf = id => { const v = numVal(E.zonePref(id)); return v != null && v >= 5 ? v : null; };
  function renderRooms(zones, off, h) {
    const key = zones.map(z => z.id).join("|");
    if (key !== roomKey) { buildRooms(zones); roomKey = key; }
    zones.forEach((z, i) => {
      const r = roomRows[i]; r.z = z;
      const hasEnt = !!h.states[E.zonePref(z.id)];
      r.t.textContent = z.T != null ? `nu ${nl(z.T)} °C` : "nu –";
      const fx = hasEnt ? fixedOf(z.id) : z.fixed;   // the helper itself, not the 15-minute status sensor
      const base = fx != null ? fx : z.pattern;
      r.val.textContent = base != null ? `${nl(base)} °C` : "–";
      r.minus.disabled = r.plus.disabled = !hasEnt;
      r.note.replaceChildren();
      r.note.className = "note";
      if (z.override) {
        r.note.append(`met de hand ${nl(z.override.value)} °C tot ${hhmm(z.override.until)}`);
        const back = el("button", { text: "Terug naar voorkeur" });
        back.onclick = () => cmd({ cmd: "clear_override", zone: z.id });
        r.note.append(back);
      } else if (fx != null) {
        r.note.append("vaste voorkeur" + (off ? `, ${signed(off)} huisbreed` : ""));
        const back = el("button", { text: "Volg weekpatroon" });
        back.onclick = () => setNum(E.zonePref(z.id), 0);
        r.note.append(back);
      } else {
        r.note.classList.add("pat");
        r.note.append("weekpatroon" + (off ? `, ${signed(off)} huisbreed` : ""));
        if (!hasEnt) r.note.append(" (helper ontbreekt, zie configuration_mpc.yaml)");
      }
    });
  }

  function render() {
    const h = hass();
    if (!h) { msg.textContent = "Bediening werkt alleen binnen het Home Assistant-dashboard."; return; }
    const S = id => h.states[id];
    const stat = S(E.status), mpc = S(E.mpc), prof = S(E.profile), night = S(E.night), vis = S(E.visitors), offS = S(E.offset);
    const cvm = S(E.cv);
    const a = (stat && stat.attributes) || {};
    msg.textContent = a.uitleg || (mpc && mpc.state === "on" ? "MPC regelt de verwarming." : "Gewone regeling.");
    dot.dataset.s = a.heat_pump === "vrij" ? "on" : a.heat_pump === "geblokkeerd" ? "off" : "";
    mpcBtn.hidden = !mpc; if (mpc) mpcBtn.setAttribute("aria-checked", mpc.state === "on");
    const on = !!mpc && mpc.state === "on";
    const off = offS ? numVal(E.offset) || 0 : 0;
    offGrp.hidden = !offS || !on; offNum.textContent = signed(off);
    profGrp.hidden = !prof || !on;
    if (prof) {
      profBtns.forEach(b => b.setAttribute("aria-pressed", b.textContent === prof.state));
      const rest = (prof.attributes.options || []).filter(o => !MAIN.includes(o));
      if (more.dataset.opts !== rest.join("|")) {
        more.replaceChildren(el("option", { value: "", text: "Meer…" }),
                             ...rest.map(o => el("option", { value: o, text: o, title: HINT[o] || "" })));
        more.dataset.opts = rest.join("|");
      }
      more.value = rest.includes(prof.state) ? prof.state : "";
      more.hidden = !rest.length;
    }
    cvGrp.hidden = !cvm || !on;
    if (cvm) cvBtns.forEach(b => b.setAttribute("aria-pressed", b.textContent === cvm.state));
    nightBtn.hidden = !night || !on; if (night) nightBtn.setAttribute("aria-checked", night.state === "on");
    visGrp.hidden = !vis; if (vis) vNum.textContent = Math.round(numVal(E.visitors) || 0);
    const zones = Array.isArray(a.zones) ? a.zones : [];
    roomsBtn.hidden = !on || !zones.length;
    roomsBtn.setAttribute("aria-expanded", open && !roomsBtn.hidden);
    rooms.hidden = !open || roomsBtn.hidden;
    if (!rooms.hidden) renderRooms(zones, off, h);
  }
  render(); setInterval(render, 2000);
})();
