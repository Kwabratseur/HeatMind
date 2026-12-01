"""Explanatory chapters of the documentation (Dutch). Each chapter is a function ctx -> HTML.

ctx provides: svg(name), esc(text), dict_reference(path, varname), ROOT, published(), coverage."""
import ast
import os

MODULE_ORDER = ["mpc_engine.py", "mpc_core.py", "mpc_actuators.py", "mpc_trust.py", "mpc_learn.py",
                "mpc_outlook.py", "mpc_price.py", "mpc_health.py", "heat_flows.py", "house_discovery.py"]


def _literal(path, name):
    """Value of a module-level literal assignment (e.g. PROFILES)."""
    tree = ast.parse(open(path, encoding="utf-8").read())
    for n in tree.body:
        if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == name for t in n.targets):
            return ast.literal_eval(n.value)
    return None


def _table(head, rows, cls=""):
    """HTML table from a header list and rows of already-escaped cells."""
    return (f'<div class="tblwrap"><table class="{cls}"><tr>' + "".join(f"<th>{h}</th>" for h in head) + "</tr>" +
            "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows) + "</table></div>")


def ch_overview(c):
    doc, tot = c["coverage"]
    return f"""
<p class="lead">Een modelvoorspellende regeling (MPC) voor de verwarming, ventilatie en zonwering van een woning,
als AppDaemon-app naast Home Assistant. Een RC-netwerk van het huis voorspelt elk kwartier 36 uur vooruit
hoe temperaturen, CO2 en verbruik lopen, en een optimalisatie kiest setpoints, aanvoertemperatuur,
ventilatorstand en zonwering die samen het goedkoopst zijn: energie tegen de prijs, plus comfort,
luchtkwaliteit en rustig draaien met de gewichten van het gekozen profiel.</p>
<div class="kpi"><div><b>{len(MODULE_ORDER)}</b><span>Python-modules</span></div><div><b>{doc}/{tot}</b><span>met docstring</span></div>
<div><b>15 min</b><span>regelcyclus</span></div><div><b>36 u / 7 d</b><span>plan / vooruitblik</span></div></div>
<h3>Architectuur</h3>
<p>Home Assistant levert metingen, historie en de doelen die je instelt; AppDaemon rekent; de resultaten gaan
terug naar Home Assistant als setpoints en sensoren, en naar het dashboard als <code>mpc.json</code>.</p>
{c['svg']('01_architectuur').replace('class="fc"', 'class="fc wide"')}
<h3>Opbouw van de code</h3>
<p><code>MPCEngine</code> is de AppDaemon-app. Hij erft zijn onderdelen van vier mixins, elk in een eigen
module, en gebruikt <code>mpc_core</code> (pure numpy, zonder Home Assistant, dus los te testen) voor het model,
de fit en de optimalisatie, en <code>mpc_health</code> voor niveaus en controles.</p>
{c['svg']('02_modules')}
"""


def ch_install(c):
    rows = [
        ("<code>heat_flows.py</code>, <code>mpc_*.py</code>", "AppDaemon-appsmap", "de apps"),
        ("<code>www/house/mpc.html</code>", "<code>/homeassistant/www/house/</code>", "dashboard (iframe, <code>?v=N</code> ophogen bij een update)"),
        ("<code>apps_mpc.yaml</code>, <code>apps_mpc_template.yaml</code>", "inhoud naar <code>apps.yaml</code>", "jouw huis / een nieuw huis"),
        ("<code>configuration_mpc.yaml</code>", "samenvoegen met <code>configuration.yaml</code>", "schakelaars, doelen-helpers, weer-template, recorder"),
        ("<code>automations_mpc.yaml</code>", "per automation in de UI plakken", "eigen automations die opzij stappen voor MPC"),
        ("<code>view_mpc.yaml</code>", "dashboard-view (raw editor)", "de iframe-view"),
        ("<code>view_huisoverzicht.yaml</code>", "dashboard-view (raw editor)", "het gegenereerde, live huisoverzicht (<code>www/house/house_overview.html</code>)"),
        ("<code>house_discovery.py</code>", "AppDaemon-appsmap", "huisscan; schrijft <code>huis.yaml</code> naast de apps"),
        ("<code>update_mpc.sh</code>", "in de zip zelf (<code>bash mpc/update_mpc.sh</code>)", "update: apps + www kopi&euml;ren met back-up; check van apps.yaml en configuration.yaml"),
        ("<code>tests/</code>", "niet nodig in HA", "offline test van de huisscan met een momentopname van het register"),
        ("<code>docs/</code>", "naslag", "deze documentatie en de generator"),
    ]
    return f"""
<p>De zip heeft altijd dezelfde structuur: één map <code>mpc/</code>. Nieuwe bestanden komen op dezelfde plek
erbij.</p>
<pre>mpc/
  heat_flows.py  mpc_core.py  mpc_engine.py  mpc_health.py
  mpc_actuators.py  mpc_outlook.py  mpc_price.py  mpc_learn.py  mpc_trust.py
  apps_mpc.yaml  apps_mpc_template.yaml  configuration_mpc.yaml  automations_mpc.yaml  view_mpc.yaml  LEESMIJ.md
  www/house/mpc.html
  docs/index.html  docs/build_docs.py  docs/sections.py  docs/flowcharts/*.mmd|*.svg</pre>
{_table(["Bestand", "Waar naartoe", "Waarvoor"], rows)}
<p>Wat je in <code>apps.yaml</code> zet wint van de standaardwaarden in <code>mpc_engine.py</code> en blijft staan
als je de .py-bestanden vervangt. <code>state.json</code> (model + logboek) staat in <code>/homeassistant/mpc/</code>;
weggooien betekent opnieuw leren. <code>MODEL_VERSION</code> ophogen dwingt een nieuwe fit af.</p>
<h3>Niveaus</h3>
<p>De engine bepaalt zelf wat mogelijk is met de entiteiten die bestaan (0: thermostaat + buitentemperatuur …
4: volledig model met ventilatie, zon, interne winst en prijsverwachting). Het tabblad Gezondheid toont het
niveau, wat er voor het volgende ontbreekt en een diagnoserapport.</p>"""


def ch_model(c):
    spec_rows = [
        ("<code>Cz</code>", "per kamer", "warmtecapaciteit lucht + inrichting + binnenlaag", "J/K"),
        ("<code>Cm</code>", "per verdieping", "warmtecapaciteit van de massa", "J/K"),
        ("<code>Hm</code>", "per verdieping", "lucht ↔ massa", "W/K"),
        ("<code>k_env</code>", "1", "factor op de opgegeven U·A naar buiten (label → werkelijkheid)", "–"),
        ("<code>H_floor</code>", "1", "massa begane grond ↔ kruipruimte/bodem", "W/K"),
        ("<code>Hc</code>", "1", "kamers bovenste verdieping ↔ zolder, of ↔ buiten als er geen zolder is (dak)", "W/K"),
        ("<code>H_slab</code>", "1", "massa ↔ massa tussen verdiepingen", "W/K"),
        ("<code>K</code>", "per verdieping", "tussen buren op dezelfde verdieping (deuren, binnenwanden)", "W/K"),
        ("<code>Kv</code>", "1", "tussen buren op verschillende verdiepingen (vloer/plafond)", "W/K"),
        ("<code>g</code>", "per kamer", "aandeel van de zonnewinst", "–"),
        ("<code>kI</code>", "1", "factor op de interne winst", "–"),
        ("<code>b</code>", "per kamer", "constante extra warmte", "W"),
    ]
    return f"""
<p>Elke kamer is een knoop met een warmtecapaciteit; per verdieping is er een massaknoop. Randen zijn
geleidingen naar buiten, de zolder (of het dak), de kruipruimte en tussen knopen. Stapgrootte 15 minuten, exact
gediscretiseerd (matrixexponent).</p>
<p>Welke kamers er zijn, op welke verdieping, wie elkaars buren zijn en of er een zolder is, komt uit
<code>huis.yaml</code> (zie Huisbeschrijving); zonder dat bestand uit <code>zones</code> in de config. Er zijn twee
soorten kamers:</p>
<ul><li><b>Gestuurd</b> (index 0 … NC−1): thermostaat en radiator. MPC kiest het setpoint; de warmte komt uit het
afgiftemodel hieronder.</li>
<li><b>Ongestuurd</b> (index NC … NZ−1): alleen een temperatuursensor. Zelfde vergelijking, maar zonder radiator
(<code>Q_rad = 0</code>). De kamer wordt voorspeld uit zijn buren, buiten, zon en interne winst, en die voorspelling
werkt door in de warmte-uitwisseling met de gestuurde kamers. De sensor doet mee in de fit en in het Kalman-filter,
dus de schatting van de hele verdieping wordt er beter van. Comfort, setpoints en het vangnet gaan alleen over
gestuurde kamers.</li></ul>
<p>Setpoints, radiatorvermogen (<code>UA</code>) en thermostaat-offsets hebben NC kolommen; temperaturen, storingen
en parameters per kamer hebben er NZ.</p>
{c['svg']('10_rc_netwerk')}
<pre>C_z dT_z/dt = k_env·H_z (T_o − T_z) + Hm (T_m − T_z) + Σ K (T_j − T_z) + Σ Kv (T_j' − T_z) + Hc (T_att − T_z) + q_z
             T_att = zolder, of T_o als huis.yaml geen zolder heeft
C_m dT_m/dt = Σ Hm (T_z − T_m) + H_floor (T_o − T_m) + H_slab (T_m' − T_m)
q_z         = Q_rad + ρc·Qv·(T_o − T_z)/NZ + g·S·F_zon + kI·aandeel·I + b + d_z      (Q_rad = 0 als ongestuurd)</pre>
{_table(["Parameter", "Aantal", "Betekenis", "Eenheid"], spec_rows)}
<h3>Warmteafgifte</h3>
<pre>T_water = c0 + c1·aanvoer-setpoint + c2·T_o          (stooklijn zoals gerealiseerd, gefit, c2 ≤ 0)
Q_max   = UA_z · max(0, T_water − T_z)               (radiatorvermogen per zone, in gesloten lus geijkt)
thermostaat: warmte om T_z op setpoint − offset te houden, begrensd tot [0, Q_max]   (offset per zone geleerd)
P_el    = (Σ Q + buffer-/leidingverlies) / COP + stand-by,   COP = η·(T_w + 273,15)/(T_w − T_o + lift)</pre>
<h3>Toestandsschatting</h3>
<p>Een Kalman-filter schat temperaturen, massa en per zone een warmtestoring <code>d</code> (W), zodat de
voorspelling niet structureel afwijkt (offset-vrije MPC). In de voorspelling blijft 80 % van het
24-uursgemiddelde van <code>d</code> staan; alleen de afwijking daarvan dooft uit (τ = 6 u).</p>
<h3>Tapwater (boiler gaat voor)</h3>
<p>De warmtepomp geeft de boiler voorrang. Zakt de boiler een vast aantal graden onder zijn setpoint, dan stopt
hij met verwarmen en laadt hij de boiler. Die warmte gaat niet het huis in. Een betrouwbaar signaal is er niet: de
binaire sensor "producing hot water" staat ook aan bij bufferladen. Daarom herkent <code>dhw_series</code> het per
5 minuten aan twee kenmerken, één is genoeg:</p>
<ul>
<li>de boilertemperatuur stijgt sneller dan <code>dhw_threshold</code> (5 °C/u);</li>
<li>de aanvoer ligt bij draaiende compressor meer dan <code>dhw_outlet_k</code> (8 K) boven het verwarmingssetpoint.
Dit vangt de start op, voordat de boilersensor (hele graden) zijn eerste graad laat zien.</li>
</ul>
<p>Het gemiddelde per kwartier is de fractie tapwater. Door de hele graden loopt het einde soms 5 minuten na.
Die fractie wordt op drie plekken gebruikt:</p>
<ul>
<li><b>Meting en fit:</b> het warmtepompvermogen telt alleen voor ruimteverwarming als (1 − fractie). Kwartieren
met tapwater doen niet mee in de stooklijn-, COP- en afgiftefit.</li>
<li><b>Voorspelling:</b> <code>dhw_availability</code> geeft per kwartier het deel <code>hp_avail</code> dat de
warmtepomp vrij is om te verwarmen. Het is de grootste van drie inschattingen: het gemiddelde aandeel op dat
tijdstip vorige week; een run die nu loopt (die duurt de gebruikelijke runlengte); of een boiler die ongeveer zo
ver onder zijn setpoint zit als waarbij hij meestal begint (geleerd uit de starts van vorige week,
<code>dhw_stats</code>). <code>simulate</code> beperkt het verwarmingsvermogen per kwartier tot
<code>q_max · hp_avail</code>, zodat MPC weet dat hij dan niet kan verwarmen en eerder of later bijstookt.</li>
<li><b>Bewoners:</b> loopt er nu een run, dan zegt de statuszin dat de warmtepomp warm water maakt.</li>
</ul>
<p>Het huisoverzicht (<code>heat_flows.py</code>) gebruikt dezelfde twee kenmerken per minuut, met 5 minuten
nahouden. Boilerwarmte telt daar niet als winst voor het huis en verschijnt dus niet meer als "thermische massa".
Ze staat apart in <code>sensor.hf_to_dhw</code>.</p>"""


def ch_cycle(c):
    return f"""
<p>Elk kwartier draait <code>MPCEngine._cycle()</code>. Lange klussen (fit, profielvergelijking,
vooruitblik) draaien apart, zodat een cyclus enkele seconden blijft.</p>
{c['svg']('03_kwartiercyclus')}
<p>Modi: <b>schaduw</b> (schakelaar uit; plan wordt berekend en getoond, er wordt niets geschreven),
<b>actief</b> (MPC schrijft) en <b>terugval</b> (alleen bij echte problemen, zie Vertrouwen). Een
handmatige setpoint-wijziging is een override: die zone blijft 3 uur met rust.</p>"""


def ch_fit(c):
    return f"""
{c['svg']('04_fit')}
<p>Het gebouwmodel wordt gefit op de vrije-loopfout over 24 uur met de gemeten warmte als invoer
(Levenberg–Marquardt met priors en grenzen van ±3σ, en een anker op de gemeten warmteverliescoëfficiënt).
Omdat de gemeten warmte de invoer is, vertekent sturen met MPC de schatting niet zoals bij klassieke
closed-loop-identificatie.</p>
<h3>Wat er verder geleerd wordt</h3>
<ul>
<li><b>Ventilatorcurve</b>: debiet = a + b·% uit ventilatorstand en gemeten debiet.</li>
<li><b>master-vrijgave</b>: logistische fit van <code>hvac_action</code> tegen setpoint − eigen temperatuur
(x50, x90). Daarna zet MPC de masterthermostaat minimaal op eigen temperatuur + x90 + 0,2 K.</li>
<li><b>Thermostaat-offset per zone</b>: mediaan van setpoint − temperatuur tijdens het schakelen
(minimaal 40 kwartieren).</li>
<li><b>CO2-bron</b>: elke dag uit de gemeten CO2 terugberekend, voor het CO2-model.</li>
</ul>
<p>Een fit wordt alleen overgenomen als hij de laatste 2 dagen duidelijk beter voorspelt:
<ul>
<li>minstens 5 % lagere validatiefout (open lus), of</li>
<li>minstens 10 % beter in de gesloten lus, terwijl de open lus hoogstens 10 % slechter is.</li>
</ul>
Ruis in een validatie van 2 dagen is een paar procent, dus 0,49 tegen 0,51 K is geen echte verbetering. Het
vorige model blijft bewaard en is met één knop terug te zetten.</p>
<p>Directe metingen die die validatie niet beoordeelt, worden ook bij een afgewezen fit bijgewerkt:</p>
<ul>
<li>het schakelpunt per thermostaat (<code>th_offset</code>, alleen zones met genoeg kwartieren);</li>
<li>de zonverhouding (<code>sol_ratio</code>, <code>sol_ratio_h</code>).</li>
</ul>
<p><b>Op de achtergrond.</b> AppDaemon voert de callbacks van een app na elkaar op één thread uit. Een fit van 2
minuten hield daar alles tegen: thermostaatwijzigingen, dashboardknoppen, de bedieningsbalk. Daarom draaien deze
taken in een eigen thread (<code>run_background</code>):</p>
<ul>
<li>de opstart (<code>bootstrap</code>: een week historie inladen, logboek bijvullen); de kwartiercyclus wacht
daarop via <code>busy</code>;</li>
<li>de fit (nachtelijk, handmatig, na grote fouten of na een nieuwe huisbeschrijving);</li>
<li>de prijsvoorspeller;</li>
<li>de 7-daagse vooruitblik en de profielvergelijking.</li>
</ul>
<p>Er loopt per soort hoogstens één tegelijk. Het nieuwe model en de nieuwe JSON worden onder een lock
(<code>_model_lock</code>) ingeruild. Zo valt dat nooit midden in een kwartiercyclus. Alleen de allereerste fit
zonder model wacht wel (binnen de opstartthread), want zonder model kan de cyclus niet draaien.</p>
<p>Elke poging wordt bewaard in <code>fit_last</code>. Gezondheid en de Regeling-pagina tonen naast het model in gebruik
ook de laatste poging, met de waarden en de reden waarom hij wel of niet is overgenomen.</p>"""


def ch_opt(c):
    core = os.path.join(c["ROOT"], "mpc_core.py")
    prof = _literal(core, "PROFILES") or {}
    keys = ["band", "w_under", "w_over", "w_track", "w_warm", "alpha", "w_iaq", "w_cycle", "w_pv", "raise_max"]
    dflt = {"raise_max": 0.5}
    prow = [[f"<b>{c['esc'](n)}</b>"] + [f"{v.get(k, dflt.get(k, ''))}" for k in keys] for n, v in prof.items()]
    terms = [
        ("Energie", "kWh × effectieve prijs (warmtepomp + ventilator)", "de munteenheid"),
        ("Comfort", "K²·u onder de band (<code>w_under</code>), boven de ATG-grens (<code>w_over</code>); K·u onder je setpoint binnen de band (<code>w_track</code>); K·u meer dan <code>warm_k</code> (1 K) boven je voorkeur (<code>w_warm</code>)", "€ per K²·u / K·u"),
        ("Lucht", "ppm·u boven het CO2-doel (<code>w_iaq</code>), kwadratisch boven het maximum", "€ per 100 ppm·u"),
        ("Rust", "starts van de warmtepomp (<code>w_cycle</code>); wijzigingen van setpoint, aanvoer, ventilator, zonwering", "€ per start / wijziging"),
        ("Eindwaarde", "warmte die aan het eind van de horizon in het gebouw zit, tegen 70 % van wat hij later kost", "€"),
    ]
    return f"""
<p>Eén totaalbedrag in euro's wordt geminimaliseerd. Elk gewicht zegt wat iets je waard is; een profiel is
een set gewichten.</p>
{_table(["Term", "Maat", "Gewicht"], terms)}
<h3>Profielen</h3>
{_table(["Profiel"] + [f"<code>{k}</code>" for k in keys], prow)}
<p class="note"><code>band</code>: K onder je setpoint die MPC mag gebruiken. <code>alpha</code>: 0 = kWh,
1 = euro's op de dynamische prijs. <code>w_pv</code>: stroom tijdens verwacht PV-overschot telt als
terugleverprijs. Profiel Eigen neemt de schuiven op het tabblad Doelen.</p>
<h3>Comfortband</h3>
<p>Per zone en kwartier: voorkeur (zie hieronder), ondergrens = voorkeur − band, maar
een kamer die je warmer houdt zakt nooit onder de ATG-ondergrens (NEN-EN 16798-1, uit het lopend gemiddelde
van de buitentemperatuur). Bovengrens = ATG-bovengrens van je klasse. In het nachtvenster zakt de ondergrens
naar de nachtgrens. Een setpoint mag hoogstens <code>raise_max</code> boven normaal, en in kwartieren met meer
dan <code>sun_w</code> (1000 W) verwachte zon op de ramen helemaal niet: de ATG-bovengrens (~25 °C in de winter)
is wel toegestaan, maar niet iets om naartoe te stoken. De harde ondergrens vraagt nooit meer dan het normale schema zou halen, zodat een
onhaalbaar setpoint het plan niet naar het maximum jaagt.</p>
<h3>Voorkeur</h3>
{c['svg']('11_voorkeur')}
<p>De voorkeur is de temperatuur waar alles omheen gebouwd wordt. Per ruimte geldt, in volgorde:</p>
<ol>
<li>een handmatige wijziging die nog loopt;</li>
<li>een vaste voorkeur (<code>input_number.mpc_voorkeur_&lt;zone&gt;</code>, 0 = niet gebruikt);</li>
<li>het weekpatroon.</li>
</ol>
<p>Bij 2 en 3 komt de huisbrede verschuiving <code>input_number.mpc_voorkeur_offset</code> (−2…+2 K) erbij. Een nieuwe helper begint op zijn minimum (−2 K);
<code>init_pref_offset</code> zet hem daarom de eerste keer eenmalig op 0.</p>
<p>Het weekpatroon is wat er vorige week op hetzelfde kwartier gold. Het wordt apart gelogd als <code>sp_pat</code>,
zonder handmatige wijzigingen, vaste waarden of verschuiving. Een eenmalige wijziging komt dus niet volgende week
terug. In schaduwmodus zijn de setpoints van de thermostaten zelf het patroon; zo leert MPC je schema voordat hij
het overneemt.</p>
<p>Een handmatige wijziging (<code>on_setpoint</code>) loopt tot de volgende wijziging in het patroon. Ze duurt
minstens <code>override_hours</code> (1 uur) en hoogstens 12 uur, en loopt nooit door voorbij het begin van het
nachtvenster (<code>override_until</code>). Alleen een wijziging met een Home Assistant-gebruiker in de context telt als handmatig: dashboard, app of
huispagina. Wijzigingen zonder gebruiker tellen niet: herladen van de YAML-configuratie of een herstart (de
generic thermostats komen dan terug met een oude, herstelde waarde), automations en integraties. Ook MPC's eigen
schrijfacties (de AppDaemon-gebruiker) tellen niet. Bij zo'n sprong zet MPC meteen zijn eigen waarde terug. "Terug naar voorkeur" stuurt <code>mpc_command</code>
<code>clear_override</code>.</p>
<h3>De zoektocht</h3>
{c['svg']('05_optimaliseren')}
<p>Beslissingen per blok van 2 uur: gezamenlijke setpointverschuiving, aanvoer-setpoint, ventilatorstand en
zonwering, plus per zone één vaste extra offset over de hele horizon. Coördinatenafdaling met eerst
globale stappen; een proefwijziging in blok b wordt alleen vanaf dat blok opnieuw gesimuleerd. Eén
optimalisatie kost ongeveer een seconde. Elk uur worden alle profielen kort doorgerekend voor de
vergelijking op het tabblad Doelen.</p>"""


def ch_trust(c):
    return f"""
{c['svg']('06_vertrouwen')}
<p>MPC stopt niet omdat één zone of één voorspelling misgaat. Elke zone krijgt een invloed tussen 0 en 1 uit
haar eigen voorspelfout; het toegepaste setpoint ligt daartussen. Een zone die te koud wordt terwijl MPC
haar minder warmte gaf, gaat 2 uur op het vangnet; de rest gaat door. Een kamer die ook onder normale
regeling te koud is (te kleine radiator, tapwaterrun) telt niet. Volledige terugval alleen bij echte
problemen.</p>
<h3>Geen verrassingen voor bewoners</h3>
<p>Naast "te koud" bewaakt MPC ook "onverwacht warm". Aanleiding: op 22 november gaf MPC de warmtepomp vrij
tijdens 3 kW zon op de ramen, omdat de zon 10× onderschat werd en het plan tot 23,9 °C mocht voorverwarmen.
Drie lagen, van model naar harde regel:</p>
<ul>
<li><b>Plafond</b> op setpoints (<code>raise_max</code>, zie Optimaliseren).</li>
<li><b>Kostenterm</b> <code>w_warm</code> voor graad·uren boven voorkeur + <code>warm_k</code>; telt ook de lekafgifte
naar kamers die geen warmte vragen.</li>
<li><b>Veto op de master-vrijgave</b> (<code>gate_veto</code>), los van het model: geen vrijgave als het huis
gemiddeld <code>gate_warm_k</code> (0,5 K) boven voorkeur zit, een kamer <code>gate_hot_k</code> (0,5 K) boven
voorkeur + 1 K, of als het komende uur meer dan <code>gate_sun_w</code> (1500 W) zon verwacht wordt terwijl het
huis niet koud is (gemiddeld minder dan 0,8 K onder voorkeur). Een kamer die meer dan <code>gate_cold_k</code>
(0,5 K) onder haar ondergrens zit, heft het kamer- en zonveto op. De reden staat op de master-kaart en in het logboek.</li>
</ul>"""


def ch_act(c):
    return f"""
{c['svg']('08_ventilatie_zonwering')}
<h3>Zon op de ramen</h3>
<p>De voorspelde zonnewinst <code>S</code> komt uit de Solcast-PV-verwachting maal een verhouding per uur van de
dag (<code>sol_ratio_h</code>): ramen en panelen staan anders op de zon (hier pieken de ramen rond 10:30, de
panelen rond 12:30). De nachtelijke fit (<code>fit_solar_ratio</code>) gebruikt de hele week: per uur de mediaan
van zonnewinst/PV over kwartieren met meer dan 150 W PV, en slaat dagen over waarop de zonnewinst-sensor
ontbrak (PV &gt; 500 W maar sensor &lt; 50 W). Daarna vergelijkt elke cyclus de gemeten zonnewinst met de
verwachting van dit kwartier; die factor (0,3–3) telt mee en dooft uit met tau 2 uur. Gezondheid toont de
verhouding en de factor van nu.</p>
<h3>Ventilatie</h3>
<p>CO2-balans van het huis (één goed gemengde ruimte, de afzuiglucht):
<code>V·dC/dt = E − (Qv + infiltratie)(C − 420)</code>. Ventilatieverlies ρc·Qv·ΔT telt volledig mee (CVE,
zonder terugwinning). Zomernachtventilatie is geen aparte regel: als oververhitting dreigt en het buiten
koeler is, wint "ventilator hoog" de afweging vanzelf.</p>
<h3>Zonwering</h3>
<p>'s Nachts dicht voor privacy (<code>night_closed</code>). Op een koude dag de hele dag open: dan is zon op de
ramen met goede planning altijd winst, en binnenzonwering isoleert nauwelijks (<code>dH_closed</code> 0). Die
kwartieren liggen vast, dus MPC kan in de winter niet gaan zonweren om "te warm" te vermijden. Op een warme dag
(verwacht maximum buiten boven <code>shade_tout</code>, 15 °C) kiest de optimalisatie overdag een stand uit
<code>levels</code> (0/25/50/75/100). Een beweging kost <code>w_move_blind</code> (0,05 €), en
<code>write_actuators</code> beweegt hem overdag hoogstens eens per <code>min_move_minutes</code> (60 min).
Dichtgaan en opengaan op de vaste momenten gaan meteen.
Model: zonnewinst van de zone × (1 − (1 − <code>fc_closed</code>)·dicht), <code>fc_closed</code> 0,65.</p>"""


def ch_learn(c):
    rows = [("<code>refit</code>", "–", "fit nu (zelfde regels als 's nachts)"),
            ("<code>restore</code>", "–", "vorig model terugzetten (nogmaals = terugwisselen)"),
            ("<code>learn_on</code>", "<code>days</code> (0,5–14, standaard 3)", "leermodus starten"),
            ("<code>learn_off</code>", "–", "leermodus stoppen (er volgt een fit)"),
            ("<code>clear_override</code>", "<code>zone</code>", "handmatige wijziging opheffen, terug naar de voorkeur"),
            ("<code>discover</code>", "–", "huis scannen en <code>huis.yaml</code> bijwerken (app <code>house_discovery</code>)")]
    return f"""
<p>Onder normaal gebruik zijn de data weinig exciterend: elke dag dezelfde setpoints, een vaste aanvoer, een
Masterthermostaat die altijd vrijgeeft. De leermodus varieert, alleen als MPC stuurt en binnen de comfortband, zodat de fit
radiatorvermogen, capaciteiten en koppelingen uit elkaar kan halen.</p>
<p>In kwartieren met veel verwachte zon varieert hij alleen naar beneden (aanvoer en setpoints), en een
variatie die meer dan 0,25 K·u "te warm" geeft (<code>kh_warm</code>) wordt halveerd of overgeslagen.</p>
<p><b>Thermostaatproef.</b> Het schakelpunt van een thermostaat (<code>th_offset</code>) leert MPC alleen uit
kwartieren waarin die thermostaat aan en uit schakelt, met een setpoint dat al een uur gelijk is. Zones waarvan
het setpoint ver onder de kamertemperatuur ligt, schakelen bijna nooit. Daar zag de fit 0–3 bruikbare kwartieren
(keuken, Office). Zolang een zone minder dan <code>learn_probe_target</code> (40) heeft, zet de leermodus hem in
rustige uren (het nachtvenster, anders 01:00–06:00) per blok van 2 uur vast op ongeveer zijn eigen temperatuur:
voorspelde temperatuur + huidige offset + 0, +0,2 of −0,1 K. De waarde per blok wordt bewaard, zodat hij niet
meeschuift met de voorspelling. Zo schakelt de thermostaat rond zijn setpoint. Dat kost wat nachtverlaging; de
extra stroom telt als leerkosten. Een setpoint telt nu als stabiel na 1 uur (was 2 uur).</p>
{c['svg']('07_leermodus')}
<h3>Commando's</h3>
<p>HA-event <code>mpc_command</code> met <code>cmd</code>; het dashboard stuurt ze vanaf Gezondheid, een automation
of script kan het ook.</p>
{_table(["cmd", "extra", "doet"], rows)}"""


def ch_house(c):
    rows = [
        ("controlled", "ruimte met een <code>climate</code>-entiteit", "MPC voorspelt en stuurt het setpoint (zoals nu de vijf zones)"),
        ("uncontrolled", "geen thermostaat, wel een bruikbare kamertemperatuur", "MPC voorspelt de temperatuur en rekent ermee voor de buren, maar stuurt niets (vanaf stap 2)"),
        ("zolder", "naam met attic/zolder/vliering", "onverwarmde buffer boven de bovenste verdieping; zonder eigen sensor neemt hij de zoldersensoren uit de engine over"),
        ("buiten", "tuin, schuur, voordeur, bbq, garage, ...", "alleen buitensensoren; de buitensensor van de engine staat vooraan"),
        ("overgeslagen", "technische ruimte (heating, meter, ...) of niets bruikbaars", "staat in de lijst zodat je ziet dat hij bekeken is"),
    ]
    rank = [
        ("+5", "naam bevat <i>thermostat</i>: de sensor waar een thermostaat op regelt"),
        ("+4", "waarde binnen 0,15 K van de <code>current_temperature</code> van de thermostaat in die ruimte"),
        ("+3", "bekend losstaand type: sonoff/snzb, ruuvi, tp357, aqara, air quality"),
        ("−5", "zit in een warm kastje of meet iets anders: AHT, MH-Z19, CO2-module, processor, octoprint, plant, omvormer, afzuigventilator, tank, printer"),
        ("−5", "waarde buiten 5–32 °C"),
        ("weg", "<i>unavailable</i> of <i>unknown</i> (blijft wel in <code>kandidaten</code>)"),
    ]
    return f"""
<p>Stap 1 van het generaliseren: een beschrijving van het huis die uit Home Assistant komt in plaats van uit de
code. <code>house_discovery.py</code> loopt de verdiepingen, ruimtes en entiteiten in HA langs en schrijft een
voorstel naar <code>huis.yaml</code>. Daarna beslist het bestand: jij kijkt het na en past aan, een volgende scan
laat jouw kamers staan.</p>
<h3>Wanneer</h3>
<ul><li>Bij de eerste start van AppDaemon als <code>huis.yaml</code> nog niet bestaat.</li>
<li>Met de knop <b>Huis scannen</b> op het tabblad Gezondheid (event <code>mpc_command</code> met
<code>cmd: discover</code>). Het resultaat verschijnt bij Gebeurtenissen.</li></ul>
<h3>Rollen</h3>
{_table(["Rol", "Herkend aan", "Wat MPC ermee doet"], rows)}
<p>Thermostaten die apparatuur zijn (warmtepomp, boiler, de masterthermostaat) of <i>unavailable</i> zijn, maken van een
ruimte geen gestuurde kamer. Bestaande zones houden hun id, naam en buren uit de engine-config, herkend aan hun
<code>climate</code>-entiteit; buren worden in beide richtingen ingevuld.</p>
<h3>Welke sensor is de kamertemperatuur</h3>
<p>Per ruimte krijgen alle temperatuursensoren een score; de hoogste wordt <code>temperatuur</code>, de rest staat
op volgorde in <code>kandidaten</code> met de waarde op het moment van de scan.</p>
{_table(["Score", "Reden"], rank)}
<p>De luchtvochtigheid komt bij voorkeur van hetzelfde apparaat als de gekozen temperatuur. Een CO2-sensor die op
zijn maximum (2000 ppm) staat of niet beschikbaar is, krijgt een <code>controleer</code>.</p>
<h3>Nakijken</h3>
<p>De scan kan niet weten welke kamers een wand delen of hoe groot ze zijn. Daarom zet hij aanwijzingen in het
bestand:</p>
<ul><li><code>controleer</code>: sensoren in één ruimte verschillen meer dan 1 K, een ongestuurde ruimte heeft nog
geen buren, of de CO2-sensor is onbruikbaar.</li>
<li><code>let_op</code>: een sensor die de engine nu als zoldersensor gebruikt hangt in deze kamer, of de gekozen
sensoren dragen de naam van een andere kamer (vaak een toewijzing in HA die niet klopt).</li>
<li><code>opmerkingen</code> bovenaan het bestand en <code>verdwenen</code> (ruimtes die in HA niet meer gevonden
worden) bij een herhaalde scan.</li></ul>
<h3>Samenvoegen</h3>
<p>Kamers, zolder- en buitenruimtes die al in <code>huis.yaml</code> staan blijven ongewijzigd. De lijst
<code>bekend</code> onthoudt elke ruimte die een scan heeft gezien. Alleen een ruimte die daar nog niet in staat komt
erbij, met <code>nieuw: true</code>. Wat je uit het bestand weghaalt (bijvoorbeeld de zolder) komt dus niet terug.
<code>overgeslagen</code> en <code>opmerkingen</code> worden bij elke scan ververst.</p>
<p><code>buren</code> hoef je maar aan één kant te noemen: het model koppelt twee kamers als één van beide de ander
noemt. Let op bij met de hand bewerken: een regel die met spaties begint en geen <code>sleutel:</code> heeft, plakt
YAML stilletjes aan de waarde erboven vast.</p>
<h3>Hoe de engine het gebruikt (stap 2)</h3>
<p>Bij de start leest de engine <code>huis.yaml</code> (sleutel <code>house_file</code>, standaard naast de apps;
<code>null</code> = alleen de <code>zones</code>-config). <code>load_house</code> maakt er de kamerlijst van:</p>
<ul><li>gestuurde kamers eerst, in de volgorde van <code>zones</code> (zo blijven opgeslagen waarden per zone op hun
plek), dan nieuwe gestuurde kamers, dan de ongestuurde;</li>
<li>startwaarden (gevel, zon, intern, radiator) uit de bijbehorende zone in de config; een nieuwe kamer krijgt
standaardwaarden, de gevel naar <code>oppervlak_m2</code> als dat is ingevuld;</li>
<li>verdieping = <code>niveau</code> van de verdieping; <code>buren</code> op dezelfde verdieping worden een wand
(<code>K</code>), op een andere verdieping vloer/plafond (<code>Kv</code>);</li>
<li>geen <code>zolder</code> in het bestand: de kamers van de bovenste verdieping krijgen het dak naar buiten
(<code>T_att = T_o</code>) en <code>t_attic</code> wordt niet meer gebruikt. Met een zolder gelden zijn sensoren.</li></ul>
<h3>Overstappen</h3>
<p>De engine onthoudt in <code>state.json</code> bij welke kamers en verdiepingen het model hoort. Verandert dat,
dan:</p>
<ol><li>neemt hij de geleerde waarden over waar dat kan: per kamer-id (<code>Cz</code>, <code>g</code>,
<code>b</code>, radiator, thermostaat-offset) en per verdiepingsniveau (<code>Cm</code>, <code>Hm</code>,
<code>K</code>); nieuwe kamers en verdiepingen beginnen bij hun startwaarde;</li>
<li>start hij meteen een fit op de achtergrond. Die vervangt het overgezette model zonder de gebruikelijke
5 %-toets (het oude model kent de nieuwe kamers niet);</li>
<li>meldt hij het bij Gebeurtenissen.</li></ol>
<p>Logregels van vóór de wijziging hebben minder kamers; het dashboard en de foutberekening vullen die aan met
"onbekend", en de historie van de nieuwe kamers wordt uit Home Assistant bijgevuld.</p>
<h3>Waar je het ziet</h3>
<ul><li><b>Alle regelingen</b>: een kaart per ongestuurde kamer (gemeten, 6 u eerder voorspeld, verwachting).</li>
<li><b>Per zone in detail</b>: de ongestuurde kamers staan als gestippelde knop na de zones.</li>
<li><b>RC-netwerk</b>: ongestuurde kamers hebben een gestippelde rand en geen radiator in hun balk; zonder zolder
heet de bovenste rand "Dak (buiten)".</li>
<li><b>Gezondheid</b>: de voorspelfout van de ongestuurde kamers apart, en hun sensoren in de entiteitenlijst.
De modelkwaliteit, het vertrouwen en het vangnet kijken alleen naar de gestuurde kamers.</li></ul>
<h3>Nog te doen</h3>
<p>Stap 3 tekent het huisplaatje op de huispagina uit hetzelfde bestand; stap 4 is de vergelijking met de oude
opzet op echte data.</p>
<p class="note">Test zonder Home Assistant: <code>python3 tests/test_network.py</code> bouwt het netwerk uit
<code>tests/huis_voorbeeld.yaml</code>, fit het op 8 dagen gesimuleerde data en controleert simulatie, optimalisatie,
Kalman-filter en het overnemen van parameters. <code>python3 tests/test_house_discovery.py</code> draait de scan op
<code>tests/registry_fixture.json</code> (een momentopname van het register van dit huis) en schrijft
<code>tests/huis_voorbeeld.yaml</code>.</p>
"""


def ch_outlook(c):
    return f"""
<p>Het plan beslist over 36 uur; de vooruitblik rekent elk uur 7 dagen door voor energieplanning (batterij,
EV, HAEO), met een band die eerlijk laat zien hoe onzeker verder vooruit is.</p>
{c['svg']('09_vooruitblik')}
<p><code>sensor.mpc_heat_pump_energy_7d</code> bevat per dag p10/p50/p90 en kosten, en een uurverwachting in kW
(HAEO-formaat). De band wordt per vooruitkijktijd breder of smaller naarmate de echte fouten dat vragen.</p>
<h3>Prijsvoorspeller (<code>mpc_price.py</code>)</h3>
<p>De dagprijzen zijn bekend tot het eind van vandaag, of tot het eind van morgen na ±13:00. Daarna werd de prijs
van gisteren herhaald. Nu voorspelt een ridge-regressie de all-in prijs uit wat verder vooruit wel verwacht wordt:</p>
<pre>prijs ≈ uurprofiel (werkdag / weekend) + a·wind + b·wind² + c·zon + d·T_buiten</pre>
<ul>
<li><b>wind</b>: lokale windsnelheid (<code>sensor.wind_speed</code>; vooruit de uur- en dagverwachting van de
weer-template). Meer wind betekent meer windstroom en een lagere prijs.</li>
<li><b>zon</b>: Solcast-PV van de eigen panelen, als maat voor zonnestroom in NL (de middagdip).</li>
<li><b>T_buiten</b>: kouder betekent meer vraag.</li>
</ul>
<p>De regressie wordt gefit op de laatste <code>train_days</code> (21) dagen uurdata: elke nacht en bij de start als
hij ouder is dan een dag. De spreiding komt uit de residuen en groeit met 8 % per dag vooruit. Ontbreekt een
invoer, dan geldt het trainingsgemiddelde.</p>
<p>De bekende prijzen komen van EnergyZero. Een trigger-template in <code>configuration_mpc.yaml</code> roept elk
uur <code>energyzero.get_energy_prices</code> aan, voor vandaag en na 15:00 ook voor morgen, en zet de uurprijzen
in het attribuut <code>prices</code> van <code>sensor.mpc_energy_prices</code>. De engine, de prijsgrafiek en
de boilertemperatuur gebruiken die prijzen tot het eind van de lijst, en daarna de voorspelling.</p>
<p>Zonder die sensor valt de engine terug op de HAEO-prijsverwachting. Daar telt een staart die 6 uur of langer
exact vlak blijft als opvulling. Eerder werkte dat niet: HAEO herhaalt na de bekende uren een eigen patroon van
7 dagen, waardoor de voorspeller nooit aan de beurt kwam. Een eventueel niveauverschil met de bekende prijzen
wordt rechtgezet met het gemiddelde verschil over de laatste 24 bekende uren.</p>
<p>Gebruik:</p>
<ul>
<li>in het MPC-plan van 36 uur, voor het deel na de bekende prijzen. Zo verwarmt MPC eerder voor als de volgende
dag duur wordt verwacht;</li>
<li>in de 7-daagse vooruitblik, voor kosten per dag en een prijsgrafiek met band;</li>
<li>op Gezondheid, met de verklaarde variantie (R²) tegenover alleen het uurprofiel en de geleerde effecten.</li>
</ul>
<h3>Boilertemperatuur (<code>BoilerMixin</code>)</h3>
<p>De warmtepomp laadt de boiler zodra die ongeveer <code>start_deficit</code> (geleerd, ±1 K) onder zijn setpoint
zakt, en verwarmt dan niet. Het boilersetpoint bepaalt dus wanneer er tapwater gemaakt wordt.</p>
<p>MPC kiest het setpoint uit de rangorde van de huidige prijs ten opzichte van de komende 24 uur, met de bekende
dagprijzen en daarna de prijsvoorspeller. De rangorde is het aandeel van de komende uren dat goedkoper is dan nu:</p>
<ul>
<li>minder dan 15 % → 60 °C;</li>
<li>minder dan 35 % → 55 °C;</li>
<li>minder dan 65 % → 50 °C;</li>
<li>minder dan 85 % → 47 °C;</li>
<li>anders 45 °C.</li>
</ul>
<p>Bij een all-in prijs van 0,05 €/kWh of minder is het altijd het maximum. Zo laadt de boiler heet in de goedkoopste
uren (vaak de middag met veel zon) en wacht hij in de duurste uren.</p>
<p>Je oude formule (50 + 10·vaste kosten/prijs) reageerde alleen op de prijs van nu. Hij staat ter vergelijking in
het attribuut <code>formula_old</code>. Het advies wordt altijd gepubliceerd als <code>sensor.mpc_dhw_setpoint</code>,
met het plan voor 24 uur. MPC schrijft het alleen naar de warmtepomp als
<code>input_boolean.mpc_boiler_actief</code> aan staat en MPC stuurt, hoogstens eens per uur.
<code>dhw_stats</code> leert het startverschil nu met het setpoint van dat moment, omdat dat varieert.</p>
<p>De buffer (aanvoertemperatuur) plant MPC al zelf met de prijs mee. Met de voorspelde prijs na de bekende dagprijzen
verwarmt hij nu ook eerder voor als de volgende dag duurder wordt.</p>"""


def ch_dash(c):
    rows = [("Alle regelingen", "alle regelkringen in één overzicht: gemeten, ingesteld, gepland; invloed per zone"),
            ("Doelen", "profiel, luchtkwaliteit, comfortklasse, nacht, schakelaars ventilatie/zonwering, schuiven bij Eigen, profielvergelijking, kostenopbouw"),
            ("7 dagen", "verbruik per dag met band, uurvermogen, buitentemperatuur, zon, temperatuur per zone, kalibratie"),
            ("Per zone in detail", "temperatuur met comfortband, aanvoer, vermogen, COP, ventilatie, CO2, zonwering, prijs"),
            ("RC-netwerk", "gefitte geleidingen en warmtestromen, zoombaar; prestatiebanden per bouwperiode"),
            ("Gezondheid", "niveau, bediening (fit, vorig model, leermodus), instellingen die meedoen, geleerd gedrag, controles, rapport")]
    return (_table(["Tabblad", "Inhoud"], rows) + "<p class='note'>Aanpassen werkt binnen het HA-dashboard; daarbuiten zie je de waarden alleen.</p>"
            + """<h3>Pendelen (vijfde kengetal)</h3>
<p><code>compute_cycles</code> telt elk uur, op de achtergrond, de compressorstarts per dag over de laatste week.
Hij gebruikt daarvoor de ruwe toestandswijzigingen van de compressorfrequentie: een start is een overgang van
≤ 5 naar > 5 Hz, een korte run duurt minder dan 10 minuten. Elke hele dag krijgt het aandeel kwartieren waarin
MPC actief was. Dagen met ≥ 80 % MPC worden vergeleken met dagen met ≤ 20 %. Tapwaterruns tellen mee.</p>
<p>Daarnaast telt het plan zijn warmteblokken per dag (een kwartierresolutie, dus minder dan echte starts), met
MPC en normaal. Dit staat op drie plekken:</p>
<ul>
<li>als vijfde kengetal bovenaan Alle regelingen;</li>
<li>op Gezondheid, met een waarschuwing boven 24 starts per dag of meer dan 7 korte runs per week;</li>
<li>op Doelen, bij de regel "Pendelen".</li>
</ul>
<p>Minimaliseren is een doel via het gewicht <b>Rust</b> (<code>w_cycle</code>, € per start). De kolom "starts" in
de profielvergelijking laat zien wat elk profiel daarmee doet.</p>
<h3>Boilerkaart</h3>
<p>Op Alle regelingen toont de kaart "Boiler (tapwater)":</p>
<ul>
<li>de gemeten boilertemperatuur en het ingestelde setpoint (gelogd per kwartier als <code>tank</code> en
<code>tank_sp</code>);</li>
<li>het geplande setpoint voor 24 uur (<code>future.dhw_sp</code>, uit <code>dhw_plan</code>);</li>
<li>het advies met de reden, hoe vaak de boiler in de getoonde periode laadde, en de oude formule ter vergelijking.</li>
</ul>
<h3>Bediening voor bewoners (beide pagina's)</h3>
<p>Het huisoverzicht en de Regeling-pagina zijn één product. Bovenaan allebei staat dezelfde balk
(<code>huis_bediening.js</code>), met dezelfde toestand en een knop naar de andere pagina. De balk bevat alleen wat een bewoner zelf
wil zetten: één zin waarom de warmtepomp aan of uit is (attribuut <code>uitleg</code> van
<code>sensor.mpc_status</code>, gemaakt door <code>resident_text</code>), <b>Slim regelen</b>
(<code>input_boolean.mpc_active</code>), <b>Warmer/koeler</b> voor het hele huis (<code>input_number.mpc_voorkeur_offset</code>),
<b>Stand</b> (Comfort, Balans, Zuinig, de rest onder Meer…),
<b>Nacht koeler</b> (<code>input_boolean.mpc_nachtverlaging</code>) en <b>Bezoek</b>
(<code>input_number.visitors</code>), en <b>Per ruimte</b>. Dat laatste opent per ruimte de huidige temperatuur,
de voorkeur met − en +, of de ruimte het weekpatroon volgt of een vaste voorkeur heeft, en een lopende
handmatige wijziging met de knop "Terug naar voorkeur". De gegevens komen uit het attribuut <code>zones</code> van
<code>sensor.mpc_status</code> (<code>zone_prefs</code>). Alles behalve Slim regelen en Bezoek verschijnt alleen
als MPC aan staat. De knoppen − en + tonen de nieuwe waarde meteen. Snel achter elkaar klikken telt op, en 350 ms na de laatste
klik gaat er één <code>input_number.set_value</code> naar HA. De engine plant 4 s na de laatste wijziging
opnieuw (<code>on_criteria</code>, met debounce), niet bij elke klik. De bolletjeskleur:
oranje = warmtepomp vrijgegeven, groen = geblokkeerd (bijvoorbeeld door zon). Andere entiteitnamen: pas het blok
<code>E</code> bovenaan het script aan.</p>
<h3>Kaarthoogte</h3>
<p><code>iframe_fit.js</code> past de HA-iframekaart aan vanuit de pagina zelf (zelfde origin). De Regeling-pagina
(<code>data-fit="content"</code>) groeit mee met de inhoud, dus scroll je met het dashboard en niet binnen de kaart.
Het huis (<code>data-fit="viewport"</code>) krijgt op desktop zijn natuurlijke hoogte (balken + breedte ×
<code>data-ratio</code>), maar nooit hoger dan het zichtbare scherm; op een telefoon geldt de
<code>aspect_ratio</code> uit de YAML.</p>""")


def ch_config(c):
    e = c["esc"]
    R = c["ROOT"]
    out = ["<p>Alle sleutels met hun standaardwaarde, uit de code gelezen. Zet afwijkende waarden in "
           "<code>apps.yaml</code> onder <code>mpc_engine:</code>.</p>"]
    for title, path, var in [("Engine (DEFAULTS, mpc_engine.py)", "mpc_engine.py", "DEFAULTS"),
                             ("Doelen-helpers (criteria)", "mpc_actuators.py", "CRITERIA_DEFAULTS"),
                             ("Ventilatie (fan)", "mpc_actuators.py", "FAN_DEFAULTS"),
                             ("Zonwering (blinds)", "mpc_actuators.py", "BLIND_DEFAULTS"),
                             ("Vertrouwen", "mpc_trust.py", "TRUST_DEFAULTS")]:
        rows = c["dict_reference"](os.path.join(R, path), var)
        out.append(f"<h3>{e(title)}</h3>")
        out.append(_table(["Sleutel", "Standaard", "Toelichting"],
                          [(f"<code>{e(k)}</code>", f"<code>{e(v)}</code>", e(cm)) for k, v, cm in rows], "cfg"))
    return "".join(out)


def ch_entities(c):
    e = c["esc"]
    rows = [(f"<code>{e(ent)}</code>", e(name), f"<code>{e(src)}</code>") for ent, (name, src) in c["published"]()]
    return ("<p>Sensoren die de apps publiceren (state via AppDaemon; ze bestaan zolang AppDaemon draait). "
            "De plan-sensoren hebben een <code>forecast</code>-attribuut met uurwaarden.</p>" +
            _table(["Entiteit", "Naam", "Module"], rows) +
            "<p>Event dat de engine ontvangt: <code>mpc_command</code> (zie Leermodus en bediening). "
            "<code>cmd: discover</code> gaat naar de huisscan, die na afloop <code>mpc_house_scanned</code> "
            "afvuurt (zie Huisbeschrijving).</p>")


def ch_guides(c):
    return """
<p>Voor bewoners zijn er twee Engelstalige handleidingen. Ze staan in de map <code>docs/handleiding/</code> en worden
bij elke wijziging aan dashboard of gedrag mee bijgewerkt.</p>
<ul>
<li><a href="handleiding/guide.html">Uitgebreide handleiding</a>, ook als
<a href="handleiding/House_Heating_Guide.pdf">PDF</a>. Geannoteerde screenshots van het Huis- en Regeling-scherm
(met per-ruimtepaneel, Doelen en 7 dagen), snelle antwoorden, "living with it" en een woordenlijst
Nederlands–Engels.</li>
<li><a href="handleiding/guide_2pages.html">Korte versie van 2 pagina's</a>, als
<a href="handleiding/House_Heating_Guide_2pages.pdf">PDF</a> en als losse afbeeldingen
(<a href="handleiding/House_Heating_Guide_page1.png">pagina 1</a>,
<a href="handleiding/House_Heating_Guide_page2.png">pagina 2</a>). Pagina 1 is het Huis-scherm met de
bedieningsbalk, pagina 2 het Regeling-scherm met de standen, wat normaal is en wanneer je Resident waarschuwt.</li>
</ul>
<p class="note">Bijwerken: de screenshots komen uit een nagebootst dashboard met de echte toestand van HA
(Huis-scherm) en voorbeelddata (Regeling-scherm). De PDF's en afbeeldingen worden gemaakt met Playwright vanuit
<code>guide.html</code> en <code>guide_2pages.html</code>.</p>"""


def ch_huisrender(c):
    sleutels = [
        ("<code>dak</code>", "<code>punt</code> | <code>plat</code>", "dakvorm van de doorsnede"),
        ("<code>warmtebron</code>", "<code>warmtepomp</code> | <code>hybride</code> | <code>gasketel</code> | <code>combiketel</code> | <code>elboiler</code>", "icoon en plek van de warmtebron; elboiler zonder buitenunit"),
        ("<code>warmtepomp</code>", "<code>tuin</code> | <code>zolder</code>", "waar de unit staat (tuin zoals bij dit huis)"),
        ("<code>boilervat</code> / <code>buffer</code>", "<code>true</code> | <code>false</code>", "tapwatervat en verwarmingsbuffer op zolder"),
        ("<code>ventilatie</code>", "<code>gebalanceerd</code> | <code>mechanisch</code> | <code>decentraal</code>", "aan- en afvoerkanalen, of alleen afzuig met inlaat via infiltratie"),
        ("<code>keukenafzuig</code>", "<code>buiten</code> | <code>centraal</code>", "afzuigkap op eigen gevelkanaal of mee op de afzuigunit"),
        ("<code>pv</code> / <code>batterij</code>", "<code>dak</code> | <code>bijgebouw</code> | <code>geen</code> / <code>zolder</code> | <code>bijgebouw</code> | <code>geen</code>", "panelen en accu op dak, schuur of niet"),
        ("<code>ev</code>", "<code>true</code> | <code>false</code>", "laadpaal en auto links van de woning"),
        ("<code>ha_url</code>", "URL", "klik op een pill opent de history in Home Assistant"),
        ("<code>bouwjaar</code> / <code>rc_dak</code> / <code>rc_vloer</code> / <code>rc_muren</code>", "jaar / m&sup2;K/W", "Rc gegeven of geschat uit bouwjaar-typologie (infoblok)"),
        ("<code>ent_buiten</code> / <code>ent_prijs</code> / <code>ent_wp</code> / <code>ent_hz</code> / <code>ent_tank</code> / <code>ent_aanvoer</code> / <code>ent_pv</code> / <code>ent_ev</code> / <code>ent_vent</code> / <code>ent_zon</code>", "entity-id", "entiteiten voor de live-update in Home Assistant"),
    ]
    return f"""
<p>Stap 3 van het generaliseren: de huistekening zelf genereren in plaats van tekenen. De map
<code>house_render/</code> zet <code>huis.yaml</code> (stap 1) plus een nieuw <code>installatie.yaml</code>
om in een verzorgde doorsnede (SVG) en een zelfstandige interactieve pagina (HTML) met de
thermische sankey onder de doorsnede (knop Sankey scrollt ernaartoe). De interface is Engels,
voor internationale presentaties.</p>
{c['svg']('13_house_render')}
<h3>Installatie.yaml</h3>
<p>Eén klein bestand beslist welke installatie-elementen worden getekend; elke sleutel is optioneel:</p>
{_table(["Sleutel", "Waarden", "Gevolg"], sleutels)}
<h3>Live in Home Assistant</h3>
<p>De pagina wordt &eacute;&eacute;n keer gegenereerd en werkt daarna als <code>house.html</code>:
een eigen live-engine zoekt elke 2 seconden het <code>hass</code>-object van de parent-page op
en vult elke pill &eacute;n elke klikbare tekstwaarde met <code>data-slot</code> (buitentemperatuur,
&euro;/kWh, zon, Rc's, watts door muren/dak/vloer; de slot- en kamertabellen staan in de pagina),
herkleurt kamers op temperatuur, schakelt de radiatorgloed mee met de klep (<code>data-rad</code>)
en herbouwt de sankey uit de gemeten <code>sensor.hf_*</code> (massa als bron of tak, naar het
teken van de opslag). Kamers en sankey lopen op de huis.yaml-entiteiten en <code>hf_*</code>;
de rest op de <code>ent_*</code>-sleutels. Buiten Home Assistant blijft de pagina de snapshot
van het generatiemoment tonen — geen polling, geen fouten, geen degradatie.</p>
<h3>Snapshot</h3>
<p>Alle waarden komen uit <code>snapshot.json</code>: de sensoren die <code>heat_flows.py</code> al
publiceert (<code>sensor.hf_*</code>, <code>mpc_*</code>), inclusief de warmtestromen voor de sankey
 met dezelfde categorieën als de warmtebalans. De sankey tekent bronnen (warmtepomp, elektriciteit
binnen, zon, personen, massa-ontlading) naar het huis en verliezen (ramen & deuren, ventilatie, dak,
dakramen, vloer/kruipruimte, infiltratie, muren, massa-opslag) naar buiten; tapwater krijgt een
eigen baan. Horizontaal op desktop, verticaal op mobiel.</p>
<h3>Wat gemeten en wat geschat is</h3>
<ul><li>Verliespijlen door de gevel: gemeten (<code>hf_loss</code> per kamer).</li>
<li>Muurpijlen tussen kamers: de enige geschatte tak, prior × gemeten &Delta;T, alleen bij
|&Delta;T| &gt; 0,5 K; richting en aanwezigheid zijn meting.</li>
<li>Alles verder is direct een sensorwaarde, en elke waarde is klikbaar naar de history.</li></ul>
<p>Linksboven in de doorsnede staat een infoblok (met eigen <b>Info</b>-zoomknop): de
warmtebalans-samenvatting (in / out / into mass / &Delta;T / model &times; / CO&#8322; / prijs, klikbaar)
naast de Rc van dak, vloer en muren — gegeven via <code>rc_dak</code>/<code>rc_vloer</code>/
<code>rc_muren</code> of geschat uit <code>bouwjaar</code>, met UA (W/K) uit oppervlak/Rc of gemeten.</p>
<p>Gebruik: <code>python3 build_overview.py huis.yaml installatie.yaml snapshot.json house_overview.html</code>
(alleen standaardbibliotheek). Volledige sleutelreferentie en deployment in
<code>house_render/README.md</code>; offline test in <code>tests/test_house_render.py</code>.</p>
"""


CHAPTERS = [
    ("overzicht", "Overzicht", ch_overview),
    ("installatie", "Installatie en bestanden", ch_install),
    ("model", "Het model", ch_model),
    ("cyclus", "De kwartiercyclus", ch_cycle),
    ("fit", "Fitten en valideren", ch_fit),
    ("optimaliseren", "Optimaliseren en doelen", ch_opt),
    ("vertrouwen", "Vertrouwen en veiligheid", ch_trust),
    ("actuatoren", "Ventilatie en zonwering", ch_act),
    ("leermodus", "Leermodus en bediening", ch_learn),
    ("huisbeschrijving", "Huisbeschrijving (huis.yaml)", ch_house),
    ("huisrender", "Gegenereerd huisoverzicht (house_render)", ch_huisrender),
    ("vooruitblik", "Vooruitblik 7 dagen", ch_outlook),
    ("dashboard", "Dashboard", ch_dash),
    ("handleidingen", "Handleidingen voor bewoners", ch_guides),
    ("configuratie", "Configuratie", ch_config),
    ("entiteiten", "Home Assistant-entiteiten", ch_entities),
]
