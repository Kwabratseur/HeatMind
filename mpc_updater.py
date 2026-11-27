"""One-click GitHub update for the MPC package, running inside AppDaemon.

Pressing input_button.mpc_update (default) runs pull_mpc.sh, which pulls the
latest version from GitHub and installs it with update_mpc.sh. AppDaemon is
the right place for this: its container sees both the Home Assistant
configuration (mounted as /homeassistant) and its own apps folder (/config/apps),
unlike the HA core container, where a shell_command cannot reach the AppDaemon
apps folder at all.

All script output goes to the AppDaemon log, so a failed update explains
itself there. update_mpc.sh installs this app like every other .py file, so it
updates itself; after a successful run it also refreshes pull_mpc.sh at its
configured path with the version that was just pulled.
"""
import glob
import os
import shutil
import subprocess

import appdaemon.plugins.hass.hassapi as hass

DEFAULTS = {
    "button": "input_button.mpc_update",
    "script": "/homeassistant/mpc_verwarming/mpc/pull_mpc.sh",
    "ha_dir": "/homeassistant",   # HA-config zoals de AppDaemon-container die ziet
    "apps_dir": "/config/apps",   # de eigen apps-map van dit add-on
    "timeout": 900,
}


class Updater(hass.Hass):

    def initialize(self):
        self.cfg = {k: self.args.get(k, v) for k, v in DEFAULTS.items()}
        self.busy = False
        self.listen_state(self.on_button, self.cfg["button"])
        self.log(f"Updater luistert op {self.cfg['button']} "
                 f"(script: {self.cfg['script']})")

    def on_button(self, entity, attribute, old, new, kwargs):
        if self.busy:
            self.log("knop genegeerd: er draait al een update", level="WARNING")
            return
        self.busy = True
        # run_in draait de callback in een worker-thread; daar mag het subprocess blokkeren
        self.run_in(self.run_update, 0)

    def run_update(self, kwargs):
        try:
            cmd = ["bash", self.cfg["script"], "--yes",
                   "--ha-dir", self.cfg["ha_dir"],
                   "--apps-dir", self.cfg["apps_dir"]]
            self.log("MPC-update gestart: " + " ".join(cmd))
            r = subprocess.run(cmd, capture_output=True, text=True,
                               timeout=int(self.cfg["timeout"]))
            for line in (r.stdout or "").splitlines():
                self.log("[update] " + line)
            for line in (r.stderr or "").splitlines():
                self.log("[update] " + line, level="WARNING")
            if r.returncode == 0:
                self.log("MPC-update geslaagd")
                self._refresh_script()
            else:
                self.log(f"MPC-update MISLUKT (returncode {r.returncode})", level="ERROR")
        except Exception as e:  # noqa: BLE001 - alles moet de log halen
            self.log("MPC-update MISLUKT: " + str(e), level="ERROR")
        finally:
            self.busy = False

    def _refresh_script(self):
        """Ververs pull_mpc.sh op de vaste plek met de zojuist gepulde versie."""
        try:
            # bij een git-clone ligt hij direct in /tmp/mpc-pull, bij een zipball in een submap
            kandidaten = [p for p in glob.glob("/tmp/mpc-pull/pull_mpc.sh")
                          + glob.glob("/tmp/mpc-pull/*/pull_mpc.sh") if os.path.isfile(p)]
            if kandidaten:
                verse = max(kandidaten, key=os.path.getmtime)
                shutil.copy2(verse, self.cfg["script"])
                os.chmod(self.cfg["script"], 0o755)
                self.log(f"pull_mpc.sh op de vaste plek ververst (uit {verse})")
        except Exception as e:  # noqa: BLE001
            self.log("pull_mpc.sh verversen mislukt: " + str(e), level="WARNING")
