# AI usage disclosure — HeatMind (MoPreCont)

This file documents how artificial intelligence was used in the development of this
project, in the spirit of **EU AI Act Article 50** (transparency about AI involvement) and
common open-source practice (`AI_USAGE.md` / `NOTICE`). Last updated: 2026-12-01.

## 1. AI as a development tool

Development of this project was assisted by an AI coding agent: **Mistral AI "Vibe"**
(model `mistral-large-4-0`), running in a sandboxed environment. The agent wrote and edited
code, tests, documentation, CI configuration and this disclosure, and reviewed diffs.

## 2. Human oversight

- Every change is **reviewed and approved by the human maintainer** before it lands; the
  agent never commits, pushes or deploys on its own initiative without explicit approval.
- All code must pass the **offline test suite and CI** (`tests/`, GitHub Actions) before merge.
- Nothing is ever written to the maintainer's live heating system automatically: production
  updates happen only when the maintainer presses the update button and monitors the result.
- The agent had **no access to the live Home Assistant instance** except read-only state/log
  queries explicitly requested by the maintainer during debugging.

## 3. What the software itself is (and is not)

HeatMind/MoPreCont is **not an AI system** in the regulatory sense (EU AI Act Art. 2): the
controller is classical **system identification and model-predictive control** — a Kalman
filter and ridge regression fitted to the user's own sensor history, plus a linear-optimiser
plan. It runs **fully locally** in Home Assistant/AppDaemon. There is no foundation model, no
cloud inference, and no training on user data. The only optional external call is the
user-configured Solcast API (solar forecast); telemetry/analytics are **off** and no data
leaves the user's network otherwise.

## 4. Data protection & privacy

- No personal data, credentials or private configuration were sent to the AI model during
  development of the public repository. The repository history was **audited and scrubbed**
  before being made public (see `PUBLIC_FLIP.md`): no tokens, no personal house data, no
  screenshots, generic author identity.
- The live installation keeps its own `apps.yaml` / `huis.yaml`; the update scripts never
  overwrite them (see `PUBLIC_FLIP.md` §2).

## 5. Intellectual property & license

The project is licensed under **MIT** (`LICENSE`). Note: in several jurisdictions
purely AI-generated output may not be copyrightable; the project as a whole is a
human-directed work (architecture, review, decisions) with AI-assisted contributions, and is
distributed under the MIT license regardless. By contributing, you agree your contributions
are MIT-licensed as well.

## 6. Reporting

Questions or concerns about AI use in this project: open an issue at
<https://github.com/Kwabratseur/HeatMind/issues>.
