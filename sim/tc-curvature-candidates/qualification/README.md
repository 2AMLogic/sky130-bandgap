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
   (see the corrected qualification check below).
2. The simulated correction rests on a flat xhigh-poly body. The model card
   gives that body about −2,470 ppm/°C; ngspice does not apply it because the
   body is a voltage-dependent behavioural resistor. With the card's
   coefficient in place of the PDK unit the candidate's box TC at `tt` /
   3.30 V rises from 34 to 648 ppm/°C.
   [Resistor and sensitivity measurements](records/20261220-054624-c5401f39-mixed-r1-xhigh-resistor-tc.md)

No PSRR or startup check was run (the matrix and the resistor evidence do not
qualify the candidate), and no signoff-method change is proposed.

## Tools and provenance

| Record | Where it ran | What it holds |
|---|---|---|
| [20261220-043645-…-qualified-forward-output-voltage-tc](../records/20261220-043645-9e1f89d7-mixed-r1-qualified-forward-output-voltage-tc.md) | batch fleet, 45 corners | the pinned `dc temp -40 125 11` sweep on the committed snapshot, with 10 circuit quantities per sample |
| `20261220-052818-5eee2d47-mixed-r1-qualification-probes` | dispatch host, separate ngspice process per recipe | every invalid sample replayed at its exact temperature, with independently attributed convergence diagnostics |
| [20261220-053146-5eee2d47-mixed-r1-qualification-check](records/20261220-053146-5eee2d47-mixed-r1-qualification-check.md) | derived | independent per-sample status and grade for all 45 outer corners |
| `20261220-054557-12a226ad-mixed-r1-qualification-control` | dispatch host, 1 process | the stock core at `tt` / 3.30 V: a valid branch that fails the TC limit |
| `20261220-054624-c5401f39-mixed-r1-xhigh-resistor-tc` | dispatch host, 4 processes | the resistor unit at four biases in `tt`, `ll`, `hh` with three controls, and the compensation sensitivity |

All local decks, logs and `wrdata` files are under `probes/<record id>/`.
ngspice-47, open_pdks `f6eeac7` (installed commit matches `sim/pdk.json`).
These records supersede the 04:55 probe/check records and the earlier control
and resistor records. The original files remain in the archive. Each recipe's
own deck, log, convergence diagnostics and exit status identify that analysis.
For example, the reverse sweep, supply continuation and relaxed continuation
from above at `ss` / 2.97 V / 92 °C emitted 22, 46 and 2 gmin-stepping notes,
respectively.

The forward replay reproduces the original screen
[20261219-223436-efe6d058](../records/20261219-223436-efe6d058-mixed-r1-output-voltage-tc.md):
all nine screen measurements agree at every corner (relative difference 0),
and the 11 clean sweeps' TC rebuilt from the per-sample values meets the
bench's own `tc_ppm` within 0.002 ppm/°C. klt reports each sample to seven
significant digits (about 1 µV), which is that residual.

## What the pinned sweep returned

The sweep uses the same deck at every outer temperature. In this replay the
three results for each process/supply pair agree, yielding 15 distinct
traces. The checker retains each of the 45 outer corners independently,
including any missing or differing forward data. Exact-point probes are
shared by the matching process, supply and temperature. Twenty-one
corner-samples in 12 corners are off the intended branch:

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
between the regulated state (measured over the 699 on-branch samples of the
720-sample replay) and the alternative solutions.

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
sample. The stock core at `tt` / 3.30 V has 16 samples on the intended branch,
152.95 ppm/°C, and grades `measured_fail`. Both the stock control and the
resistor sensitivity sweep require all 16 temperatures on the intended
branch before reporting TC.

## Exact-point attempts

Every recipe is one ngspice analysis, the form a `klt sim` request can carry.
Each recipe runs in an independent ngspice process, starting from the
testbench `.nodeset` after `reset`. Continuations start at the nearest grid
neighbour or 0.5 °C away.
"Supply through target" steps V1 from the next valid supply through the
target and 0.27 V beyond it in 11 mV steps.

| Sample | Pinned-tolerance recipes on the branch | Result at the exact point |
|---|---|---|
| `ss`, 2.97 V, 125 °C | all 6 | **recovered**: 1.203642 V, 33.411 µA (every recipe agrees) |
| `ss`, 2.97 V, 114 °C | all 7 | **recovered**: 1.202390 V, 32.493 µA |
| `ss`, 2.97 V, 103 °C | 6 of 7 (continuation from 92 °C failed) | **recovered**: 1.201823 V, 31.597 µA |
| `ss`, 2.97 V, 92 °C | 0 of 7 | unresolved: every recipe 4.130922 V, −3,433.53 µA |
| `tt`, 2.97 V, −40 °C | 0 of 6 | unresolved: every recipe −978.144 V, 3,525.92 µA |
| `sf`, 2.97 V, 4 °C | 0 of 7 | `reltol` 1e-3 from both neighbours: 1.213146 V, 24.198 µA |
| `ss`, 3.30 V, −18 °C | 0 of 7 | `reltol` 1e-3 from −29 °C: 1.209948 V, 21.762 µA |

### Evidence for a solver-failure hypothesis

- **Temperature neighbours.** All four samples that remain unresolved at
  pinned tolerance have on-branch neighbours 0.5 °C away on both sides.
  At `tt` / −40 °C, those neighbours read 1.2107455 V and 1.2108531 V.
  At `ss` / 92 °C, they read 1.2018280 V and 1.2018067 V.
- **Supply neighbours.** At `tt` / −40 °C the trace is on-branch at 2.981 V,
  off at 2.970 V, and on again at 2.959 V. At `ss` / 3.30 V / −18 °C
  it is off at 3.300 V and on at the adjacent 11 mV steps. At `ss` / 92 °C
  and `sf` / 4 °C, the nearest on-branch supply above 2.970 V is 2.981 V.
  Below the target the nearest observed on-branch supplies are 2.794 V
  and 2.783 V, respectively.
- **Relaxed tolerance.** The exact `sf` / 4 °C point reaches the intended
  branch at `reltol` 1e-3 from either neighbouring grid temperature.
  The exact `ss` / 3.30 V / −18 °C point does so from −29 °C.
  Their pinned-tolerance recipes return alternative solutions.

The neighbouring points and tolerance dependence support a Newton-iteration
failure hypothesis. The existence of the intended operating point at exactly
`tt` / 2.97 V / −40 °C and `ss` / 2.97 V / 92 °C remains undetermined
because every exact-point recipe stayed off-branch. The corrected logs show
that individual analyses can emit gmin-stepping diagnostics and still return
off-branch data. The original aggregate screen accepted those data as
ordinary electrical limit failures.

Per the acceptance criteria, the two unresolved and two relaxed-only samples
withhold TC claims for their 12 outer corners.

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

The bench sweeps `sky130_fd_pr__res_xhigh_po` at the snapshot geometry
(W=1 µm, L=3.77 µm) from −40 to 125 °C. The 3.5, 4.5 and 5.5 µA biases
sample the 3.5–5.8 µA R1-leg operating range. The 10 µA run checks bias dependence.
The table uses 3.5 µA for the PDK unit and 5 µA for the controls. The
sweep interpolates resistance at 27 °C between its 26 °C and 37 °C samples.

| Element (`tt`) | R(−40 °C) | R(27 °C) | R(125 °C) | TC −40→125 °C |
|---|---|---|---|---|
| PDK unit as ngspice evaluates it | 8,017.42 Ω | 8,021.56 Ω | 7,994.07 Ω | **−17.6 ppm/°C** |
| card: the card's head and body with its own `tc1`/`tc2` | 9,369.36 Ω | 7,983.06 Ω | 6,264.49 Ω | **−2,357 ppm/°C** |
| `novoltco`: the card's subcircuit with the body's node-voltage terms removed | 9,369.36 Ω | 7,983.06 Ω | 6,264.49 Ω | −2,357 ppm/°C |
| `res_high_po` W=1 L=5 µm, positive control | 1,955.24 Ω | 2,003.86 Ω | 2,108.60 Ω | +464 ppm/°C |

At `tt`, the PDK unit's resistance varies by at most 0.003 % across the
four bias currents. The sheet-resistance corner also enters the card's
body `tc1`. The card's −40 to 125 °C coefficient is −2,208 ppm/°C at
`ll`, −2,357 at `tt` and −2,506 at `hh`. The corresponding PDK coefficients
at 3.5 µA are −18.1, −17.6 and −17.3 ppm/°C.

The mechanism control reproduces #25 on ngspice-47. On one `.model`
card a literal resistor and a constant expression track temperature
(1,106.96 / 997.10 / 880.00 Ω at −40 / 27 / 125 °C) while a voltage-dependent
expression stays at 1,000.00 Ω.

The PDK body resistance expression reads the terminal and substrate voltages.
On ngspice-47 this behavioural element loses the model's body temperature
coefficients (`tc1 = −1.47e-3 − 5e-7·rs`, or −2.47e-3 at the nominal
2,000 Ω/sq). The two heads contribute about 2 % of the unit resistance and
retain their temperature response (`tc1 = −4.3e-4`).

At 5 µA and exactly 27 °C, the nominal PDK unit measured 8,021.550 Ω and the
card measured 7,982.864 Ω. Setting only the card body's `tc1` and `tc2` to
zero, with both head models retained, raised the card result to 8,021.617 Ω.
At the 25 °C model reference both card controls measured 8,021.762 Ω and
the PDK unit measured 8,021.696 Ω. The body's temperature response over those
2 °C accounts for the 38.7 Ω (0.48 %) separation at 27 °C. The residual
between the PDK and the zero-body-TC control is about 0.07 Ω at each temperature.
[Matched-current comparison](https://github.com/2AMLogic/sky130-bandgap/pull/963#issuecomment-7881335552)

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

To replay an archived control or resistor deck directly, copy its `.cir`
files and `.spiceinit` from `probes/<record id>/` to an empty directory.
From that directory run `ngspice -b <deck>.cir`. The trace appears beside
the deck as `<deck>.txt`. The `.lib` line points to the installed pinned
PDK. If your PDK is installed elsewhere, run the generator above with
`PDK_ROOT` set to its root.
