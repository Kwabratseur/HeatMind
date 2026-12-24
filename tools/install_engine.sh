#!/bin/sh
# Installs the MPC engine: the version pinned in manifest.json. Some servers of pypi.org go on giving the old list of
# versions for up to ten minutes after a release, so a version that is not found is tried again for that long.
engine=$(python3 -c "import json; print(json.load(open('custom_components/mpc_heating/manifest.json'))['requirements'][0])") || exit 1
for pause in ${ENGINE_PAUSES:-0 30 60 120 180 240}; do
  sleep "$pause"
  pip install "$engine" && exit 0
done
echo "$engine cannot be installed: is that version published?"
exit 1
