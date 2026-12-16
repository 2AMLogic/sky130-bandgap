# sim/startup-time-post-layout/

See [`sim/README.md`](../README.md) for the harness; this file carries the per-bench description and record history.

## Standing result on layout record `20261215-112700-c25182b6` (issue #315, item 4)

Record [`records/20261216-122308-ae4c8352`](records/20261216-122308-ae4c8352.md)
(supersedes `20261124-181351-d436ab4c`) — measured on layout record
`20261215-112700-c25182b6`, the DR-022 eleven-device cell named by
`reports/LATEST` (GDS SHA-256 `bbc68720a98d…`, combined LVS report
`status: match`). It reuses the parasitics snapshot the PSRR bench extracted
from that GDS (`sim/psrr-dc-post-layout/parasitics-snapshot/20261215-112700-c25182b6-pdk/`,
`52318dd5…`, 819 R + 158 C, `parasitics.model_revision` 4). **Overall: FAIL
44/45.** The superseded record read FAIL 30/45.

`vref_final` 1.1361–1.1865 V and `gdrv_final` 1.588–2.605 V at all 45 corners:
the drawn cell reaches and holds its operating point everywhere, and the
degenerate-state guards pass 45/45. `t_start_ms` is 0.075–0.691 ms at 44
corners. The one miss is **`sf, −40 °C, 2.97 V` at 1.4075 ms** against the
1 ms limit.

**That corner is a per-corner regression, disclosed rather than netted
against the 14 gains.** It passed on both six-device layouts: 0.085 ms on the
thin-oxide record `20261113-111050-7efdcf3b` (PASS 45/45) and 0.096 ms on the
superseded thick-oxide record. Every 2.97 V, −40 °C corner except `fs` is
slower than on the thick-oxide six-device cell:

| corner, 2.97 V, −40 °C | `t_start_ms`, `20261124-181351-d436ab4c` | this record |
| --- | ---: | ---: |
| tt | 0.1625 | 0.3425 |
| ss | 0.3661 | 0.6914 |
| ff | 0.1075 | 0.2439 |
| sf | 0.0958 | **1.4075** |
| fs | 0.2467 | 0.1458 |

The 14-corner gain is at 125 °C: all fifteen 125 °C corners failed on the
six-device cell (14 never crossed the threshold and read the 1 s sentinel,
`vref_final` 0.920–0.947 V) and all fifteen pass here, 0.075–0.215 ms.

**Cause of the miss: the `GDRV` net's parasitic capacitance.** A single-corner
local probe of this deck (the record's own
[`netlist-snapshots/20261216-122308-ae4c8352.spice`](netlist-snapshots/20261216-122308-ae4c8352.spice),
`sf`, −40 °C, 2.97 V, 100 µs ramp, 1.08 V threshold) reproduces the fleet's
1.4075 ms, then removes one parasitic class at a time:

| body | `t_start_ms` | `vref_final` |
| --- | ---: | ---: |
| as extracted (819 star arms, 380 capacitors) | 1.4075 | 1.18614 V |
| 819 star arms ideally shorted, capacitors kept | 1.3875 | 1.21703 V |
| arms shorted, every capacitor except `GDRV`'s | 0.7825 | 1.21681 V |
| arms shorted, only `GDRV`'s capacitors, as extracted | 1.0675 | 1.21733 V |
| arms shorted, only `GDRV`'s capacitors, at half value | 0.8064 | 1.21659 V |
| arms shorted, only `GDRV`'s capacitors, at quarter value | 0.7025 | 1.21644 V |
| arms shorted, no parasitic capacitors | 0.6125 | 1.21680 V |

Series resistance is not the cause: shorting all 819 arms moves the start by
0.02 ms. The capacitors are: with none, the cell starts in 0.61 ms; with
`GDRV`'s alone it already misses the limit. `GDRV` carries 237.9 fF to `VSS`
and coupling to `VDD` (99.5 fF), `VSS` (75.1 fF), `PN` (33.4 fF), `VOUT`
(13.2 fF) and four smaller nets, the largest net capacitance in the
extraction. No other net's capacitors alone take the start past 0.74 ms
(`NE` 11.1 fF → 0.7325 ms, `NG` 15.6 fF → 0.7013 ms, every other net ≤
0.631 ms).

As extracted, the trajectory shows a slow release, not a late glitch. At the
end of the 100 µs ramp VREF is 0.70 V with `GDRV` at 2.92 V (the PMOS power
devices off) and the level flag at `FL` high, `FH` low. VREF decays to 0.55 V
over the next 0.9 ms while `GDRV` stays near `VDD`; `GDRV` then falls (2.53 V
at 1.0 ms, 1.82 V at 1.4 ms), VREF crosses 1.08 V at 1.41 ms, and by 1.6 ms
the flag has flipped (`FL` 0.02 V, `FH` 2.97 V) with VREF at its final value.

**Not reconciled here.** `sim/startup-ramp`'s schematic record
`20261215-031003-e2b3227c` passes the same corner at `t_start_s` 0.430 ms and
`t_start_f` 0.590 ms. That bench ramps in 1 ms or 1 µs from `uic` and times
from `VDD` = 2.90 V to `VREF` = 1.05 V; this deck ramps in 100 µs and times
from t = 0 to `VREF` = 1.08 V. The probes above are single-corner orientation
on the dispatch host's ngspice-47, not evidence; the record is.

## Previous standing result on the thick-oxide layout record (issue #621), superseded

Record [`records/20261124-154028-39a20d81`](records/20261124-154028-39a20d81.md)
(supersedes `20261113-111050-7efdcf3b`) — measured on layout record
`20261121-082021-3f43042b` (#620's thick-oxide GDS, store-backed, resolved through
its artifact manifest). This is the first startup-time record on the PDK-bound
snapshot path: LATEST no longer names `20260923-070209-dbd57a9`, so the
klt-0.5.0 legacy-snapshot exception did not fire, and the record shares the
campaign's single snapshot (pex spice sha256 `b4e37d42…`) with the other six
benches. **Overall: FAIL 45/45.** `t_start_ms` 0.080–0.388 ms with
`vref_final` 2.579–3.505 V: the "startup time" is the unregulated output
riding the supply ramp through the 1.08 V crossing, not a regulation
acquisition — read against the root cause below, these numbers do not
characterize startup of a working reference.

The dominant cause is the record's incomplete VDD routing, not the oxide
geometry: its `bus-summary.json` states `VDD` has 2 drawn components (the
inter-block table marks VDD `routed: NO`), and the extraction strands
`amp_pmirr` n-well/gate fingers and 11/16 `amp_cc` VDD-spine fingers on
floating islands, so the error amplifier cannot regulate. A DC repair probe
(islands tied to VDD) moves `vref_27` 3.06 → 1.00 V at tt/27 °C/3.30 V,
confirming causality. The layout-side fix is tracked in #669; the flavour
gate on this snapshot is clean (19 nfet + 54 pfet `g5v0d10v5` wrappers).

## Experiment description and record history

Moved verbatim from the "Experiments that do not go through the corner runner" table in `sim/README.md` (issue #339). The newest entry under `records/` is authoritative for the current verdict; the text below was written when the cited records were current.

**Post-layout (`provenance: extracted`) re-run of `sim/startup-time`'s supply-ramp startup-time claim (issue #16)**, same extracted-layout DUT body as the four rows above, wrapping `sim/startup-time/testbench/tb_vref_startup.sch` unmodified. Runs the FULL 45-point matrix (nothing swept inside the deck, so no axis is collapsed) — the LAST of the five spec lines issue #16's "full #11 testbench suite" Acceptance Criteria bullet enumerates. **`Overall: PASS`, 45/45 since issue #285** (`20260923-070906-dbd57a9`): the composed cell now DRAWS `design/startup_injector.sch`, so this bench's post-layout DUT is core+injector while the schematic-level bench it wraps stays the bare core. The two halves therefore measure different circuits on purpose — `t_start` 0.0678–0.1818 ms against the < 1 ms budget and `gdrv_final` 1.598–2.611 V at every corner (the degenerate all-off state parks GDRV at VDD, so this is the drawn injector evicting it). Its earlier records read `Overall: FAIL`, 45/45, the pre-existing expected FAIL of a composed cell that shipped no injector; those records remain valid for the layout record each names

## This bench still measures the klt-0.5.0 extraction (disclosed, deliberate — 2026-11-15, issue #560)

Layout record `20260923-070209-dbd57a9` now has **two** committed parasitics snapshots:
the klt-0.8.0 one under `sim/output-voltage-tc-post-layout/parasitics-snapshot/` and this
bench's own klt-0.5.0 one under `parasitics-snapshot/`. `resolve_parasitics_snapshot`
returns a bench's **own** local snapshot at step 1, before the step-2 sibling glob that
sorts `output-voltage-tc` first — so a plain re-run of this bench re-measures its own
**0.5.0** extraction and would look completely successful while the module's
"every post-layout record for a layout record measures the same extracted netlist"
invariant stays violated for it. Issue #560 therefore re-ran the other five post-layout
benches onto the 0.8.0 extraction and deliberately left this one where it is:

- its newest record (`records/20261113-111050-7efdcf3b`) resolves `source: local` at
  `total_resistance_ohm` 234 007.2692 — the 0.5.0 figure — and stays the append-only
  evidence of what was measured;
- moving it would need either a committed-snapshot overwrite (forbidden, `sim/` is
  append-only) or a new resolver override flag (an unrequested mechanism);
- it is bound to no ratified spec row (`signoff/README.md` lists the `startup-time*`
  benches among those outside the envelopes), so no graded claim depends on it; and its
  dual dialect is what `sim/tests/test_post_layout_resistor_dialects.py` exists to pin.

So: **every other post-layout bench now measures the klt-0.8.0 extraction of this layout
record; this bench alone still measures klt-0.5.0, on purpose, and this paragraph is the
disclosure.** A future issue can retire the divergence properly (fresh snapshot on a new
layout record, or a sanctioned resolver override); neither belongs to #560.
