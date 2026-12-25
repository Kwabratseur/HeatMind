# Known limitations

These are boundaries of the design, not bugs. Bugs go to the
[issue tracker](https://github.com/Kwabratseur/HeatMind/issues).

**House and heating system**
- Built for **water-based heating with a heat pump** (air-to-water or ground-source) and a
  `climate` entity per room. Other heat sources (gas boiler, district heating, electric heaters)
  can be controlled as "thermostats only", but the COP, supply-temperature and tap-water parts do
  not apply.
- Rooms without a thermostat are **predicted, not controlled**. They need their own temperature
  sensor to be learned well.
- One heat pump and one supply temperature per house; separate heating groups (mixing valves) are
  modelled as one.
- Cooling only runs **above the dew point** (no condensation), unless you allow sub-dew cooling with
  fans running; there is no humidity control.

**Data and learning**
- The model needs history: at least a few days, about a week for a good fit. Right after install,
  or after a big change to the house, predictions are rough; HeatMind starts in shadow mode for
  that reason.
- Without a sensor for **solar gain through the windows**, the sun is estimated from the PV
  forecast and learned per room; rooms facing away from the panels are learned more slowly.
- Internal gains (people, appliances) are only as good as the power sensors you give it; they are
  capped (`internal_gains_max`) to protect the fit.
- The model fits the **heat demand**, not the heat pump's internal control. Defrost cycles, minimum
  run times and the heat pump's own heating curve are approximated.

**Planning**
- The plan looks 36 h ahead (up to 72 h when a cold snap, heatwave or expensive stretch is coming, and no further than your *Anticipation time*).
  Day-ahead prices end at the end of tomorrow; beyond that HeatMind predicts prices from wind, sun
  and time of day, which is less accurate.
- One price sensor. Grid tariffs with time-of-use or capacity components are not modelled
  separately (fold them into the price sensor if you can).
- Profile comparisons on the Goals page are one optimisation round from the active plan: small
  differences between profiles are indicative.
- Power-cut figures assume no heating at all and an even temperature drop; they are a guide, not
  a guarantee.

**Home Assistant**
- One HeatMind entry per house. Several houses on one Home Assistant work, but they do not share
  a heat pump.
- The full dashboard pages are separate HTML pages inside an iframe card; the native Lovelace
  cards cover the main controls and status.
- Names, forms and messages follow your Home Assistant language (English or Dutch). The choices of
  *Profile*, *Heating mode* and *Air quality* are Dutch words, and some entity ids are Dutch too:
  automations and the dashboard depend on them.
