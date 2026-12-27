# Battery control requirements and compliance

This page is the checklist for battery planning and actuation. The generic compiler in `moprecont`
must satisfy the **G** requirements for every inverter. A device profile, such as the Deye profile
below, maps those generic commands to the inverter and Home Assistant without putting brand-specific
registers or entity names in the compiler.

The compliance notes are from the Cende reproduction on 2026-12-18. They are intentionally specific
about evidence: a green status requires a test or a live read-back, not only a plausible code path.

## Generic requirements

| ID | Requirement | Compliance / evidence |
|---|---|---|
| G1 | Use one sign convention throughout the plan: battery power positive = charge, negative = discharge; grid power positive = import. A device adapter performs any sign conversion. | Implemented in `moprecont` and the HeatMind battery mapping. |
| G2 | Compile the step containing `now` and the complete following device day (24 h from the current segment's start). Keeping an earlier slot start may never shorten that horizon or discard future charge/discharge actions. | **Regression-green:** the horizon is computed from the unmodified current segment before `keep` is applied. The late-evening reproduction retains the post-midnight grid-charge segments; deployment must read those slots back under D10. |
| G3 | Emit at most N slots with unique, ascending local start times. Each slot runs until the next slot; the active slot is determined from the local time, including across midnight. | **Regression-green for ordinary days:** future starts round up, duplicate daily starts cannot displace the current segment, and midnight/active-index tests pass. Repeated/nonexistent DST times remain open under D9. |
| G4 | `keep` is only a write-reduction optimisation. It may preserve a start only while the same action continues and only if the resulting table still selects the correct active slot. Otherwise recompile without `keep`. | **Implemented and regression-tested:** HeatMind supplies `keep_action`; changed actions and invalid active-slot candidates fall back to the unmodified plan. |
| G5 | Map actions consistently: `charge_grid` → grid charge allowed; solar `charge`, `discharge`, `sell` and `hold` → no grid charge. Hold has zero discharge limit. Discharge/sell use the configured discharge limit and SOC target/floor. | Implemented in `slot_values`; covered by `test_drivers.py`. |
| G6 | Merging to N slots must protect the current action and must not silently eliminate every grid-charge or sell action. If the hardware cannot represent the plan, expose the limitation instead of silently writing a different plan. | **Partial:** charge/sell merge priority and current-slot protection are tested. A finite daily table can still clip conflicting rolling-horizon actions; device-specific read-back and an explicit limitation diagnostic remain required. |
| G7 | Keep brand-specific entity names, register semantics, units and sign conventions out of the generic compiler. | Implemented by the driver/adapter split; retain this boundary in fixes. |
| G8 | Write only when control is enabled and the entity is available. Clamp to entity limits, write only changes, and preserve the direction-change dwell and backup-mode inhibit. | Implemented in HeatMind actuators; covered by the HACS battery tests. |
| G9 | Follow checking uses the action expected from the **actual active device slot**, not an unrelated plan average. Wrong direction and failure to charge are failures; physically impossible full/floor commands are exempt, and so is a slot that ended or reached its SOC target before the check. | **Regression-green for the reproduced index error:** the active local-time slot now supplies the action used by HeatMind's follow check. Since v1.53.1 it judges the best the battery did since the previous cycle (sampled every minute), not only the moment of the check. Deployment must confirm actual inverter read-back and follow behavior under D10. |
| G10 | Preserve safety floors, EV/flex reserves, backup behaviour, temperature/power derating, main-fuse limits and export restrictions independently of slot compilation. | Implemented in the engine/actuators; run the existing battery safety tests after compiler changes. |
| G11 | Publish enough diagnostics to compare plan and device: active index/start/action, grid-charge flag, SOC target, power limit, writes, skipped entities and read-back failures. Keep planned savings separate from measured savings. | **Partial:** the preview exposes every slot and the active index, but active start/action, inverter read-back and measured-versus-planned savings diagnostics still need deployment work. |
| G12 | An incomplete or conflicting device mapping must produce an explicit skipped/error result. Never silently omit a configured charge-source or power mapping, and never run two writers against the same inverter settings. | Partial: optional slot mappings can be skipped without a prominent error. |
| G13 | Treat `max_w` and `max_discharge_w` as AC inverter limits. Convert AC grid input to stored DC energy with `eta` while charging, and stored DC energy to AC output with `eta` while discharging. Apply taper/derating independently and never round a small limit up to a forced 0.1 kWh step. | **Implemented in moprecont ≥ 1.15 and regression-tested through HeatMind's config mapping.** The UI labels and setup guide state the AC/DC boundary explicitly. |

## Deye / Home Assistant profile

The live device reports the low-voltage three-phase `SG0*LP3` family. The exact rating-plate model,
firmware and installed Deye integration must be recorded before applying model-specific limits; the
generic requirements above do not depend on that identification.

References: [Deye SUN-(5-12)K-SG04LP3-EU user manual](https://www.deyeinverter.com/deyeinverter/2026/01/30/%E3%80%90B%E3%80%91Manual_SUN-5-12K-SG04LP3-EU_20260130_en.pdf)
and the documentation of the installed HA Deye integration. The manual states, among other things,
that TOU must be enabled for battery discharge when grid is present, that battery power is negative
while charging and positive while discharging, and that slot power is a maximum permitted discharge
power.

| ID | Requirement | Compliance / evidence |
|---|---|---|
| D1 | Enable the inverter's Time-of-Use function and select the intended day profile. Without TOU, the Deye may not discharge from the battery while grid is present. | Live: the TOU day profile was set to `Week`. |
| D2 | Keep all six program start times unique and ascending. A program ends when the next program starts; midnight wraps to program 1. | **Regression-green after G2/G3:** the compiled table has unique ascending starts and the correct active index in the reproduction. Read back all six programs after deployment. |
| D3 | Set each program's charge source explicitly. `Grid` is required only for a planned grid-charge segment. `Disabled` is correct for discharge, sell, solar-only charge and hold; it does not prohibit discharging to the program SOC target. | **Regression-green:** the late-evening test writes `Grid` for the retained grid-charge slot and keeps discharge/hold at `Disabled`. Deployment must read back all six programs under D10. |
| D4 | Use the SOC target entities only when battery operation is capacity/SOC based; use voltage targets in voltage mode. | Live: battery operation was `Capacity`, so the per-program SOC target is applicable. |
| D5 | Treat `program_n_power` as a positive maximum discharge limit in watts, not as a signed power setpoint. Hold writes 0; never exceed the configured inverter/BMS/battery limit. | Live discharge slots were 14000 W. This explains high instantaneous power despite a lower average plan power; it is not itself a sign error. |
| D6 | For grid charging, set both the per-program `Grid` flag and the master grid-charge switch on. Grid charge current is limited by both the grid-charge current and the battery max-charge current; convert W to A using the measured battery voltage and clamp to the allowed range. | **Regression-green:** the reproduction writes the `Grid` option and turns the master switch on; existing current conversion/clamping tests remain green. Deployment must read back the Grid option, master switch and current under D10. |
| D7 | Convert Deye measurements to HeatMind's convention: Deye positive = discharge, negative = charge, therefore `charge_positive = false` for this mapping. | Consistent with the manual and the observed SOC/power history. |
| D8 | Use zero-export mode for cover/hold and an export-allowed mode for sell. Coordinate Grid Peak Shaving and export limits with the planned action. | Live non-sell state was Zero Export To CT with peak shaving on; existing sell-mode tests must remain green. |
| D9 | Keep HA, the inverter clock and the slot compiler in the same local timezone and use the correct weekday profile. Handle nonexistent and repeated local times explicitly during DST transitions. | **Open:** timezone/weekday deployment checks are still required. DST fuzzing found ambiguous repeated autumn times; a daily time-only table cannot prove the correct occurrence without device-specific behavior. |
| D10 | Enable the required HA write entities, avoid concurrent writers, and verify the value read back from the inverter. An HA service call without a matching read-back is not proof of actuation. | Since v1.53.2 HeatMind compares every minute: a setting that is back at the value from before the write was lost and is sent again (at most 3 times per cycle, not while it does not fit the main fuse), counted in `battery_rails.battery_resent`. Any other value is left to the next cycle. Deployment gate: read back the actual inverter values and retain the diagnostic evidence. |
| D11 | Reconcile Deye battery/grid measurements with the independent grid meter before using them for control or savings. Document sign and CT placement. | **Attention:** Deye grid power and the independent import/export meter were inconsistent in the examined window. |

## Required regression scenarios

1. A late-evening plan with an old retained start and grid charging after midnight retains the full
   horizon, emits a `Grid` slot and selects the slot that is actually active at `now`.
2. The same scenario at both sides of midnight, with high uncertainty and with fewer segments than
   available slots.
3. A retained start whose action changed is rejected; an unchanged valid plan remains quiet.
4. Deye mapping writes `Grid` only to grid-charge programs, `Disabled` to discharge/hold programs,
   and turns the master grid-charge switch on exactly when at least one program needs it.
5. Existing power, reserve, sell/export, fuse, full/floor follow-check and backup tests remain green.
6. Future starts cannot round backwards into the current slot; duplicate daily starts preserve the
   current action; one-slot and excessive-protection merges cannot crash.

## Verification

- CI installs the exact `moprecont` pin from `custom_components/mpc_heating/manifest.json`, then runs
  every offline test script, the drop-one and time-travel matrices, and the real Home Assistant tests.
- `tests/test_hacs_battery_tou.py` covers the full slot horizon, active-slot selection, changed versus
  unchanged `keep_action`, and the Deye `Grid` write. `tests/test_hacs_battery.py` covers the mapped
  AC charge/discharge limits, efficiency in both directions, and limits below one energy step.
- The moprecont 1.18 dynamic-programming vectorisation is compared against 1.17 on identical cases,
  including ties and infeasible plans. AC/DC limit behavior is intentionally different from 1.14 and
  is tested separately rather than hidden in that equivalence check.
- Deployment is complete only after the D10 device read-back and D11 meter reconciliation. Repeated
  or nonexistent local times during DST remain an explicit D9 limitation, not a claimed pass.
