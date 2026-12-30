"""mpc.json, live.json and model.json: the mapping lives in moprecont, shared with HeatMind Lab and the simulator.

Until 1.54 this was a second copy, and the two drifted apart: a simulated house could show what a real one did not.
Now a page sees the same fields wherever its data comes from. Writing the files happens in the coordinator."""
from moprecont.publish import (  # noqa: F401
    RING_MAX_AGE_S,
    SCHED_HIST_MAX,
    battery_sched_hist,
    learning_payload,
    live_json_payload,
    live_now_values,
    model_json_payload,
    mpc_json_payload,
    network_payload,
)
