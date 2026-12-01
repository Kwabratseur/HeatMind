"""Vendored pure-numpy core of the MPC (from the AppDaemon app, unchanged except imports).

mpc_core: thermal network model, Kalman estimator, optimiser, simulation.
mpc_learn / mpc_trust: online learning and trust gating (both import mpc_core; the
try/except keeps them importable both as a package and standalone in the offline tests).
"""
