#!/usr/bin/env bash
# pull_mpc.sh — de nieuwste MPC-code uit GitHub halen en meteen installeren via update_mpc.sh
#
# Gebruik (op de Home Assistant-host, of een shell met toegang tot de HA-config):
#     bash pull_mpc.sh                     # clone/pull + update_mpc.sh (interactief)
#     bash pull_mpc.sh --dry-run            # zelfde, maar update_mpc.sh past niets aan
#     bash pull_mpc.sh --yes --no-regen     # alle update_mpc.sh-opties gaan 1-op-1 door
#     bash pull_mpc.sh --ref v28.4.1        # een specifieke tag of branch uitchecken
#
# Privé-repo-token: hij wordt gezocht in $GITHUB_TOKEN, $MPC_TOKEN_FILE,
# ~/.mpc_github_token of /homeassistant/.mpc_github_token — in het bestand alléén
# de token (één regel). Aanmaken op de Home Assistant-host:
#     echo 'github_pat_xxx' > /homeassistant/.mpc_github_token
#     chmod 600 /homeassistant/.mpc_github_token
# Daarna is 'bash pull_mpc.sh' genoeg (fine-grained token, Contents: read-only).
#
# Zonder git wordt de zipball van de default branch gedownload en uitgepakt.
# Werkt daardoor ook in containers zonder git (HA-core, AppDaemon): de download
# gaat via python3 (altijd aanwezig), curl of busybox-wget, het uitpakken via
# unzip of python3 -m zipfile.
# NB: tijdens de fetch staat de token-URL even in .git/config van de clone-map;
# het script zet de remote daarna weer op de anonieme URL, zodat de token alleen
# in het tokenbestand (chmod 600) blijft staan. Gebruik sowieso een read-only
# fine-grained token, of clone anoniem zodra de repo publiek is.

set -euo pipefail
export GIT_TERMINAL_PROMPT=0          # git vraagt nooit om inloggegevens; foutsituaties vangt het script af

REPO="Kwabratseur/HeatMind"
REF=""
DOEL="${TMPDIR:-/tmp}/mpc-pull"
ARGS=()

while [ $# -gt 0 ]; do
  case "$1" in
    --ref)    REF="$2"; shift 2 ;;
    --ref=*)  REF="${1#*=}"; shift ;;
    --repo)   REPO="$2"; shift 2 ;;
    --repo=*) REPO="${1#*=}"; shift ;;
    *)        ARGS+=("$1"); shift ;;
  esac
done

# ---------- GitHub-token: omgevingsvariabele of uit een bestand ----------
# Volgorde: $GITHUB_TOKEN > $MPC_TOKEN_FILE > ~/.mpc_github_token >
# /homeassistant/.mpc_github_token. Spaties en regeleinden worden weggehaald,
# dus een per ongeluk geplakte newline maakt niks uit.
TOKEN_BESTAND=""
if [ -z "${GITHUB_TOKEN:-}" ]; then
  for tk in "${MPC_TOKEN_FILE:-}" "${HOME:-/root}/.mpc_github_token" /homeassistant/.mpc_github_token /config/.mpc_github_token; do
    [ -n "$tk" ] && [ -f "$tk" ] || continue
    GITHUB_TOKEN="$(tr -d ' \t\r\n' < "$tk")"
    if [ -n "$GITHUB_TOKEN" ]; then TOKEN_BESTAND="$tk"; break; fi
    GITHUB_TOKEN=""
  done
fi
if [ -n "${GITHUB_TOKEN:-}" ]; then
  echo "GitHub-token: gevonden${TOKEN_BESTAND:+ (uit $TOKEN_BESTAND)}"
else
  echo "GitHub-token: geen — anoniem, werkt alleen als de repo publiek is"
fi

# Git over HTTPS wil de token als WACHTWOORD (Basic auth); alléén een token als
# gebruikersnaam geeft 401 ("Invalid username or token"). Gebruiker = repo-eigenaar,
# overrulebaar met MPC_GIT_USER.
GIT_USER="${MPC_GIT_USER:-${REPO%%/*}}"

# ---------- vooraf testen: heeft deze token toegang tot de repo? ----------
# Geeft een duidelijke melding i.p.v. de git-fout "Invalid username or token".
# Werkt met curl of wget (busybox), zodat dit ook in de HA-core-container kan.
http_ok() {  # http_ok <url> [user:pass] — 0 = bereikbaar/geautoriseerd
  if command -v curl >/dev/null 2>&1; then
    if [ -n "${2:-}" ]; then curl -fsS -o /dev/null -u "$2" "$1"; else curl -fsS -o /dev/null "$1"; fi
  elif command -v wget >/dev/null 2>&1; then
    if [ -n "${2:-}" ]; then wget -q -O /dev/null --user="${2%%:*}" --password="${2#*:}" "$1"; else wget -q -O /dev/null "$1"; fi
  else
    return 0    # geen tool om te testen: de download laat het vanzelf zien
  fi
}
if [ -n "${GITHUB_TOKEN:-}" ]; then
  if ! http_ok "https://github.com/${REPO}.git/info/refs?service=git-upload-pack" "${GIT_USER}:${GITHUB_TOKEN}"; then
      echo "FOUT: deze token heeft geen toegang tot ${REPO} (ongeldig, verlopen," >&2
      echo "of zonder Contents: read-recht). Maak een nieuwe fine-grained token" >&2
      echo "en zet hem in bijv. /homeassistant/.mpc_github_token." >&2
      exit 1
    fi
elif ! http_ok "https://api.github.com/repos/${REPO}"; then
    echo "FOUT: geen token gevonden en ${REPO} is niet anoniem bereikbaar (privé)." >&2
    echo "Zet een fine-grained token (Contents: read-only) in" >&2
    echo "/homeassistant/.mpc_github_token en probeer opnieuw." >&2
    exit 1
fi

if command -v git >/dev/null 2>&1; then
  if [ -n "${GITHUB_TOKEN:-}" ]; then
    URL="https://${GIT_USER}:${GITHUB_TOKEN}@github.com/${REPO}.git"
  else
    URL="https://github.com/${REPO}.git"
  fi
  CLONE_ARGS=(-q)
  [ -n "$REF" ] && CLONE_ARGS+=(--branch "$REF")
  if [ -d "$DOEL/.git" ]; then
    echo "git pull in $DOEL ..."
    # de remote-URL altijd opnieuw zetten: een oudere clone kan een anonieme URL
    # in .git/config hebben staan, en dan vraagt git weer om een wachtwoord
    if ! { git -C "$DOEL" remote set-url origin "$URL" 2>/dev/null \
          && git -C "$DOEL" fetch --prune origin \
          && git -C "$DOEL" checkout -q "${REF:-main}" \
          && git -C "$DOEL" reset --hard "origin/${REF:-main}"; }; then
      echo "  bestaande clone werkte niet, opnieuw clonen ..."
      rm -rf "$DOEL"
    fi
  fi
  if [ ! -d "$DOEL/.git" ]; then
    echo "git clone $REPO -> $DOEL ..."
    rm -rf "$DOEL"
    git clone "${CLONE_ARGS[@]}" "$URL" "$DOEL"
  fi
else
  echo "geen git gevonden: download de zipball ..."
  API="https://api.github.com/repos/${REPO}/zipball${REF:+/$REF}"
  ZIP="$DOEL.zip"
  # python3 eerst: zit altijd in de HA-core- en AppDaemon-container en neemt de
  # Authorization-header correct mee naar de codeload-redirect. Anders curl.
  # Anders busybox-wget met basic auth (--header bestaat daar niet).
  if command -v python3 >/dev/null 2>&1; then
    MPC_API="$API" MPC_ZIP="$ZIP" \
    MPC_AUTH="${GITHUB_TOKEN:+${GIT_USER}:${GITHUB_TOKEN}}" python3 <<'PY'
import base64, os, urllib.request
req = urllib.request.Request(os.environ["MPC_API"], headers={"User-Agent": "pull_mpc"})
auth = os.environ.get("MPC_AUTH", "")
if auth:
    req.add_header("Authorization", "Basic " + base64.b64encode(auth.encode()).decode())
with urllib.request.urlopen(req, timeout=120) as r, open(os.environ["MPC_ZIP"], "wb") as out:
    out.write(r.read())
PY
  elif command -v curl >/dev/null 2>&1; then
    curl -fsSL ${GITHUB_TOKEN:+-H "Authorization: Bearer $GITHUB_TOKEN"} -o "$ZIP" "$API"
  else
    wget -q -O "$ZIP" ${GITHUB_TOKEN:+--user="$GIT_USER" --password="$GITHUB_TOKEN"} "$API"
  fi
  rm -rf "$DOEL"; mkdir -p "$DOEL"
  if command -v unzip >/dev/null 2>&1; then
    unzip -q "$ZIP" -d "$DOEL"
  else
    python3 -m zipfile -e "$ZIP" "$DOEL"     # geen unzip in de HA-core-container
  fi
  DOEL="$(echo "$DOEL"/*)"     # een zipball pakt uit in een submap
  rm -f "$ZIP"
fi

# ---------- token weer uit .git/config van de clone halen ----------
# De remote is hierboven met de token-URL gezet (elke run zet hem opnieuw, dus
# dit is veilig); na een geslaagde run mag de token niet in /tmp blijven liggen.
if [ -n "${GITHUB_TOKEN:-}" ] && [ -d "$DOEL/.git" ]; then
  git -C "$DOEL" remote set-url origin "https://github.com/${REPO}.git" 2>/dev/null || true
fi

# ---------- dashboard-repo (heatmind-dashboard) meepullen voor www/house ----------
# update_mpc.sh kopieert www/house hieruit naar www/community/heatmind-dashboard/www/house
# (de HACS-locatie waar heatmind-dashboard.js vandaan geladen wordt).
DASH_REPO="Kwabratseur/heatmind-dashboard"
DASH_DOEL="${TMPDIR:-/tmp}/mpc-pull-dash"
DASH_API="https://api.github.com/repos/${DASH_REPO}/zipball"
DASH_ZIP="${DASH_DOEL}.zip"
echo "dashboard-repo $DASH_REPO -> $DASH_DOEL ..."
if command -v python3 >/dev/null 2>&1; then
  MPC_API="$DASH_API" MPC_ZIP="$DASH_ZIP" \
  MPC_AUTH="${GITHUB_TOKEN:+${GIT_USER}:${GITHUB_TOKEN}}" python3 <<'PY'
import base64, os, urllib.request
req = urllib.request.Request(os.environ["MPC_API"], headers={"User-Agent": "pull_mpc"})
auth = os.environ.get("MPC_AUTH", "")
if auth:
    req.add_header("Authorization", "Basic " + base64.b64encode(auth.encode()).decode())
with urllib.request.urlopen(req, timeout=120) as r, open(os.environ["MPC_ZIP"], "wb") as out:
    out.write(r.read())
PY
elif command -v curl >/dev/null 2>&1; then
  curl -fsSL ${GITHUB_TOKEN:+-H "Authorization: Bearer $GITHUB_TOKEN"} -o "$DASH_ZIP" "$DASH_API"
else
  wget -q -O "$DASH_ZIP" ${GITHUB_TOKEN:+--user="$GIT_USER" --password="$GITHUB_TOKEN"} "$DASH_API"
fi
rm -rf "$DASH_DOEL"; mkdir -p "$DASH_DOEL"
if command -v unzip >/dev/null 2>&1; then
  unzip -q "$DASH_ZIP" -d "$DASH_DOEL"
else
  python3 -m zipfile -e "$DASH_ZIP" "$DASH_DOEL"
fi
rm -f "$DASH_ZIP"

echo
echo "update_mpc.sh draait vanuit $DOEL ..."
cd "$DOEL"
exec bash update_mpc.sh ${ARGS[@]+"${ARGS[@]}"}
