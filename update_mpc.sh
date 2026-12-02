#!/usr/bin/env bash
# update_mpc.sh — MPC-update in Home Assistant installeren (opvolger van copy_mpc.sh)
#
# Gebruik (na unzip van mpc_verwarming.zip in b.v. /homeassistant/mpc_verwarming/):
#     bash mpc/update_mpc.sh            # interactief: kopieert, maakt back-ups en checkt de config
#     bash mpc/update_mpc.sh --dry-run  # alleen rapporteren, niets wijzigen
#     bash mpc/update_mpc.sh --yes      # geen vragen; huis.yaml en apps.yaml blijven met rust
#     bash mpc/update_mpc.sh --no-regen # het huisoverzicht niet hergeneren
#
# Wat het doet:
#   1. Alle AppDaemon-apps (.py) naar de apps-map kopiëren (met back-up van wat overschreven wordt).
#   2. De dashboard-bestanden (mpc.html, house.html, huis_bediening.js, iframe_fit.js) naar
#      <config>/www/house/ kopiëren, ook met back-up.
#   3. huis_voorbeeld.yaml als huis.yaml in de apps-map (alleen na bevestiging als je huis.yaml
#      daar al staat — house_discovery-beweringen gaan daarin verloren).
#   4. Het huisoverzicht hergeneren: build_overview.py tekent house_overview.html +
#      house_section.svg opnieuw uit JOUW huis.yaml (apps-map), installation_example.yaml en
#      snapshot_example.json uit de zip, direct naar www/house/. Zo is het overzicht altijd
#      vers zonder dat je het commando zelf hoeft te onthouden (--no-regen slaat dit over).
#   5. Controleren of apps.yaml alle app-blokken uit apps_mpc.yaml bevat.
#      (de view voor het huisoverzicht staat in view_huisoverzicht.yaml)
#   6. Controleren of configuration.yaml de schakelaars/helpers/sensoren uit configuration_mpc.yaml
#      al heeft, en vertellen wat je handmatig moet samenvoegen.
#   7. Herinneren voor de dashboard-views (view_huis.yaml / view_mpc.yaml, incl. het juiste ?v=
#      cache-nummer) en de automations uit automations_mpc.yaml.
#
# Opties:
#   --dry-run        alleen rapporteren, niets kopiëren
#   --yes            geen vragen stellen (huis.yaml wordt dan NIET overschreven)
#   --no-regen       het huisoverzicht niet hergeneren
#   --ha-dir DIR     Home Assistant config-map (standaard: automatisch gezocht)
#   --apps-dir DIR   AppDaemon apps-map (standaard: /addon_configs/a0d7b954_appdaemon/apps)
#   -h | --help      deze hulp
set -euo pipefail

DRY=0; ASSUME_YES=0; REGEN=1; HA_DIR=""; APPS_DIR="/addon_configs/a0d7b954_appdaemon/apps"
while [ $# -gt 0 ]; do
  case "$1" in
    --dry-run) DRY=1 ;;
    --yes|-y) ASSUME_YES=1 ;;
    --no-regen) REGEN=0 ;;
    --ha-dir) HA_DIR="${2:?--ha-dir heeft een pad nodig}"; shift ;;
    --apps-dir) APPS_DIR="${2:?--apps-dir heeft een pad nodig}"; shift ;;
    -h|--help) grep '^#' "$0" | sed 's/^# \{0,1\}//;s/^#!.*//' | sed -n '2,40p'; exit 0 ;;
    *) echo "onbekende optie: $1 (probeer --help)" >&2; exit 2 ;;
  esac
  shift
done

# ---------- kleuren (alleen op een terminal) ----------
if [ -t 1 ]; then
  G=$'\e[32m'; Y=$'\e[33m'; R=$'\e[31m'; C=$'\e[36m'; B=$'\e[1m'; N=$'\e[0m'
else
  G=""; Y=""; R=""; C=""; B=""; N=""
fi
ok()   { printf '  %sOK%s\n' "$G" "$N"; }
warn() { printf '  %sLET OP%s\n' "$Y" "$N"; }

# ---------- locaties ----------
SCRIPT_DIR="$(cd "$(dirname "$0")" >/dev/null 2>&1 && pwd)"
PKG="$SCRIPT_DIR"                                  # de map mpc/ uit de zip
[ -f "$PKG/mpc_core.py" ] || { echo "${R}FOUT:$N start dit script vanuit de uitgepakte zip (de map met mpc_core.py), dus: bash mpc/update_mpc.sh" >&2; exit 1; }

if [ -z "$HA_DIR" ]; then
  for kand in "$(dirname "$SCRIPT_DIR")" /homeassistant /config; do
    if [ -f "$kand/configuration.yaml" ]; then HA_DIR="$kand"; break; fi
  done
fi
[ -n "$HA_DIR" ] && [ -f "$HA_DIR/configuration.yaml" ] || {
  echo "${R}FOUT:$N kon de Home Assistant config-map niet vinden (geen configuration.yaml)."
  echo "Geef die mee:  bash mpc/update_mpc.sh --ha-dir /homeassistant" >&2; exit 1; }

BACKUP=""
backup_van() {  # backup_van <bestand>
  [ "$DRY" = 1 ] && return 0
  [ -n "$BACKUP" ] || BACKUP="$PKG/backup_$(date +%Y%m%d_%H%M%S)"
  mkdir -p "$BACKUP"
  cp -p "$1" "$BACKUP/$(echo "$1" | tr '/' '_')"
}

CHANGED=0; UNCHANGED=0; SKIPPED=0
kopieer() {  # kopieer <bron> <doel> <label>
  local bron="$1" doel="$2" label="$3"
  [ -f "$bron" ] || { printf '  %sONTBREEKT%s  %s (zit niet in de zip)\n' "$R" "$N" "$bron"; SKIPPED=$((SKIPPED+1)); return 0; }
  mkdir -p "$(dirname "$doel")"
  if [ -f "$doel" ] && cmp -s "$bron" "$doel"; then
    printf '  %-22s %songewijzigd%s\n' "$label" "$C" "$N"; UNCHANGED=$((UNCHANGED+1))
  elif [ -f "$doel" ]; then
    local bk=" (back-up gemaakt)"; [ "$DRY" = 1 ] && bk=""
    backup_van "$doel"
    printf '  %-22s %sbijgewerkt%s%s\n' "$label" "$G" "$N" "$bk"; CHANGED=$((CHANGED+1))
    [ "$DRY" = 1 ] || cp -p "$bron" "$doel"
  else
    printf '  %-22s %snieuw%s\n' "$label" "$G" "$N"; CHANGED=$((CHANGED+1))
    [ "$DRY" = 1 ] || cp -p "$bron" "$doel"
  fi
}

vraag() {  # vraag <standaard y/n> <tekst>  ->  0 = ja
  local def="$1" antw; shift
  if [ "$ASSUME_YES" = 1 ]; then return 1; fi
  if [ ! -t 0 ]; then echo "  (niet-interactief: veilige keuze gekozen)"; return 1; fi
  read -r -p "  $1 [$def] " antw || antw=""
  antw="${antw:-$def}"
  [ "$antw" = "y" ] || [ "$antw" = "j" ]
}

echo "${B}MPC-update${N}  pakket: $PKG"
[ "$DRY" = 1 ] && echo "${C}DRY-RUN: er wordt niets gewijzigd.${N}"
echo "  Home Assistant: $HA_DIR"
echo "  AppDaemon apps: $APPS_DIR"
echo

# ---------- 1) AppDaemon-apps ----------
echo "${B}1) AppDaemon-apps${N}"
if [ -d "$APPS_DIR" ]; then
  for f in "$PKG"/*.py; do kopieer "$f" "$APPS_DIR/$(basename "$f")" "$(basename "$f")"; done
  echo
  echo "  ${C}Tip:${N} AppDaemon laadt gewijzigde apps vanzelf opnieuw; als de log niks laat zien: AppDaemon herstarten."
else
  echo "  ${Y}Apps-map niet gevonden:$N $APPS_DIR"
  echo "  Kopieer deze bestanden handmatig naar je AppDaemon-apps-map:"
  printf '    %s\n' "$PKG"/*.py
  SKIPPED=$((SKIPPED+1))
fi
echo

# ---------- 2) dashboard-bestanden ----------
echo "${B}2) Dashboard-bestanden (www/house)${N}"
WWW="$HA_DIR/www/house"
for f in mpc.html house.html huis_bediening.js iframe_fit.js house_overview.html house_section.svg; do
  kopieer "$PKG/www/house/$f" "$WWW/$f" "$f"
done

# 2b) dashboard-pagina's (mpc.html, house_overview.html, ...) naar de HACS-community-map,
#     waar heatmind-dashboard.js vandaan geladen wordt — de heatmind-page card leest ze daar.
DASH_PKG="${DASH_PKG:-${TMPDIR:-/tmp}/mpc-pull-dash}"
[ -d "$DASH_PKG" ] || DASH_PKG="$(echo "$DASH_PKG"/* 2>/dev/null | head -1)"
DASH_WWW="$HA_DIR/www/community/heatmind-dashboard/www/house"
if [ -d "$HA_DIR/www/community/heatmind-dashboard" ] && [ -d "$DASH_PKG/www/house" ]; then
  echo "${B}2b) Dashboard-www -> HACS-map (www/community/heatmind-dashboard/www/house)${N}"
  for f in "$DASH_PKG"/www/house/*; do
    kopieer "$f" "$DASH_WWW/$(basename "$f")" "hacs/www/house/$(basename "$f")"
  done
else
  echo "  (HACS-community-map of dashboard-pakket niet gevonden — 2b overgeslagen)"
fi
echo

# ---------- 3) huis.yaml ----------
echo "${B}3) Huisbeschrijving (huis.yaml)${N}"
if [ -d "$APPS_DIR" ]; then
  if [ -f "$APPS_DIR/huis.yaml" ] && cmp -s "$PKG/huis_voorbeeld.yaml" "$APPS_DIR/huis.yaml"; then
    echo "  huis.yaml           ${C}ongewijzigd${N}"; UNCHANGED=$((UNCHANGED+1))
  elif [ -f "$APPS_DIR/huis.yaml" ]; then
    echo "  Je huis.yaml in de apps-map wijkt af van huis_voorbeeld.yaml uit de zip."
    echo "  (house_discovery-bewerkingen en handmatige aanpassingen staan in jouw versie.)"
    if vraag n "  Overschrijven met de versie uit de zip?"; then
      backup_van "$APPS_DIR/huis.yaml"; [ "$DRY" = 1 ] || cp -p "$PKG/huis_voorbeeld.yaml" "$APPS_DIR/huis.yaml"
      echo "  huis.yaml           ${G}overschreven${N} (back-up gemaakt)"; CHANGED=$((CHANGED+1))
    else
      echo "  huis.yaml           ${C}laten staan${N}"; SKIPPED=$((SKIPPED+1))
    fi
  else
    kopieer "$PKG/huis_voorbeeld.yaml" "$APPS_DIR/huis.yaml" "huis.yaml"
  fi
else
  echo "  overgeslagen (apps-map niet gevonden)"; SKIPPED=$((SKIPPED+1))
fi
echo

# ---------- 4) huisoverzicht hergeneren ----------
echo "${B}4) Huisoverzicht hergeneren (house_render)${N}"
WWW="$HA_DIR/www/house"
if [ "$REGEN" != 1 ]; then
  echo "  overgeslagen (--no-regen)"; SKIPPED=$((SKIPPED+1))
elif ! command -v python3 >/dev/null 2>&1; then
  echo "  ${Y}geen python3 gevonden${N} — de kopie uit de zip staat er al"; SKIPPED=$((SKIPPED+1))
elif [ ! -f "$APPS_DIR/huis.yaml" ] || [ ! -f "$PKG/house_render/build_overview.py" ]; then
  echo "  ${Y}huis.yaml of house_render/ niet gevonden${N} — de kopie uit de zip staat er al"; SKIPPED=$((SKIPPED+1))
elif [ "$DRY" = 1 ]; then
  echo "  ${C}DRY-RUN${N} zou hergeneren met jouw huis.yaml uit $APPS_DIR"
else
  backup_van "$WWW/house_overview.html" 2>/dev/null || true
  backup_van "$WWW/house_section.svg" 2>/dev/null || true
  if python3 "$PKG/house_render/build_overview.py" \
      "$APPS_DIR/huis.yaml" \
      "$PKG/house_render/installation_example.yaml" \
      "$PKG/house_render/snapshot_example.json" \
      "$WWW/house_overview.html"; then
    echo "  huis.yaml           ${G}opnieuw getekend${N} -> www/house/house_overview.html"; CHANGED=$((CHANGED+1))
    echo "  ${C}Tip:${N} verhoog het ?v=-nummer in de Huisoverzicht-view zodat browsers hem verversen."
  else
    echo "  ${Y}hergeneren mislukt${N} (de kopie uit de zip staat er nog)"; SKIPPED=$((SKIPPED+1))
  fi
fi
echo

# ---------- 5) apps.yaml ----------
echo "${B}5) AppDaemon-configuratie (apps.yaml)${N}"
APPS_YAML="$APPS_DIR/apps.yaml"
if [ -d "$APPS_DIR" ] && [ -f "$APPS_YAML" ]; then
  ontbreekt=0
  while IFS= read -r key; do
    if grep -q "^${key}:" "$APPS_YAML"; then
      printf '  %-20s %szit erin%s\n' "$key:" "$C" "$N"
    else
      printf '  %-20s %sontbreekt%s -> blok uit apps_mpc.yaml toevoegen\n' "$key:" "$Y" "$N"; ontbreekt=$((ontbreekt+1))
    fi
  done < <(grep -E '^[a-z_][a-z_0-9]*:' "$PKG/apps_mpc.yaml" | cut -d: -f1)
  [ "$ontbreekt" = 0 ] && ok || warn
elif [ -d "$APPS_DIR" ]; then
  echo "  ${Y}Geen apps.yaml gevonden in $APPS_DIR.${N}"
  echo "  Kopieer apps_mpc_template.yaml als apps.yaml en vul je zones in (eerste installatie)."; SKIPPED=$((SKIPPED+1))
else
  echo "  overgeslagen (apps-map niet gevonden)"; SKIPPED=$((SKIPPED+1))
fi
echo

# ---------- 6) configuration.yaml ----------
echo "${B}6) configuration.yaml${N}"
CONF="$HA_DIR/configuration.yaml"
check_conf() {  # check_conf <grep-patroon> <wat het is>
  if grep -q "$1" "$CONF"; then printf '  %-28s %sstaat erin%s\n' "$2" "$C" "$N";
  else printf '  %-28s %sontbreekt%s -> samenvoegen uit configuration_mpc.yaml\n' "$2" "$Y" "$N"; fi
}
check_conf 'mpc_active'                 'input_boolean: mpc_active'
check_conf 'mpc_leermodus_auto'         'input_boolean: mpc_leermodus_auto'
check_conf 'mpc_leermodus_schaal'       'input_number: mpc_leermodus_*'
check_conf 'mpc_voorkeur_offset'        'input_number: mpc_voorkeur_*'
check_conf 'mpc_energy_prices'          'sensor.mpc_energy_prices'
check_conf 'wind_speed'                 'weer-template (wind_speed)'
echo "  ${C}Tip:${N} na het samenvoegen: YAML valideren en HA herstarten (of het betreffende deel herladen)."
echo

# ---------- 7) views + automations ----------
echo "${B}7) Dashboard-views en automations (handmatig)${N}"
V_HUIS=$(grep -o '?v=[0-9]*' "$PKG/view_huis.yaml" 2>/dev/null | tail -1 || true)
V_MPC=$( [ -f "$PKG/view_mpc.yaml" ] && grep -o '?v=[0-9]*' "$PKG/view_mpc.yaml" | tail -1 || true)
V_GEN=$( [ -f "$PKG/view_huisoverzicht.yaml" ] && grep -o '?v=[0-9]*' "$PKG/view_huisoverzicht.yaml" | tail -1 || true)
echo "  - ${B}Huis-view${N}: raw editor, vergelijk met view_huis.yaml (house.html$V_HUIS)."
echo "  - ${B}Regeling-view${N}: raw editor, vergelijk met view_mpc.yaml (mpc.html$V_MPC)."
echo "    ${C}Belangrijk:${N} zijn mpc.html of house.html zojuist bijgewerkt, verhoog dan het ?v=-nummer"
echo "    in de view zodat browsers de nieuwe versie laden (cache)."
echo "  - ${B}Huisoverzicht-view${N}: nieuw -> raw editor, overnemen uit view_huisoverzicht.yaml"
echo "    (gegenereerd huisoverzicht, house_overview.html$V_GEN; live zodra hij in HA draait)."
echo "  - ${B}Automations${N}: vergelijk per automation met automations_mpc.yaml (id's blijven gelijk)."
echo

# ---------- samenvatting ----------
echo "${B}Samenvatting${N}"
echo "  bijgewerkt: $CHANGED   ongewijzigd: $UNCHANGED   overgeslagen: $SKIPPED"
[ -n "$BACKUP" ] && echo "  back-ups:   $BACKUP"
[ "$DRY" = 1 ] && echo "  ${C}(dry-run: er is niets gewijzigd)${N}"
echo
echo "Klaar met kopiëren; zie de LET OP-regels hierboven voor wat nog handmatig moet."
