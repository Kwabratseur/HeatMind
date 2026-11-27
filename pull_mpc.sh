#!/usr/bin/env bash
# pull_mpc.sh — de nieuwste MPC-code uit GitHub halen en meteen installeren via update_mpc.sh
#
# Gebruik (op de Home Assistant-host, of een shell met toegang tot de HA-config):
#     bash pull_mpc.sh                     # clone/pull + update_mpc.sh (interactief)
#     bash pull_mpc.sh --dry-run            # zelfde, maar update_mpc.sh past niets aan
#     bash pull_mpc.sh --yes --no-regen     # alle update_mpc.sh-opties gaan 1-op-1 door
#     bash pull_mpc.sh --ref v28.4.1        # een specifieke tag of branch uitchecken
#     GITHUB_TOKEN=github_pat_... bash pull_mpc.sh
#                                        # privé-repo: fine-grained token met "Contents: read"
#
# Zonder git wordt de zipball van de default branch gedownload en uitgepakt.
# NB: bij een clone met token blijft de token-URL in .git/config van de clone-map
# staan; gebruik een read-only fine-grained token en gooi de map afterwards weg,
# of clone anoniem zodra de repo publiek is.

set -euo pipefail

REPO="Kwabratseur/home-heating-mpc"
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

if command -v git >/dev/null 2>&1; then
  AUTH=""
  [ -n "${GITHUB_TOKEN:-}" ] && AUTH="${GITHUB_TOKEN}@"
  URL="https://${AUTH}github.com/${REPO}.git"
  CLONE_ARGS=(-q)
  [ -n "$REF" ] && CLONE_ARGS+=(--branch "$REF")
  if [ -d "$DOEL/.git" ]; then
    echo "git pull in $DOEL ..."
    git -C "$DOEL" fetch --prune origin
    git -C "$DOEL" checkout -q "${REF:-main}"
    git -C "$DOEL" reset --hard "origin/${REF:-main}"
  else
    echo "git clone $REPO -> $DOEL ..."
    rm -rf "$DOEL"
    git clone "${CLONE_ARGS[@]}" "$URL" "$DOEL"
  fi
else
  echo "geen git gevonden: download de zipball ..."
  API="https://api.github.com/repos/${REPO}/zipball${REF:+/$REF}"
  ZIP="$DOEL.zip"
  curl -fsSL ${GITHUB_TOKEN:+-H "Authorization: Bearer $GITHUB_TOKEN"} -o "$ZIP" "$API"
  rm -rf "$DOEL"; mkdir -p "$DOEL"
  unzip -q "$ZIP" -d "$DOEL"
  DOEL="$(echo "$DOEL"/*)"     # een zipball pakt uit in een submap
  rm -f "$ZIP"
fi

echo
echo "update_mpc.sh draait vanuit $DOEL ..."
cd "$DOEL"
exec bash update_mpc.sh ${ARGS[@]+"${ARGS[@]}"}
