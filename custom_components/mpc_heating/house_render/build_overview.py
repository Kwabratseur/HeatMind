# ------------------------------------------------------------------ interactive page
HTML_TEMPLATE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>House overview (generated)</title>
<style>
:root{--bg:#14181D;--lijn:#EAF0F4;--mute:#9DB0BF;--warm:#FF8A3D;--dim:#66727D;--rand:#2A323C}
*{box-sizing:border-box}
html,body{margin:0;height:100%;background:var(--bg);color:var(--lijn);
  font-family:Verdana,'DejaVu Sans',sans-serif;overflow:hidden}
body{display:flex;flex-direction:column}
.kop{display:flex;align-items:baseline;gap:14px;padding:12px 18px 6px}
.kop h1{font-size:15px;margin:0;font-weight:600}
.kop .sub{font-size:11px;color:var(--dim)}
.kop .buiten{margin-left:auto;font-size:20px;font-weight:700}
.kop .prijs{font-size:12px;color:var(--mute)}
nav{display:flex;gap:6px;padding:6px 18px;align-items:center;flex-wrap:wrap}
nav button{font:inherit;font-size:12px;color:var(--mute);background:#1B222A;border:1px solid var(--rand);
  border-radius:14px;padding:4px 12px;cursor:pointer}
nav button[aria-pressed=true]{color:var(--bg);background:var(--lijn);border-color:var(--lijn);font-weight:600}
nav .scheiding{width:1px;height:18px;background:var(--rand);margin:0 4px}
#zone{flex:1;min-height:0;overflow:auto;display:flex;flex-direction:column;align-items:center;scroll-behavior:smooth}
#secwrap{width:100%;display:flex;justify-content:center;overflow:auto}
#sankop{width:100%;max-width:1600px;text-align:center;font-size:12px;color:var(--mute);letter-spacing:.4px;
  margin:16px 0 0;padding:12px 18px 2px;border-top:1px solid var(--rand);scroll-margin-top:8px}
#sankeywrap{width:100%;max-width:1600px;overflow:auto;padding:0 18px 50px}
#secwrap>svg{display:block;width:100%;max-width:2200px;min-width:1100px;height:auto}
#sankeywrap>svg{display:block;width:100%;min-width:1100px;height:auto}
#sankeys{width:100%;max-width:2400px;display:flex;flex-wrap:wrap;align-items:flex-start;justify-content:center}
#sankeys>.thermal{flex:3 1 1100px;min-width:0;display:flex;flex-direction:column;align-items:center}
#elsank{flex:1 1 420px;max-width:760px;padding:0 18px 50px}
#elsank.leeg{display:none}
#elsank .ekop{text-align:center;font-size:12px;color:var(--mute);letter-spacing:.4px;margin:16px 0 0;
  padding:12px 0 2px;border-top:1px solid var(--rand)}
#elsank .ekeuze{display:flex;gap:6px;justify-content:center;margin:6px 0}
#elsank .ekeuze button{font:inherit;font-size:12px;color:var(--mute);background:#1B222A;border:1px solid var(--rand);
  border-radius:14px;padding:3px 12px;cursor:pointer}
#elsank .ekeuze button[aria-pressed=true]{color:var(--bg);background:var(--lijn);border-color:var(--lijn);font-weight:600}
#elsank svg{display:block;width:100%;height:auto}
#elsank .enote{font-size:11px;color:var(--dim);text-align:center;margin-top:4px}
#coolstrip{width:100%;max-width:1600px;display:flex;flex-wrap:wrap;gap:4px 16px;align-items:center;
  font-size:11.5px;color:var(--mute);padding:8px 18px 0}
#coolstrip.leeg{display:none}
#coolstrip b{color:var(--lijn);font-weight:600}
#coolstrip .naam{color:var(--dim);letter-spacing:.4px}
#coolstrip [data-entity]{cursor:pointer}
#coolstrip .koelt b{color:#4FB3D9}
.skflow{animation:skstroom 1.15s linear infinite}
@keyframes skstroom{to{stroke-dashoffset:-25}}
#tip{position:fixed;pointer-events:none;background:#1B222A;border:1px solid var(--rand);border-radius:8px;
  padding:8px 11px;font-size:12px;line-height:1.5;display:none;z-index:5;max-width:250px;box-shadow:0 4px 14px rgba(0,0,0,.45)}
#tip b{font-size:13px}
#tip .r{display:flex;justify-content:space-between;gap:16px;color:var(--mute)}
#tip .r span:last-child{color:var(--lijn)}
.voet{text-align:center;font-size:10.5px;color:var(--dim);padding:2px 18px 8px}
.pipe.aan{animation:stroom 1.05s linear infinite}
.kabel,.pipe.aan.koud{animation:stroom 1.05s linear infinite}
@keyframes stroom{to{stroke-dashoffset:-17}}
.glow{animation:puls 2.4s ease-in-out infinite}
@keyframes puls{0%,100%{opacity:.9}50%{opacity:.45}}
.wiek{transform-origin:center;transform-box:fill-box;animation:draai 4s linear infinite}
@keyframes draai{to{transform:rotate(360deg)}}
.kamer{cursor:pointer}
.kamer:hover{stroke-width:3.5}
.lucht{stroke-dasharray:5 9;animation:stroom 1.05s linear infinite}
.verlies{stroke-dasharray:12 9;animation:stroom 1.25s linear infinite}
.klik,[data-entity]{cursor:pointer}
.klik:hover rect{stroke-width:3}
.verberg{display:none!important}
@media (max-width:700px){
  .kop{padding:10px 12px 4px;flex-wrap:wrap}
  .kop h1{font-size:17px}
  .kop .sub{display:none}
  .kop .buiten{font-size:22px}
  nav{padding:6px 12px}
  nav button{font-size:14px;padding:5px 12px}
  #sankop{font-size:13px;margin-top:10px;padding:10px 12px 2px}
  #zone{display:block;overflow:auto}
  #secwrap,#sankeywrap{overflow:visible}
  #secwrap>svg{width:100%;min-width:0;height:auto;max-height:none}
  #sankeywrap>svg{width:100%;min-width:0;height:auto;max-height:none}
  .voet{display:none}
}
</style>
</head>
<body>
<div id="ctl"></div>
<script src="huis_bediening.js?v=6" data-page="huis" data-other="regeling" data-other-label="Regeling"></script>
<div class="kop">
  <h1>House overview</h1>
  <span class="sub">from your HeatMind configuration &middot; snapshot %%TIJD%%</span>
  <span class="prijs">%%PRIJS%% &euro;/kWh</span>
</div>
<nav>
  <span class="scheiding"></span>
  <button id="knop-sankey" aria-pressed="false">Sankey</button>
%%ZOOMS%%
</nav>
<div id="zone"><div id="secwrap">%%SVG%%</div><div id="coolstrip" class="leeg"><span class="naam">MPC &middot; cooling &amp; appliances</span></div><div id="sankeys"><div class="thermal"><div id="sankop">Heat balance &middot; Sankey</div><div id="sankeywrap"></div></div><div id="elsank" class="leeg"><div class="ekop">Electricity &middot; Sankey</div><div class="ekeuze"><button data-m="now" aria-pressed="true">now</button><button data-m="today" aria-pressed="false">today</button></div><div id="elsvg"></div><div class="enote"></div></div></div></div>
<div id="tip"></div>
<div class="voet">Inside Home Assistant every value updates live every 2 seconds (rooms recolour by temperature, radiator glow follows the valve, sankey redraws from the measured heat flows); outside HA the page keeps showing the snapshot. Wall arrows are the only estimated flow (priority &times; measured &Delta;T); losses are measured. Click any pill, value or room for its details: inside Home Assistant the native popup opens (like house.html), outside HA the history page (ha_url in installation.yaml).</div>
<script>
const SNAP = %%SNAP%%;
const HA_URL = %%HAURL%%;
const SLOTD = %%SLOTD%%;
const ZONES = %%ZONES%%;
const tip = document.getElementById('tip');

// ------------------------------------------------- live values (inside Home Assistant)
function getHass() { try { const h = parent.document.querySelector('home-assistant'); return h && h.hass; } catch (e) { return null; } }
function lfmt(v, d) {
  if (v === undefined || v === null || v === 'unavailable' || v === 'unknown' || v === '') return '\u2013';
  const n = Number(v); if (isNaN(n)) return String(v);
  const a = Math.abs(n), dec = (d === undefined || d === null) ? (a >= 100 ? 0 : a >= 10 ? 1 : 2) : d;
  return n.toLocaleString('en-GB', { minimumFractionDigits: dec, maximumFractionDigits: dec });
}
function sankeyLive() {                      // rebuild bronnen/takken from the hf_* sensors
  const E = SANKEY_D.ent || {}, H = getHass(); if (!H) return;
  const num = e => { const s = H.states[e], n = s && parseFloat(s.state); return (n === null || isNaN(n)) ? null : n; };
  const v = {}; let ok = true;
  [['gh', 'Heating (radiators)'], ['ge', 'Internal electricity'], ['gs', 'Sun through windows'], ['gp', 'Persons'],
   ['win', 'Windows & doors'], ['vent', 'Ventilation'], ['roof', 'Roof'], ['floor', 'Floor / crawl space'],
   ['inf', 'Infiltration'], ['rw', 'Roof windows'], ['wal', 'Walls'], ['sto', 'storage'], ['dhw', 'Hot water']]
    .forEach(([k, n]) => { v[k] = num(E[n]); if (v[k] === null) ok = false; });
  if (!ok) return;
  // fase 3: measured cooling power (sensor.mpc_cooling attr cool_w) gets its own "Cooling" lane;
  // it is taken out of the thermal-mass residual (the balance remainder) so the sankey closes
  let sto = v.sto;
  const coolS = H.states['sensor.mpc_cooling'];
  const coolW = coolS && parseFloat((coolS.attributes || {}).cool_w);
  const coolOn = coolW !== null && !isNaN(coolW) && coolW >= 50;
  if (coolOn) sto -= coolW;
  const bronnen = [['Heating (radiators)', v.gh, '#FF8A3D'], ['Internal electricity', v.ge, '#7FB0C4'],
                   ['Sun through windows', v.gs, '#F7C948'], ['Persons', v.gp, '#C9A0DC']];
  if (sto < 0) bronnen.push(['Thermal mass (discharge)', -sto, '#8A97A3']);
  const takken = [['Windows & doors', v.win, '#E0705F'], ['Ventilation', v.vent, '#5FA8C7'],
                  ['Roof', v.roof, '#C98A5F'], ['Floor / crawl space', v.floor, '#9A8F7A'],
                  ['Infiltration', v.inf, '#7F95A8'], ['Roof windows', v.rw, '#E09A6F'], ['Walls', v.wal, '#B08898']];
  if (coolOn) takken.push(['Cooling (floor water)', coolW, '#4FB3D9']);
  if (sto > 0) takken.push(['Thermal mass (stored)', sto, '#8A97A3']);
  SANKEY_D.bronnen = bronnen.filter(b => b[1] > 0.5 || b[0] === 'Heating (radiators)');
  SANKEY_D.takken = takken.filter(t => t[1] > 0.5);
  SANKEY_D.tapwater = v.dhw; SANKEY_D.balans = { opslag: sto };
  if (window.sankeyGetekend) tekenSankey();
}
function coolStrip() {                       // MPC cooling & appliance links, live under the section
  const H = getHass(); if (!H) return;
  const box = document.getElementById('coolstrip'); if (!box) return;
  const cool = H.states['sensor.mpc_cooling'];
  if (!cool || cool.state === 'unavailable' || cool.state === 'unknown') { box.classList.add('leeg'); return; }
  const a = cool.attributes || {};
  const cv = H.states['input_select.mpc_cv_modus'];
  const lk = H.states['sensor.mpc_appliance_links'];
  const links = (lk && lk.attributes && lk.attributes.links) || [];
  const klep = Object.entries(a.kleppen || {}).filter(([, v]) => v).map(([k]) => k).join(', ');
  box.classList.remove('leeg');
  box.classList.toggle('koelt', String(cool.state).indexOf('koelt') === 0);
  let h = '<span class="naam">MPC &middot; cooling &amp; appliances</span>' +
    `<span data-entity="sensor.mpc_cooling"><b>${cool.state}</b>${a.modus_bron ? ' (' + a.modus_bron + ')' : ''}</span>`;
  if (a.season) h += `<span data-entity="sensor.mpc_cooling">season ${a.season}</span>`;
  if (a.dauwpunt != null) h += `<span data-entity="sensor.mpc_cooling">dew point ${lfmt(a.dauwpunt, 1)} &deg;C</span>`;
  if (a.supply_target != null) h += `<span data-entity="sensor.mpc_cooling">supply target ${lfmt(a.supply_target, 1)} &deg;C</span>`;
  if (klep) h += `<span data-entity="sensor.mpc_cooling">valves ${klep}</span>`;
  if (a.wissels_vandaag != null) h += `<span data-entity="sensor.mpc_cooling">${a.wissels_vandaag} mode switches today</span>`;
  if (cv) h += `<span data-entity="input_select.mpc_cv_modus">CV ${cv.state}</span>`;
  if (lk) h += `<span data-entity="sensor.mpc_appliance_links"><b>${links.length}</b> appliance link${links.length === 1 ? '' : 's'}: ` +
    (links.length ? links.map(l => `${l.appliance} ${l.dir === 'koel' ? '&#9660;' : '&#9650;'}${l.kind === 'power' && l.w != null ? ' ' + Math.round(l.w) + ' W' : ''}${l.on ? '' : ' (off)'}`).join(', ') : 'none yet (learning)') + '</span>';
  box.innerHTML = h;
}
function liveUpdate() {
  const hass = getHass(); if (!hass) return;
  const st = id => hass.states[id];
  SLOTD.forEach((S, i) => {
    const el = document.querySelector('[data-slot="' + i + '"]'); if (!el) return;
    const t = el.tagName === 'text' ? el : el.querySelector('text'); if (!t) return;
    let txt;
    if (S.m) {                                  // composed slot (e.g. "2601 W \u00b7 51 Hz")
      const parts = S.m.map(([e, d, u]) => { const s = st(e);
        return (s && s.state !== 'unavailable' && s.state !== 'unknown') ? lfmt(s.state, d) + u : null; });
      if (parts.some(p => p === null)) return;
      txt = parts.join(S.sep || ' \u00b7 ');
    } else {
      const s = st(S.e); if (!s) return;
      const v = S.a ? s.attributes[S.a] : s.state;
      if (v === undefined || v === null || v === 'unavailable' || v === 'unknown') return;
      txt = (S.p || '') + lfmt(Number(v) * (S.k || 1), S.d) + (S.u || '') + (S.s || '');
    }
    t.textContent = txt;
    if (el.tagName !== 'text') {                // pill: resize the background to the new text
      const r = el.querySelector('rect'); if (r) { const bb = t.getBBox();
        r.setAttribute('x', bb.x - 8); r.setAttribute('width', bb.width + 16); }
    }
  });
  const wk = t => { const f = Math.max(0, Math.min(1, (t - 18) / 7));
    return 'rgb(' + Math.round(43 + f * 52) + ',' + Math.round(58 + f * 12) + ',' + Math.round(74 - f * 26) + ')'; };
  document.querySelectorAll('rect.kamer').forEach(r => {
    const z = ZONES[r.dataset.zone]; if (!z || !z.t || !st(z.t)) return;
    const n = parseFloat(st(z.t).state); if (isNaN(n)) return;
    r.setAttribute('fill', wk(n));
  });
  document.querySelectorAll('[data-rad]').forEach(c => {
    const s = st(c.dataset.rad);
    const act = s && s.attributes ? s.attributes.hvac_action : undefined;
    const on = s && (act !== undefined && act !== null ? act === 'heating' : s.state === 'on');
    c.style.display = on ? '' : 'none';
  });
  coolStrip();
  sankeyLive();
}
setInterval(liveUpdate, 2000);
// config-flow sync: inside HA the rooms/floors/entities come from the HeatMind integration
// (sensor.mpc_heating_status attr layout, fed by its config flow). Room rects are matched by
// slug(name); their click target and temperature source are repointed to the configured entity.
function slugNl(s) { return String(s || '').toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_+|_+$/g, '') || 'room'; }
function syncLayout() {
  const H = getHass(); if (!H) return;
  const a = (H.states['sensor.mpc_heating_status'] || {}).attributes || {};
  const layout = a.layout || []; if (!layout.length) return;
  const bySlug = {}; for (const r of layout) bySlug[slugNl(r.name)] = r;
  document.querySelectorAll('rect.kamer').forEach(r => {
    const room = bySlug[slugNl(r.dataset.zone)] || bySlug[slugNl(r.dataset.naam)];
    if (!room) return;
    if (room.entity) r.dataset.entity = room.entity;
    if (room.name) r.dataset.naam = room.name;
    const z = ZONES[r.dataset.zone]; if (z && room.entity) z.t = room.entity;
  });
}
syncLayout();
// clicking a pill (or room): inside HA the native more-info popup (as in house.html);
// outside HA it opens the entity history in a new tab (ha_url from installation.yaml)
function haRoot() {
  try { return parent.document.querySelector('home-assistant'); } catch (e) { return null; }
}
function openMoreInfo(ent) {
  const root = haRoot();
  if (!root) return false;                    // not embedded in HA: no native popup
  root.dispatchEvent(new CustomEvent('hass-more-info', { detail: { entityId: ent },
                                                         bubbles: true, composed: true }));
  return true;
}
let sleepKlik = false;   // true als er net gesleept/ingezoomd is: klik dan niets open
document.addEventListener('click', e => {
  if (sleepKlik) { sleepKlik = false; return; }   // na een sleep geen popup
  const p = e.target.closest ? e.target.closest('[data-entity]') : null;
  if (!p || !p.dataset.entity) return;
  if (openMoreInfo(p.dataset.entity)) return;      // in HA: native popup, no external link
  const base = HA_URL || (/^https?:$/.test(location.protocol) ? location.origin : '');
  if (base) window.open(base + '/history?entity_id=' + encodeURIComponent(p.dataset.entity), '_blank');
});
document.querySelectorAll('.kamer').forEach(r => {
  r.addEventListener('mousemove', e => {
    const z = r.dataset.zone, naam = r.dataset.naam;
    const T = SNAP.T[z], SP = SNAP.sp[z], RH = SNAP.rh[z], CO2 = SNAP.co2[z],
          RAD = SNAP.rad[z], Q = SNAP.hf_loss ? SNAP.hf_loss[z] : null;
    let rij = (v, l, s) => `<div class="r"><span>${l}</span><span>${v === null || v === undefined ? '\u2013' : v}${s || ''}</span></div>`;
    tip.innerHTML = `<b>${naam}</b>` + rij(T === undefined ? null : T.toFixed(1), 'temperature', ' \u00b0C')
      + rij(SP === undefined ? null : SP.toFixed(1), 'setpoint', ' \u00b0C')
      + rij(RH === undefined ? null : RH.toFixed(0), 'humidity', ' %RH')
      + rij(CO2 || null, 'CO\u2082', ' ppm')
      + rij(RAD === undefined ? null : (RAD ? 'heat demand' : 'off'), 'radiator')
      + rij(Q || null, 'loss (hf)', ' W');
    tip.style.display = 'block';
    tip.style.left = Math.min(e.clientX + 16, innerWidth - 270) + 'px';
    tip.style.top = (e.clientY + 14) + 'px';
  });
  r.addEventListener('mouseleave', () => tip.style.display = 'none');
});
// zoom buttons for the section view (on phones the overview fits the width,
// so starting at the full overview works there too)
const svgEl = document.querySelector('#section');
const zoneEl = document.getElementById('zone'), tS = document.getElementById('knop-sankey');
const scrollZone = top => {   // #zone is de enige scrollcontainer (body is overflow:hidden)
  try { zoneEl.scrollTo({ top: top, behavior: 'smooth' }); } catch (e) { zoneEl.scrollTop = top; }
};
// dezelfde interactie als house.html: slepen pannen, wiel of knijpen zoomen
let view = (svgEl.getAttribute('viewBox') || '0 0 1600 1500').split(' ').map(Number);        // x, y, w, h van de viewBox van de doorsnede
const applyView = () => svgEl.setAttribute('viewBox', view.map(v => v.toFixed(1)).join(' '));
const knoppenUit = () => { document.querySelectorAll('.zoom').forEach(x => x.setAttribute('aria-pressed', false)); };
document.querySelectorAll('.zoom').forEach(b => b.addEventListener('click', () => {
  document.querySelectorAll('.zoom').forEach(x => x.setAttribute('aria-pressed', x === b));
  tS.setAttribute('aria-pressed', false);
  view = b.dataset.vb.split(' ').map(Number); applyView();
  scrollZone(0);
  document.getElementById('secwrap').scrollIntoView({ behavior: 'smooth', block: 'start' });
}));
// drag to pan, wheel or pinch to zoom (same clamps as house.html: 250..1600 wide)
const pts = new Map(); let pinch0 = null, gestapt = 0;
const toUnits = dx => dx * view[2] / svgEl.clientWidth;
function zoomIn(f, cx, cy) {           // cx, cy: 0..1 position on screen
  const [x, y, w, h] = view, nw = Math.min(+svgEl.viewBox.baseVal.width || 1600, Math.max(250, w * f)), nh = nw * h / w;
  view = [x + (w - nw) * cx, y + (h - nh) * cy, nw, nh]; applyView();
}
svgEl.addEventListener('pointerdown', e => { pts.set(e.pointerId, [e.clientX, e.clientY]); gestapt = 0; });
svgEl.addEventListener('pointermove', e => {
  if (!pts.has(e.pointerId)) return;
  const [px0, py0] = pts.get(e.pointerId); pts.set(e.pointerId, [e.clientX, e.clientY]);
  gestapt += Math.abs(e.clientX - px0) + Math.abs(e.clientY - py0);
  if (gestapt > 6) { sleepKlik = true; knoppenUit(); tS.setAttribute('aria-pressed', false); }
  if (pts.size === 1) { view[0] -= toUnits(e.clientX - px0); view[1] -= toUnits(e.clientY - py0); applyView(); }
  else if (pts.size === 2) {
    const [a, b] = [...pts.values()], d = Math.hypot(a[0] - b[0], a[1] - b[1]);
    if (pinch0) { const r = svgEl.getBoundingClientRect();
      zoomIn(pinch0 / d, ((a[0] + b[0]) / 2 - r.left) / r.width, ((a[1] + b[1]) / 2 - r.top) / r.height); }
    pinch0 = d;
  }
});
['pointerup', 'pointercancel', 'pointerleave'].forEach(t => svgEl.addEventListener(t, e => { pts.delete(e.pointerId); pinch0 = null; }));
svgEl.addEventListener('wheel', e => { e.preventDefault(); const r = svgEl.getBoundingClientRect();
  zoomIn(e.deltaY > 0 ? 1.12 : 1 / 1.12, (e.clientX - r.left) / r.width, (e.clientY - r.top) / r.height); }, { passive: false });
svgEl.style.touchAction = 'none';
applyView();
// sankey staat onder de doorsnede: knop scrollt naar de kopregel boven de sankey
tS.addEventListener('click', () => {
  document.querySelectorAll('.zoom').forEach(x => x.setAttribute('aria-pressed', false));
  tS.setAttribute('aria-pressed', true);
  const kop = document.getElementById('sankop');
  const top = kop.getBoundingClientRect().top - zoneEl.getBoundingClientRect().top + zoneEl.scrollTop - 8;
  scrollZone(top);
  kop.scrollIntoView({ behavior: 'smooth', block: 'start' });   // fallback als #zone zelf niet kan scrollen
});

// ------------------------------------------------- sankey (from the same snapshot)
const SANKEY_D = %%SANKEY%%;

function tekenSankey() {
  window.sankeyGetekend = true;
  const D = SANKEY_D;
  const wrap = document.getElementById('sankeywrap');
  wrap.innerHTML = '';
  const NS = 'http://www.w3.org/2000/svg';
  const svg = document.createElementNS(NS, 'svg');
  svg.id = 'sankeysvg';
  const el = (t, a, txt) => { const e = document.createElementNS(NS, t);
    for (const k in a) e.setAttribute(k, a[k]); if (txt !== undefined) e.textContent = txt;
    svg.appendChild(e); return e; };
  const mk = (t, a, parent) => { const e = document.createElementNS(NS, t);
    for (const k in a) e.setAttribute(k, a[k]); parent.appendChild(e); return e; };
  const vert = matchMedia('(max-width:700px)').matches;
  // defs: arrowhead + one gradient per colour
  const defs = el('defs', {});
  const marker = mk('marker', {id: 'skpijl', viewBox: '0 0 10 10', refX: '8', refY: '5',
    markerWidth: '6', markerHeight: '6', orient: 'auto-start-reverse'}, defs);
  mk('path', {d: 'M0 0 L10 5 L0 10 z', fill: 'context-stroke'}, marker);
  const grID = new Map();
  const gradient = (kleur) => {
    if (grID.has(kleur)) return grID.get(kleur);
    const id = 'skg' + grID.size;
    const g = mk('linearGradient', {id, x1: '0', y1: '0', x2: vert ? '0' : '1', y2: vert ? '1' : '0'}, defs);
    mk('stop', {offset: '0', 'stop-color': kleur, 'stop-opacity': '.6'}, g);
    mk('stop', {offset: '1', 'stop-color': kleur, 'stop-opacity': '.28'}, g);
    grID.set(kleur, id);
    return id;
  };
  const sorteer = (lijst, massaEerst) => lijst.slice().sort((a, b) =>
    ((a[0].startsWith('Thermal') ? (massaEerst ? -1 : 1) : 0) - (b[0].startsWith('Thermal') ? (massaEerst ? -1 : 1) : 0)) || b[1] - a[1]);
  const bronnen = sorteer(D.bronnen, true);
  const takken = sorteer(D.takken, false);
  const totBron = Math.max(bronnen.reduce((a, p) => a + p[1], 0), 1);
  const totTak = Math.max(takken.reduce((a, p) => a + p[1], 0), 1);
  const tot = Math.max(totBron, totTak);
  const NAAM = {'font-size': 17, 'font-weight': 600, fill: '#EAF0F4'};
  const WAARDE = {'font-size': 14, fill: '#9DB0BF'};

  // ribbon: gradient fill + dotted line animating the flow direction
  const lintH = (x1, y1, h1, x2, y2, h2, k) => {
    const m = (x1 + x2) / 2;
    el('path', {d: `M${x1} ${y1} C${m} ${y1} ${m} ${y2} ${x2} ${y2} L${x2} ${y2 + h2} C${m} ${y2 + h2} ${m} ${y1 + h1} ${x1} ${y1 + h1} Z`,
     fill: `url(#${gradient(k)})`, stroke: k, 'stroke-opacity': '.35', 'stroke-width': '1'});
    el('path', {d: `M${x1} ${y1 + h1 / 2} C${m} ${y1 + h1 / 2} ${m} ${y2 + h2 / 2} ${x2} ${y2 + h2 / 2}`,
     fill: 'none', stroke: k, 'stroke-width': '2.4', 'stroke-dasharray': '3 22',
     class: 'skflow', opacity: '.95', 'marker-end': 'url(#skpijl)'});
  };

  if (!vert) {
    // ---------------- horizontal (desktop) ----------------
    const BX = 300, BW = 12, HX = 810, HW = 16, TX = 1230;
    const Y0 = 104, MAXH = 460, sch = MAXH / tot;
    let y = Y0;
    const bp = bronnen.map(([n, q, k]) => { const h = Math.max(7, q * sch), p = {y, h, n, q, k}; y += h + 24; return p; });
    let yt = Y0;
    const tp = takken.map(([n, q, k]) => { const h = Math.max(7, q * sch), p = {y: yt, h, n, q, k}; yt += h + 16; return p; });
    const hHuis = Math.max(20, Math.min(totBron, totTak) * sch);
    let acc = Y0;
    for (const p of bp) {
      el('rect', {x: BX, y: p.y, width: BW, height: p.h, rx: 4, fill: p.k, opacity: '.9'});
      lintH(BX + BW, p.y, p.h, HX, acc, p.h, p.k);
      el('text', {x: BX - 12, y: p.y + p.h / 2 + 5, 'text-anchor': 'end', ...NAAM}).textContent = p.n;
      el('text', {x: BX - 12, y: p.y + p.h / 2 + 23, 'text-anchor': 'end', ...WAARDE}).textContent = Math.round(p.q) + ' W';
      acc += p.h;
    }
    el('rect', {x: HX, y: Y0, width: HW, height: hHuis, rx: 6, fill: '#FF8A3D', opacity: '.95'});
    el('text', {x: HX + HW / 2, y: Y0 - 22, 'text-anchor': 'middle', ...NAAM}).textContent = 'House';
    el('text', {x: HX + HW / 2, y: Y0 + hHuis + 26, 'text-anchor': 'middle', ...WAARDE}).textContent = Math.round(Math.min(totBron, totTak)) + ' W';
    acc = Y0;
    for (const p of tp) {
      el('rect', {x: TX, y: p.y, width: BW, height: p.h, rx: 4, fill: p.k, opacity: '.9'});
      lintH(HX + HW, acc, p.h, TX, p.y, p.h, p.k);
      el('text', {x: TX + BW + 14, y: p.y + p.h / 2 + 5, ...NAAM}).textContent = p.n;
      el('text', {x: TX + BW + 14, y: p.y + p.h / 2 + 23, ...WAARDE}).textContent = Math.round(p.q) + ' W';
      acc += p.h;
    }
    // hot water: separate lane below the balance
    const yT = Math.max(y, yt) + 56;
    let totH = Math.max(y, yt) + 46;
    if (D.tapwater > 100) {
      const th = Math.min(90, D.tapwater * sch);
      el('rect', {x: BX, y: yT, width: BW, height: th, rx: 4, fill: '#7FB0C4', opacity: '.9'});
      lintH(BX + BW, yT, th, TX, yT, th, '#7FB0C4');
      el('text', {x: BX - 12, y: yT + th / 2 + 5, 'text-anchor': 'end', ...NAAM}).textContent = 'Heat pump';
      el('text', {x: BX - 12, y: yT + th / 2 + 23, 'text-anchor': 'end', ...WAARDE}).textContent = 'DHW mode';
      el('rect', {x: TX, y: yT, width: BW, height: th, rx: 4, fill: '#7FB0C4', opacity: '.9'});
      el('text', {x: TX + BW + 14, y: yT + th / 2 + 5, ...NAAM}).textContent = 'Hot water';
      el('text', {x: TX + BW + 14, y: yT + th / 2 + 23, ...WAARDE}).textContent =
        Math.round(D.tapwater) + ' W' + (D.tapwater * sch > 90 ? '  (own scale)' : '');
      totH = yT + th + 56;
    }
    svg.setAttribute('viewBox', '0 0 1600 ' + Math.round(totH));
    el('text', {x: 40, y: 46, 'font-size': 13.5, fill: '#66727D'}).textContent =
      `Thermal sankey ${D.tijd} \u00b7 categories as in heat_flows.py \u00b7 thermal mass is the balance residual (${Math.round(D.balans.opslag)} W ${D.balans.opslag < 0 ? 'discharging' : 'storing'})`;
    if (D.cv && D.cv.hp_out !== null && D.cv.hp_out !== undefined && D.cv.buffer !== null && D.cv.buffer !== undefined)
      el('text', {x: 40, y: 66, 'font-size': 13.5, fill: '#9DB0BF'}).textContent =
        `Heat pump ${Math.round(D.cv.hp_out)} W \u00b7 radiators ${Math.round(D.cv.hp_out - D.cv.buffer)} W \u00b7 ` +
        (D.cv.buffer >= 0 ? `into the CV water / buffer ${Math.round(D.cv.buffer)} W` : `from the CV water / buffer ${Math.round(-D.cv.buffer)} W`);
  } else {
    // ---------------- vertical (mobile): rijen links, linten door een eigen baan rechts ----------------
    // Balken en labels staan links; elk lint loopt van de balkkop door de corridor
    // (x 414..462) naar zijn slot op de band. Zo kruisen linten nooit meer balken of
    // tekst (het oude diagonale patroon liep door de rijen heen en oogde vaag).
    const X0v = 192, MAXW = 220, BAR = 14, PITCH = 44, sw = MAXW / tot;
    const baan = (i, n) => 414 + (i + 0.5) * (48 / Math.max(1, n));   // corridor-baan per lint
    let y = 92;
    const bp = bronnen.map(([n, q, k]) => { const w = Math.max(8, q * sw), p = {y, w, n, q, k}; y += PITCH; return p; });
    const yBand = y + 52;
    let y2 = yBand + 108;
    const tp = takken.map(([n, q, k]) => { const w = Math.max(8, q * sw), p = {y: y2, w, n, q, k}; y2 += PITCH; return p; });
    const rij = (p) => {
      el('rect', {x: X0v, y: p.y, width: p.w, height: BAR, rx: 4, fill: p.k, opacity: '.9'});
      el('text', {x: X0v - 12, y: p.y + 11, 'text-anchor': 'end', 'font-size': 13.5, 'font-weight': 600, fill: '#EAF0F4'}).textContent = p.n;
      el('text', {x: X0v - 12, y: p.y + 26, 'text-anchor': 'end', 'font-size': 12, fill: '#9DB0BF'}).textContent = Math.round(p.q) + ' W';
    };
    let acc = 0;
    bp.forEach((p, i) => {
      const xb = X0v + acc * sw, sx = xb + p.w / 2, c = baan(i, bp.length);
      el('path', {d: `M${X0v + p.w} ${p.y} C${c + 7} ${p.y} ${c + 7} ${yBand} ${sx + 7} ${yBand} L${sx - 7} ${yBand} C${c - 7} ${yBand} ${c - 7} ${p.y + BAR} ${X0v + p.w} ${p.y + BAR} Z`,
       fill: `url(#${gradient(p.k)})`, stroke: p.k, 'stroke-opacity': '.35', 'stroke-width': '1'});
      el('path', {d: `M${X0v + p.w} ${p.y + BAR / 2} C${c} ${p.y + BAR / 2} ${c} ${yBand - 24} ${sx} ${yBand}`,
       fill: 'none', stroke: p.k, 'stroke-width': '2.2', 'stroke-dasharray': '3 22', class: 'skflow', opacity: '.95', 'marker-end': 'url(#skpijl)'});
      rij(p);
      acc += p.q;
    });
    el('rect', {x: X0v, y: yBand, width: MAXW, height: BAR, rx: 4, fill: '#FF8A3D', opacity: '.95'});
    el('text', {x: X0v - 12, y: yBand + 11, 'text-anchor': 'end', 'font-size': 13.5, 'font-weight': 600, fill: '#EAF0F4'}).textContent =
      'House \\u00b7 ' + Math.round(Math.min(totBron, totTak)) + ' W';
    acc = 0;
    tp.forEach((p, i) => {
      const xb = X0v + acc * sw, sx = xb + p.w / 2, c = baan(i, tp.length);
      el('path', {d: `M${X0v + p.w} ${p.y} C${c + 7} ${p.y} ${c + 7} ${yBand + BAR} ${sx + 7} ${yBand + BAR} L${sx - 7} ${yBand + BAR} C${c - 7} ${yBand + BAR} ${c - 7} ${p.y + BAR} ${X0v + p.w} ${p.y + BAR} Z`,
       fill: `url(#${gradient(p.k)})`, stroke: p.k, 'stroke-opacity': '.35', 'stroke-width': '1'});
      el('path', {d: `M${sx} ${yBand + BAR} C${c} ${yBand + BAR + 24} ${c} ${p.y + BAR / 2} ${X0v + p.w} ${p.y + BAR / 2}`,
       fill: 'none', stroke: p.k, 'stroke-width': '2.2', 'stroke-dasharray': '3 22', class: 'skflow', opacity: '.95', 'marker-end': 'url(#skpijl)'});
      rij(p);
      acc += p.q;
    });
    let totH = y2 + 26;
    if (D.tapwater > 100) {
      const yTv = y2 + 46, tw = Math.min(MAXW, D.tapwater * sw);
      el('rect', {x: X0v, y: yTv, width: tw, height: BAR, rx: 4, fill: '#7FB0C4', opacity: '.9'});
      el('text', {x: X0v - 12, y: yTv + 11, 'text-anchor': 'end', 'font-size': 13.5, 'font-weight': 600, fill: '#EAF0F4'}).textContent = 'Hot water';
      el('text', {x: X0v - 12, y: yTv + 26, 'text-anchor': 'end', 'font-size': 12, fill: '#9DB0BF'}).textContent =
        Math.round(D.tapwater) + ' W' + (D.tapwater * sw > MAXW ? ' (own scale)' : '');
      totH = yTv + BAR + 30;
    }
    svg.setAttribute('viewBox', '0 0 472 ' + Math.round(totH));
    el('text', {x: 20, y: 46, 'font-size': 12.5, fill: '#66727D'}).textContent =
      `Thermal sankey ${D.tijd} \\u00b7 categories as in heat_flows.py \\u00b7 thermal mass = residual (${Math.round(D.balans.opslag)} W)`;
  }
  wrap.appendChild(svg);
}
// redraw when the window rotates/resizes (horizontal <-> vertical)
let resizeTimer;
addEventListener('resize', () => {
  clearTimeout(resizeTimer);
  resizeTimer = setTimeout(() => {
    tekenSankey();
  }, 220);
});
tekenSankey();   // de sankey staat altijd onder de doorsnede

// ------------------------------------------------- electricity Sankey (HeatMind energy flows)
// sources (grid, solar, battery) to uses (rest of the house, heat pump, car, battery, export); live.json
// carries the flows of the last minute, mpc.json/the status sensor the 15-min cycle as a fallback.
const EL_SRC = { grid: 'Grid', solar: 'Solar', battery: 'Battery' };
const EL_USE = { rest: 'House (rest)', heat_pump: 'Heat pump', car: 'Car', battery: 'Battery charging', export: 'Export' };
const EL_COL = { grid: '#8A97A3', solar: '#F7C948', battery: '#43A047', rest: '#C9A0DC', heat_pump: '#FF8A3D', car: '#5B8DEF', export: '#4FB3D9' };
let EL = null, elMode = 'now';
function elSvg(links, unit) {
  const L = Object.entries(links || {}).map(([k, v]) => { const [a, b] = k.split('>'); return { a, b, v: +v || 0 }; })
    .filter(l => l.v > 0 && EL_SRC[l.a] && EL_USE[l.b]);
  let tot = L.reduce((s, l) => s + l.v, 0);
  if (!(tot > 0)) return '';
  const sv = {}, uv = {};
  L.forEach(l => { sv[l.a] = (sv[l.a] || 0) + l.v; uv[l.b] = (uv[l.b] || 0) + l.v; });
  const S = Object.keys(EL_SRC).filter(k => sv[k] > tot * 0.01), U = Object.keys(EL_USE).filter(k => uv[k] > tot * 0.01);
  const LL = L.filter(l => S.includes(l.a) && U.includes(l.b));
  tot = LL.reduce((s, l) => s + l.v, 0);
  const W = 640, H = 300, nw = 12, lab = 130, gap = 14;
  const k = (H - 4 - gap * (Math.max(S.length, U.length) - 1)) / tot;
  const sum = (keys, side) => { const o = {}; keys.forEach(x => o[x] = LL.filter(l => l[side] === x).reduce((s, l) => s + l.v, 0)); return o; };
  const vs = sum(S, 'a'), vu = sum(U, 'b');
  const place = (keys, vals) => { const p = {}; let y = 2; keys.forEach(x => { p[x] = { y, h: vals[x] * k, off: 0 }; y += vals[x] * k + gap; }); return p; };
  const ps = place(S, vs), pu = place(U, vu);
  const x0 = lab, x1 = W - lab, xm = (x0 + nw + x1) / 2;
  const fmt = v => lfmt(v, unit === 'kWh' || v < 10 ? 1 : 0) + ' ' + unit;
  let g = '';
  S.forEach(a => U.forEach(b => {
    const l = LL.find(q => q.a === a && q.b === b); if (!l) return;
    const t = l.v * k, ya = ps[a].y + ps[a].off, yb = pu[b].y + pu[b].off;
    ps[a].off += t; pu[b].off += t;
    g += `<path d="M${x0 + nw},${ya} C${xm},${ya} ${xm},${yb} ${x1},${yb} L${x1},${yb + t} C${xm},${yb + t} ${xm},${ya + t} ${x0 + nw},${ya + t} Z" fill="${EL_COL[a]}" opacity=".4"><title>${EL_SRC[a]} \u2192 ${EL_USE[b]}: ${fmt(l.v)}</title></path>`;
  }));
  S.forEach(a => { const p = ps[a];
    g += `<rect x="${x0}" y="${p.y}" width="${nw}" height="${Math.max(1, p.h)}" fill="${EL_COL[a]}"/>` +
      `<text x="${x0 - 8}" y="${p.y + p.h / 2 - 2}" font-size="14" text-anchor="end" fill="#E6EDF3">${EL_SRC[a]}<tspan x="${x0 - 8}" dy="16" fill="#8B98A5">${fmt(vs[a])}</tspan></text>`; });
  U.forEach(b => { const p = pu[b];
    g += `<rect x="${x1}" y="${p.y}" width="${nw}" height="${Math.max(1, p.h)}" fill="${EL_COL[b]}"/>` +
      `<text x="${x1 + nw + 8}" y="${p.y + p.h / 2 - 2}" font-size="14" fill="#E6EDF3">${EL_USE[b]}<tspan x="${x1 + nw + 8}" dy="16" fill="#8B98A5">${fmt(vu[b])}</tspan></text>`; });
  return `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Electricity Sankey">${g}</svg>`;
}
function elDraw() {
  const box = document.getElementById('elsank');
  if (!EL) return;
  const links = elMode === 'today' ? ((EL.today || {}).kwh || {})
    : Object.fromEntries(Object.entries(EL.now || {}).map(([k, v]) => [k, v / 1000]));
  const svg = elSvg(links, elMode === 'today' ? 'kWh' : 'kW');
  box.classList.toggle('leeg', !svg && elMode === 'now');
  document.getElementById('elsvg').innerHTML = svg || '<div class="enote">Nothing measured yet today.</div>';
  const t = EL.t ? new Date(EL.t * 1000) : null;
  box.querySelector('.enote:last-child').textContent = (t ? 'measured ' + t.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) + ' \u00b7 ' : '') +
    'each source feeds every use in proportion (the meter only sees the net balance)';
}
document.querySelectorAll('#elsank .ekeuze button').forEach(b => b.addEventListener('click', () => {
  elMode = b.dataset.m;
  document.querySelectorAll('#elsank .ekeuze button').forEach(x => x.setAttribute('aria-pressed', String(x === b)));
  elDraw();
}));
async function elLoad() {
  for (const c of ['/local/house/live.json', 'live.json']) {
    try {
      const r = await fetch(c + '?t=' + Date.now(), { cache: 'no-store' });
      if (!r.ok) continue;
      const j = await r.json();
      if (j && j.energy && j.energy.now) { EL = j.energy; elDraw(); return; }
    } catch (e) { /* next */ }
  }
  const H = getHass(), st = H && H.states['sensor.mpc_heating_status'];
  const e = st && ((st.attributes || {}).plan || {}).energy;
  if (e && e.now) { EL = e; elDraw(); }
}
elLoad();
setInterval(elLoad, 15000);

// In Home Assistant de kaarthoogte zelf bepalen (als iframe_fit.js bij house.html): de kaart is
// nooit hoger dan het zichtbare scherm, dus #zone scrolt zelf en de Sankey-knop werkt altijd.
// Buiten HA (browser, canvas) doet dit niets. aspect_ratio in de view is dan alleen de beginhoogte.
(function pasKaartHoogte() {
  function fit() {
    let f; try { f = window.frameElement; } catch (e) { return; }
    if (!f) return;
    let pdoc; try { pdoc = parent.document; } catch (e) { return; }
    if (!pdoc.querySelector('home-assistant')) return;   // alleen in Home Assistant
    const bars = [...document.querySelectorAll('#ctl,.kop,nav')]
      .reduce((som, e) => som + e.getBoundingClientRect().height, 0) + 16;
    const telefoon = parent.innerWidth < 768;
    const ratio = telefoon ? 2.4 : 1.5;   // doorsnede (1500/1600) + sankey (893/1600) + tussenruimte
    const top = Math.min(Math.max(56, f.getBoundingClientRect().top), 120);
    const avail = parent.innerHeight - top - 16;
    let h;
    if (telefoon) {
      h = Math.round(Math.max(bars + 200, Math.min(bars + f.clientWidth * ratio, avail)));
    } else {
      h = Math.round(Math.max(f.clientWidth * 0.4, Math.min(bars + f.clientWidth * ratio, avail)));
    }
    const root = f.parentElement;          // de kaart-wrapper met de aspect-ratio padding
    if (root) { root.style.paddingTop = '0'; root.style.height = h + 'px'; }
    f.style.height = h + 'px';
  }
  const soon = () => requestAnimationFrame(fit);
  addEventListener('resize', soon);
  try { parent.addEventListener('resize', soon); } catch (e) {}
  if (window.ResizeObserver) new ResizeObserver(soon).observe(document.body);
  setInterval(soon, 2000);
  addEventListener('load', soon);
  fit();
})();

</script>
</body>
</html>
"""


_DEFAULT_ZOOMS = [("Overview", "0 0 1600 1500"), ("Info", "14 58 356 340"), ("Attic", "300 340 1060 330"),
                  ("Upper floor", "300 540 1060 510"), ("Ground floor", "300 800 1060 500")]


def build_html(svg, snap, sankey, ha_url="", slots=None, zones=None, zooms=None):
    btns = "\n  ".join(f'<button class="zoom" data-vb="{vb}" aria-pressed="{"true" if i == 0 else "false"}">{lab}</button>'
                       for i, (lab, vb) in enumerate(zooms or _DEFAULT_ZOOMS))
    html = (HTML_TEMPLATE
            .replace("%%ZOOMS%%", btns)
            .replace("%%TIJD%%", snap.get("tijd", ""))
            .replace("%%PRIJS%%", f"{snap.get('prijs', 0):.3f}")
            .replace("%%BUITEN%%", f"{snap.get('T', {}).get('buiten', 0):.1f}")
            .replace("%%SVG%%", svg)
            .replace("%%SNAP%%", json.dumps(snap, ensure_ascii=False))
            .replace("%%SANKEY%%", json.dumps(sankey, ensure_ascii=False))
            .replace("%%HAURL%%", json.dumps(ha_url, ensure_ascii=False))
            .replace("%%SLOTD%%", json.dumps(slots or [], ensure_ascii=False))
            .replace("%%ZONES%%", json.dumps(zones or {}, ensure_ascii=False)))
    return html


import json
import os
import sys

from .house_render import mini_yaml
from .house_render_v2 import doorsnede, sankey_data, SLOTS, ZONES


def main(argv):
    """Usage: build_overview.py [house.yaml] [installation.yaml] [snapshot.json] [out.html]

    Defaults: huis.yaml, installatie.yaml, snapshot.json, house_overview.html.
    Also writes the bare section SVG next to the HTML (house_section.svg)."""
    huis_pad = argv[1] if len(argv) > 1 else "huis.yaml"
    inst_pad = argv[2] if len(argv) > 2 else "installatie.yaml"
    snap_pad = argv[3] if len(argv) > 3 else "snapshot.json"
    uit_pad = argv[4] if len(argv) > 4 else "house_overview.html"
    huis = mini_yaml(open(huis_pad, encoding="utf-8").read())
    inst = mini_yaml(open(inst_pad, encoding="utf-8").read())
    snap = json.loads(open(snap_pad, encoding="utf-8").read())
    svg = doorsnede(huis, inst, snap)
    svg_pad = os.path.join(os.path.dirname(uit_pad) or ".", "house_section.svg")
    open(svg_pad, "w", encoding="utf-8").write(svg)
    html = build_html(svg, snap, sankey_data(snap), inst.get("ha_url", ""), SLOTS, ZONES)
    open(uit_pad, "w", encoding="utf-8").write(html)
    print(f"SVG {len(svg)} bytes -> {svg_pad}; HTML {len(html)} bytes -> {uit_pad}")


if __name__ == "__main__":
    main(sys.argv)
