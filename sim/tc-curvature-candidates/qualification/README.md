# mixed-r1 qualification: invalid sweep samples and the xhigh-poly resistor TC

Issue #958. Evidence for the `mixed-r1` candidate of
[DR-026](../../../spec/decision-records/DR-026-tc-correction-screen-three-candidates-none-clears-row-3a-as-measured.md):
a replay of its pinned TC sweep with per-sample circuit checks, exact-point
attempts on every invalid sample, and an independent check of the
`sky130_fd_pr__res_xhigh_po` temperature coefficient the compensation rests
on. Nothing here edits the tracked core, the layout, the ratified limits, a
historical record or the signoff method.

## Disposition

**`mixed-r1` stays unqualified.** Two independent reasons:

1. Seven samples of the pinned sweep return an alternative, non-physical DC
   solution that ngspice accepts as data. Three are recovered at the pinned
   tolerance at their exact temperature, two only at `reltol` 1e-3, and two
   by no recipe. Twelve of 45 corners therefore make no TC claim
   (`records/20261220-045550-9e1f89d7-mixed-r1-qualification-check.md`).
2. The simulated correction rests on a flat xhigh-poly body. The model card
   gives that body about −2,470 ppm/°C; ngspice does not apply it because the
   body is a voltage-dependent behavioural resistor. With the card's
   coefficient in place of the PDK unit the candidate's box TC at `tt` /
   3.30 V is 648 ppm/°C, not 34
   (`records/20261220-045205-9e1f89d7-mixed-r1-xhigh-resistor-tc.md`).

No PSRR or startup check was run (the matrix and the resistor evidence do not
qualify the candidate), and no signoff-method change is proposed.

## Tools and provenance

| Record | Where it ran | What it holds |
|---|---|---|
| [20261220-043645-…-qualified-forward-output-voltage-tc](../records/20261220-043645-9e1f89d7-mixed-r1-qualified-forward-output-voltage-tc.md) | batch fleet, 45 corners | the pinned `dc temp -40 125 11` sweep on the committed snapshot, with 10 circuit quantities per sample |
| `20261220-045527-…-qualification-probes` | dispatch host, 7 ngspice processes | every invalid sample replayed at its exact temperature with 9 single-analysis recipes |
| `20261220-045550-…-qualification-check` | derived | per-sample status and grade for the 15 distinct sweeps |
| `20261220-045006-…-qualification-control` | dispatch host, 1 process | the stock core at `tt` / 3.30 V: a valid branch that fails the TC limit |
| `20261220-045205-…-xhigh-resistor-tc` | dispatch host, 4 processes | the resistor unit at four biases in `tt`, `ll`, `hh` with three controls, and the compensation sensitivity |

All local decks, logs and `wrdata` files are under `probes/<record id>/`.
ngspice-47, open_pdks `f6eeac7` (installed commit matches `sim/pdk.json`).

The forward replay reproduces the original screen
[20261219-223436-efe6d058](../records/20261219-223436-efe6d058-mixed-r1-output-voltage-tc.md):
all nine screen measurements agree at every corner (relative difference 0),
and the 11 clean sweeps' TC rebuilt from the per-sample values meets the
bench's own `tc_ppm` within 0.002 ppm/°C. klt reports each sample to seven
significant digits (about 1 µV), which is that residual.

## What the pinned sweep returned

The sweep is the same deck at every outer temperature, so the 45 corners are
15 distinct sweeps. Twenty-one corner-samples in 12 corners are off the
intended branch:

| Sweep | Off-branch samples (°C) | Reading in the pinned sweep |
|---|---|---|
| `tt`, 2.97 V | −40 | −978.144 V, 3,525.92 µA out of the supply |
| `sf`, 2.97 V | 4 | −461.107 V, 3,762.65 µA |
| `ss`, 2.97 V | 92, 103, 114, 125 | 4.131 V falling to 4.084 V, 3,433–3,437 µA **into** the supply |
| `ss`, 3.30 V | −18 | −46.893 V, 4,256.69 µA |

The `ss` / 3.30 V sample was unprobed before; it is the sweep's third point.

## Branch checks

A sample is on the intended branch when five circuit properties of the
regulated Kuijk core hold. None references a screen limit; each threshold sits
between the regulated state (measured over the 720 on-branch samples of the
replay) and the alternative solutions.

| Check | Regulated state | Threshold | Alternative solutions |
|---|---|---|---|
| `rails`: VREF, VA, VB, VBQ inside [−0.05 V, VDD + 0.05 V] | 0.4715–1.2147 V | 50 mV outside the rails | −4.46·10⁸ V to +415 V |
| `supply_delivers`: supply current positive out of V1 | 19.65–33.87 µA | > 0 | −3,437 µA (`ss`, 2.97 V) |
| `loop_balanced`: error-amp input gap abs(VA − VB) | 0.091–0.189 mV | ≤ 5 mV | 375–415 V |
| `legs_equal`: the three leg currents agree | within 0.029 % | within 2 % | 3,524.72 / −0.0078 / 3,524.72 µA |
| `pnp_forward`: VA and VBQ in (0.2, 1.2) V and 0 < VA − VBQ < 0.2 V | 0.4715–0.8370 V, 48.7–82.0 mV | as stated | VBQ = 0.887 V with VA at −461 V |

The batch replay evidences the leg currents by the chained-resistor model's
head-chain drops (`v(vbq) − v(r1_hd2)`, and the two R2 equivalents): each is
the leg current times 2 or 68 unit replicas, so the three agree within 0.03 %
on the regulated branch. The local probes read the leg currents directly.

The checks flag every archived alternative solution and pass every regulated
sample. The control record shows the other direction: the stock core at
`tt` / 3.30 V has 16 samples on the intended branch, 152.95 ppm/°C, graded
`measured_fail` rather than `unresolved`.

## Exact-point attempts

Every recipe is one ngspice analysis, the form a `klt sim` request can carry.
Each starts from the testbench `.nodeset` after `reset`, except the
continuations, which start from the nearest grid neighbour or 0.5 °C away.
"Supply through target" steps V1 from the next valid supply through the
target and 0.27 V beyond it in 11 mV steps.

| Sample | Pinned-tolerance recipes on the branch | Result at the exact point |
|---|---|---|
| `ss`, 2.97 V, 125 °C | all 7 | **recovered**: 1.203642 V, 33.411 µA (every recipe agrees) |
| `ss`, 2.97 V, 114 °C | all 7 | **recovered**: 1.202390 V, 32.493 µA |
| `ss`, 2.97 V, 103 °C | 6 of 7 (not from 81 °C) | **recovered**: 1.201823 V, 31.597 µA |
| `ss`, 2.97 V, 92 °C | 0 of 7 | unresolved: every recipe 4.130922 V, −3,433.53 µA |
| `tt`, 2.97 V, −40 °C | 0 of 6 | unresolved: every recipe −978.144 V, 3,525.92 µA |
| `sf`, 2.97 V, 4 °C | 0 of 7 | `reltol` 1e-3 from both neighbours: 1.213146 V, 24.198 µA |
| `ss`, 3.30 V, −18 °C | 0 of 7 | `reltol` 1e-3 from −29 °C: 1.209948 V, 21.762 µA |

### The intended operating point exists at every invalid sample

- **Bracketed in temperature.** Each unresolved sample has the intended
  branch 0.5 °C away on both sides, on the same smooth curve: `tt` / −40 °C
  reads 1.2107455 V at −40.5 °C and 1.2108531 V at −39.5 °C; `ss` / 92 °C
  reads 1.2018280 V at 91.5 °C and 1.2018067 V at 92.5 °C.
- **Bracketed in supply.** The supply trace leaves the intended branch above
  the target and **returns below it**. At `tt` / −40 °C it is on the branch
  from 3.300 V to 3.223 V, off from 3.212 V to 3.047 V, on from 3.036 V to
  2.981 V, off at exactly 2.970 V, and on again from 2.959 V to 2.739 V: the
  target sits in an 11 mV gap between two on-branch points. At `ss` /
  3.30 V / −18 °C the trace is off at exactly 3.300 V and on at all 24 points
  below it; at `ss` / 92 °C it is off from 2.970 V to 2.805 V and on below;
  at `sf` / 4 °C it is off from 2.970 V to 2.794 V and on below. An interval
  of missing solutions surrounded by solutions on both sides is not a fold;
  the circuit equations are continuous in VDD.
- **It is the tolerance that loses `sf` / 4 °C.** Seeded from −1.5 °C, the
  exact point solves on the intended branch at `reltol` 1e-3 and jumps to
  −461.107 V at 1e-4, 1e-5 and 1e-6, with `abstol` and `vntol` immaterial.
  The 1e-3 value sits 4.8 µV under the line through its pinned-tolerance
  neighbours at 3.8 °C and 15 °C.
- **The loss point moves with the step size.** At `tt` / −40 °C the supply
  trace loses the branch at 3.212 V with 11 mV steps; an uncommitted
  exploratory probe with 1 mV steps lost it at 3.265 V and hopped on and off
  at `reltol` 1e-3. A fold would sit at one voltage.

These samples are therefore Newton-iteration failures at operating points
where the iteration is only marginally convergent. ngspice then completes
dynamic gmin stepping onto an alternative solution and returns it as a data
row without a diagnostic, which is why the original bench graded the corners
as ordinary limit failures.

Per the acceptance criterion, a nearby solution does not resolve a sample:
`tt` / −40 °C, `ss` / 92 °C, `sf` / 4 °C and `ss` / 3.30 V / −18 °C stay
`unresolved` or `relaxed_only` and their sweeps make no TC claim.

## Fleet notes

- The forward replay's three jobs ran in about three minutes.
- The full reverse replay lost its 2.97 V job at submission: `AWS credential
  resolution failed during aws s3 cp (exit 255)`. A `--failing-only` retry
  failed in fleet provisioning: `only 0 subnet/AZ(s) resolved, floor is 3`.
  The reverse sweep then ran as one of the local recipes instead.
- `klt sim` refuses a measurement that names a hierarchical branch vector
  such as `e.xbg.er1_hd#branch`: it reads the three-part name as a step
  reference. The request uses the head-chain node voltages instead.

## The xhigh-poly unit

`sky130_fd_pr__res_xhigh_po` W=1 L=3.77 µm (the snapshot geometry) at the
R1-leg bias of the resolved operating points, 3.5–5.8 µA, over −40…125 °C:

| Element (`tt`) | R(−40 °C) | R(27 °C) | R(125 °C) | TC −40→125 °C |
|---|---|---|---|---|
| PDK unit as ngspice evaluates it | 8,017.42 Ω | 8,021.56 Ω | 7,994.07 Ω | **−17.6 ppm/°C** |
| card: the card's head and body with its own `tc1`/`tc2` | 9,369.36 Ω | 7,983.06 Ω | 6,264.49 Ω | **−2,357 ppm/°C** |
| `novoltco`: the card's subcircuit with the body's node-voltage terms removed | 9,369.36 Ω | 7,983.06 Ω | 6,264.49 Ω | −2,357 ppm/°C |
| `res_high_po` W=1 L=5 µm, positive control | 1,955.24 Ω | 2,003.86 Ω | 2,108.60 Ω | +464 ppm/°C |

The PDK unit reads the same at 3.5, 4.5, 5.5 and 10 µA to 0.003 %. `ll` and
`hh` scale every value by the sheet-resistance corner and change nothing
else. The mechanism control reproduces #25 on ngspice-47: on one `.model`
card a literal resistor and a constant expression track temperature
(1,106.96 / 997.10 / 880.00 Ω at −40 / 27 / 125 °C) while a voltage-dependent
expression stays at 1,000.00 Ω.

So the disagreement #25 found is a property of the simulator, not of the
two-length method or of the card. The card's body element is
`rbody t1 t2 resbody r = {… abs(v(t1,t2)) … v(sub,r1) …}`: because the
expression reads node voltages, ngspice treats it as behavioural and drops
the `.model resbody` temperature coefficients (`tc1 = −1.47e-3 − 5e-7·rs`,
−2.47e-3 at the nominal 2,000 Ω/sq). Only the two head resistors, 2 % of
the unit, keep their `tc1 = −4.3e-4`, which is the −17.6 ppm/°C measured.
The 0.48 % difference between the card elements and the PDK unit at 27 °C
is the card's voltco and substrate terms, which the controls omit.

### What it means for the compensation

The candidate replaces 8.0 kΩ of `res_high_po` (+464 ppm/°C) in R1 with a
unit that simulates flat. That lowers R1's TC and is the whole correction.
With the card's coefficient on the body, R1 falls with temperature, the
PTAT current rises faster than ΔVBE, and the output is over-compensated: at
`tt` / 3.30 V all 16 samples stay on the intended branch, VREF runs from
1.175000 V to 1.304556 V, peak Iq is 38.56 µA, and the box TC is 648.08
ppm/°C against 33.97 ppm/°C for the committed candidate and 152.95 ppm/°C
for the stock core.

The simulated pass at 33 corners is therefore a statement about ngspice's
evaluation of this model, not about the compensation. Which behaviour silicon
has is open: the card's own comment says its temperature data came from
1.4 kΩ/sq material and will be updated for the 2 kΩ/sq film. A design-in
proposal would need a validated temperature coefficient for the xhigh-poly
film, or a compensation that does not depend on it.

## Reproduce

```sh
cd sim/tc-curvature-candidates
python3 run_qualification.py forward --wait-for-capacity 600          # batch, 45 corners
cd qualification
python3 qualify_mixed_r1.py probes --forward ../records/<forward record>.json
python3 qualify_mixed_r1.py control
python3 resistor_check.py
python3 qualify_mixed_r1.py check --forward ../records/<forward record>.json \
    --probes records/<probes record>.json
```

Each command appends a new record under `records/`; nothing is overwritten.
