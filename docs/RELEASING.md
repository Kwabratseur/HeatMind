# Releasing — hoe HACS versies ziet (geleerde les 2026-12-01)

**HACS mechanisme:**
- *geïnstalleerde versie* = `version` in `custom_components/mpc_heating/manifest.json` op de host;
- *beschikbare versie* = de **laatste GitHub release/tag** als die bestaan (deze repo heeft `v1.0.0`), anders het manifest op de default branch.

**Gevolg:** alleen het manifest bumpen is niet genoeg — zonder nieuwe tag blijft HACS de oude release tonen en is er geen update-knop. Daarom altijd:

```
bash tools/release.sh 1.0.2
```

dat doet: manifest `version` bump → commit → `git tag v1.0.2` → push branch + tag. `release.yml` (on tags `v*`) bouwt daarna automatisch de release met `mpc_verwarming.zip`.

**Checklist bij elke release:**
1. `for t in tests/test_*.py; do python3 "$t"; done` groen + CI groen op `release`.
2. `bash tools/release.sh <major.minor.patch>` (semver; bugfix = patch omhoog).
3. Wacht tot de GitHub-release Verschijnt (Actions → Package, tag `vX.Y.Z`) met asset `mpc_verwarming.zip`.
4. In HACS: HeatMind → Update → herstart HA → bij custom integrations daarna zelf toevoegen via Apparaten & services → Integratie toevoegen.
5. Verifieer op de host: manifest in `/config/custom_components/mpc_heating/manifest.json` = nieuwe versie; log geen import-fouten (`Unexpected exception importing platform ...` in Settings → System → Logs is de tell-tale bij een kapotte config_flow — zie `tests/test_hacs_imports.py`).

**Niet doen:** tags force-pushen (branch protection blokkeert dat hier); bij een foute tag: verwijder release+tag in de GitHub-UI en maak een nieuwe patch-versie.

Zie ook `AI_USAGE.md` (AI-disclosure) en `PUBLIC_FLIP.md` (privacy) — bij een public release).

---

## Twee repos, één release-ritme (2026-12-03)

HeatMind (deze repo, branch `release`) en **heatmind-dashboard** (UI, branch `main`) horen bij
elkaar en releasen in stap:

- **HeatMind:** vibe-branch → PR → merge `--no-ff` naar `release` → annotated tag `vX.Y.Z`
  (`release.yml` bouwt `mpc_verwarming.zip`). In HA: `update.install` met expliciete
  `version` werkt vóór HACS pollt; **na een custom-integration update is een HA-restart
  verplicht** (config-entry reload laadt geen Python-modules opnieuw).
- **heatmind-dashboard:** `bash tools/release.sh X.Y.Z` (commit → push main → tag `vX.Y.Z`).
  Frontend-only: géén HA-restart, wel cache legen/herladen (of `?v=`-bump in de resource-URL).
- Na elke release: verifiëren in HA (sensoren `source: mpc_heating (HACS)`, health level,
  bron-badge `vX.Y.Z` in de page-kaart) en loggen in de kennisbasis.

## Huidige stand (2026-12-03)

- HeatMind **v1.16.2** (branch `release`), dashboard **v1.6.10** (branch `main`) — beide live.
- PR-flow: vibe-branch → draft PR (`--base release` / `--base main`) → in deze Vibe-omgeving is
  `gh pr merge` niet toegestaan → lokaal `git merge --no-ff` naar de base + push.
- Dashboard-release: vergeet de handmatige bump van `window.__heatmindDashV` in
  `heatmind-dashboard.js` niet (bron-badge + iframe-cache-buster; v1.6.0 vergat dit, v1.6.1 fixt het).
- HA: `update.install` met expliciete `version` werkt vóór HACS' poll; daarna **altijd
  `homeassistant.restart`**.

## Automatic merge and release (since v1.25)

- A pull request with the label **`automerge`** merges itself once it is out of draft and the
  `tests` workflow is green (`.github/workflows/automerge.yml`). Forks are never merged automatically.
- Every merged pull request into `release` is released by `.github/workflows/autorelease.yml`:
  the version is the PR's own manifest bump if it raised it, otherwise the last tag + 1 (patch).
  Labels: `release:minor`, `release:major` choose the step; `no-release` skips the release.
  The workflow bumps `manifest.json`, commits to `release`, tags `vX.Y.Z`, builds
  `mpc_verwarming.zip` and creates the GitHub release. `tools/release.sh` still works for manual releases.
