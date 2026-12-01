#!/usr/bin/env bash
# tools/release.sh <version>   — bijv:  bash tools/release.sh 1.0.2
#
# HACS version-mechanisme (belangrijk!):
#   - "geïnstalleerde versie" = manifest.json "version" van de bestanden in /config/custom_components
#   - "beschikbare versie"  = de laatste GitHub RELEASE/tag (als releases bestaan), anders manifest op default branch
# Dus een release is ALWAYS: manifest version bump + git tag vX.Y.Z + push (release.yml bouwt dan mpc_verwarming.zip).
# Zonder tag zie je in HACS geen update, ook al staat het manifest hoger.
#
# Stappen dit script: manifest bumpen -> commit -> tag v<version> -> push branch + tag.
# Daarna: in HACS zie je de update; herstart HA na update.
set -euo pipefail
V="${1:?usage: bash tools/release.sh <version, bijv 1.0.2>}"
cd "$(dirname "$0")/.."
case "$V" in v*) V="${V#v}";; esac
sed -i "s/\"version\": \"[^\"]*\"/\"version\": \"$V\"/" custom_components/mpc_heating/manifest.json
grep '"version"' custom_components/mpc_heating/manifest.json
git add custom_components/mpc_heating/manifest.json
git -c commit.gpgsign=false -c user.name="Kwabratseur" -c user.email="Kwabratseur@users.noreply.github.com" \
    commit -q -m "release v$V (manifest version bump)"
git push origin release   # push branch FIRST, then tag the pushed HEAD (a tag must never point at a pre-rebase commit)
git -c tag.gpgsign=false -c user.name="Kwabratseur" -c user.email="Kwabratseur@users.noreply.github.com" tag -a "v$V" -m "HeatMind v$V"
git push origin "v$V"
echo "OK: tag v$V gepusht — release.yml bouwt nu de release (mpc_verwarming.zip)."
echo "HACS -> HeatMind -> Update verschijnt als v$V; daarna HA herstarten."
