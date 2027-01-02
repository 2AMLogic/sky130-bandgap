# row1c-spread-study: the deterministic spread study of issue #956

Can a schematic variant of `renull-divider` reduce the projected DR-005 row 1c
spread enough to fit the 48 mV window (1.176-1.224 V) at one fixed nominal
setting? This directory answers with measured offset gains, deterministic
sweeps and an offline projection. **No Monte Carlo was run, nothing in
`design/` or the ratified limits changed, and row 1c stays a measured FAIL.**

## Result in one table

| | `renull-divider` (as archived) | `low-gain` (new, setting `f22`) |
|---|---|---|
| Offset gain `dVREF/dVOS`, -40 / 27 / 125 C (V/V) | 10.225 / 10.279 / 10.315 | 7.331 / 7.358 / 7.371 |
| Gain ratio to stock (9.864 / 9.917 / 9.953) | 1.036 | 0.741-0.743 |
| Projected width, the issue's formula (mV) | **53.366** (5.366 over) | **38.667** (9.333 inside) |
| Projected width, per-contributor (mV) | 53.292 (5.292 over) | 39.119 (8.881 inside) |
| Worst signed margin (mV), both projections | **-4.870 / -4.818** | **+4.390 / +4.204** |
| Limiting points | `fs` / 125 C (lower), `sf` / 27 C (upper) | `ff` / -40 C (lower), `sf` / 27 C (upper) |
| Box TC, 45 corners, 2.97-3.63 V | 31.23-37.94 ppm/C | 30.61-39.52 ppm/C |
| Peak Iq, 45 corners, bare / with injector | 39.71 / not run | 34.53 / 38.19 uA |
| 500 kohm at the tap, `tt` / 27 C / 3.30 V | -60.40 mV | -60.07 mV |
| Area added, before routing, packing, buffer | 2,895.2 um^2 (97.4 %) | 1,875.6 um^2 (63.1 %) |

**`renull-divider` does not fit** (the champion's reproduction, now with
measured gains: a common shift cannot remove the 5.37 mV excess). **The
`low-gain` variant is a projected fit at one realizable setting**: every
lower bound is at least 1.176 V and every upper bound at most 1.224 V at
R2 = 66 coarse + 22 fine units per leg, under both projections, with at
least 4.20 mV to spare, and the electrical, loading and area checks below
pass. The claim is restricted to the **unloaded** output and is schematic
level; it is not a qualification and authorizes no campaign.

## The variant

`sim/tc-curvature-candidates/low_gain.py` edits the archived stock netlist
(`sim/output-voltage-tc/netlist-snapshots/20261112-072452-f9871d93.spice`);
`design/` is untouched. The amplifier offset reaches the output through
about `1 + K`, `K = R2/R1`, and `K` is set by the PTAT voltage it multiplies,
so a larger emitter ratio lowers the gain at the same zero-slope point:

- Q2 grows from 8 to 24 `W3p40L3p40` units (N = 75 against 25); Q1 keeps
  its eight small units, which dominate the pair's mismatch.
- R1 grows from 7 to 12 coarse units; R2 is re-nulled at 66 coarse + 22 fine
  units per leg (`K` = 5.996 against 7.773).
- The output divider is 4 + 75 identical 0.35 x 6 um `res_high_po` units
  (tap 0.9494): `B = K x tap` = 5.69 against the stock 7.77.

One fine unit moves the tap by about 1.94 mV (`tt`, 27 C). Settings `f20` to `f23` were
swept; `f22` has the largest worst margin (+4.39 mV; `f20` +1.28, `f21`
+2.86, `f23` +2.98).

## Records

| Step | Record | Result |
|---|---|---|
| Offset gain, stock / renull-divider / low-gain, `tt`, 3.30 V, -40 / 27 / 125 C | [`20270102-084008-...-offset-gain`](records/20270102-084008-f4f4a662-offset-gain.md) | PASS: 27 of 27 points regulated; gains within 0.06 % of the provisional values |
| Low-gain sweep, 5 processes, 3.30 V, four centrings | [`20270102-083050-...-low-gain-tc`](records/20270102-083050-f4f4a662-low-gain-tc.md) | PASS: 20 of 20 sweeps, 320 of 320 samples on the operating point |
| Projection (offline) | [`20270102-094613-...-projection`](records/20270102-094613-dc735d26-projection.md) | the table above, with the 15-point tables; supersedes [`20270102-085123-...`](records/20270102-085123-f4f4a662-projection.md), whose per-contributor rows used N-2 for the chained replica's multiplier |
| Pinned 45-corner TC bench, bare core, `f22` | [`20270102-083624-...-low-gain-bare-output-voltage-tc`](../tc-curvature-candidates/records/20270102-083624-f4f4a662-low-gain-bare-output-voltage-tc.md) | 45 of 45 pass; VREF 1.1952-1.2033 V; Iq 33.94-34.53 uA |
| Same bench with the stock startup injector | [`20270102-083624-...-low-gain-output-voltage-tc`](../tc-curvature-candidates/records/20270102-083624-f4f4a662-low-gain-output-voltage-tc.md) | 45 of 45 pass; Iq 36.31-38.19 uA |
| `psrr-dc`, `sf` / -40 C / 2.97 V | [`20270102-083624-...-psrr-dc`](../tc-curvature-candidates/records/20270102-083624-f4f4a662-low-gain-psrr-dc.md) | PASS: 96.59 dB at 0.1 Hz, 64.41 dB at 1 kHz |
| `startup-stability`, `ss` / 125 C / 2.97 V and `ff` / 125 C / 3.63 V | [`20270102-083624-...-startup-stability`](../tc-curvature-candidates/records/20270102-083624-f4f4a662-low-gain-startup-stability.md) | PASS at both corners |

Each batch record names its fleet job ids and netlist snapshots; raw corner
outputs are in the artifact store under `manifests/artifacts/`. The "Links"
sections of the two study fleet records (and the input links of the superseded
projection) hold repo-relative paths that do not resolve as links from
`records/`; those records are append-only, and the generators now write links
relative to the record. The offset-gain record's text names the first of its
three jobs; its JSON has all three.

**Injector snapshot.** The 45-corner injector run and the `ll` / `hh` probes
attach the stock injector of `sim/startup-stability/netlist-snapshots/20261215-005818-7aa95ae9.spice`
(the December snapshot `run_large_pair.py` pins), and so does `psrr-dc`. The
`startup-stability` bench runs on that snapshot itself, so every injector
result here is on the same subcircuit. The gain probe and the centring sweeps are bare-core
evidence, as the archived `renull-divider` TC record is.

## Replay

```sh
python3 sim/row1c-spread-study/run_offset_gain.py --dry-run     # the requests
python3 sim/row1c-spread-study/run_offset_gain.py               # fleet: one record, 3 requests
python3 sim/row1c-spread-study/run_variant_tc.py --dry-run
python3 sim/row1c-spread-study/run_variant_tc.py                # fleet: one record, 4 requests
python3 sim/tc-curvature-candidates/run_large_pair.py low-gain-bare --bench output-voltage-tc
python3 sim/tc-curvature-candidates/run_large_pair.py low-gain --bench output-voltage-tc
python3 sim/tc-curvature-candidates/run_large_pair.py low-gain --bench psrr-dc
python3 sim/tc-curvature-candidates/run_large_pair.py low-gain --bench startup-stability
python3 sim/row1c-spread-study/project_spread.py \
    --gain sim/row1c-spread-study/records/20270102-084008-f4f4a662-offset-gain.json \
    --tc sim/row1c-spread-study/records/20270102-083050-f4f4a662-low-gain-tc.json \
    --check --out x    # the projection, offline (drop --check and name an id to write a record)
```

The last step reads committed records only (sha256 of each input is in the
projection record) and reproduces every projected sigma and margin. It refuses
a record that failed, carries a blocker or a PDK mismatch, or does not hold
exactly the nine gain rows and one sweep per process and setting. Both fleet
runners block a corner that timed out, was lost or came back `inconclusive`.

## Offset gain

The probe puts a series source in front of the error amplifier's VA input
(inside `bandgap_core`), sweeps it over -0.5, 0 and +0.5 mV
(`dc v.xbg.vos`), and reads `dVREF/dVOS = (VREF(+0.5 mV) - VREF(-0.5 mV)) / 1 mV`.
A positive source raises the output, so the signed gain is positive. Solver
settings are the pinned bench's (`reltol=1e-6`, `vntol=1e-9`, `abstol=1e-15`,
`sim/spiceinit`) and each deck keeps its archived `.nodeset` (GDRV 2.2 V);
the earlier probe description named a 2.0 V seed and is not replayed.

| Design | -40 C | 27 C | 125 C | Provisional (-40 / 27 / 125) | Deviation |
|---|---:|---:|---:|---|---|
| `stock` | 9.864 | 9.917 | 9.953 | 9.87 / 9.92 / 9.95 | -0.06 / -0.03 / +0.03 % |
| `renull-divider` | 10.225 | 10.279 | 10.315 | 10.23 / 10.28 / 10.31 | -0.05 / -0.01 / +0.05 % |
| `low-gain` (`f22`) | 7.331 | 7.358 | 7.371 | new | - |

No deviation exceeds 2 %. klt reports a reading to seven significant digits,
so a gain recomputed from the printed VREFs is quantized to +-1e-3 V/V; the
record's tolerance is set accordingly and klt's own full-precision gain is
kept beside it. At VOS = 0 the probe reproduces the archived `renull-divider`
sweeps to 0-12 uV and the stock record's 125 C sample exactly; the stock
record has no -40 C sample, and its sweep maximum sits 423 uV above
VREF(-40 C), so the stock curve peaks above -40 C.

## Checks for the projected fit

- **Pinned `output-voltage-tc` bench, 45 of 45** at 2.97 / 3.30 / 3.63 V, bare
  core: box TC 30.61-39.52 ppm/C, VREF 1.1952-1.2033 V over every sweep, peak
  Iq 33.94-34.53 uA, all 720 samples on the regulated operating point.
- **With the startup injector attached**, 45 of 45: peak Iq 36.31-38.19 uA,
  every sample on the operating point. Local single-corner sweeps at 3.30 V
  with the injector: `ll` 43.13 uA (VREF 1.1959-1.2029 V, 35.14 ppm/C), `hh`
  33.07 uA (`probes/`). All under the 50 uA row.
- **`psrr-dc`** at `sf` / -40 C / 2.97 V: 96.59 dB at 0.1 Hz, 64.41 dB at
  1 kHz and as band minimum (4.41 dB of margin; the archived divider has 6.50).
- **`startup-stability`** (the record reports amperes): `ss` / 125 C / 2.97 V
  one crossing, traversal current 323 uA against the 1 nA floor, standing
  current 2.0 uA against the 10 uA ceiling, VREF shift +0.06 mV, supply
  36.5 uA; `ff` / 125 C / 3.63 V one crossing, 1.08 uA, 3.8 uA, +0.32 mV,
  37.8 uA.
- **Area**: 16 large PNP units (534.9 um^2), 5 R1 units (52.5), 34 coarse and
  4 fine R2 units (398.7), 79 divider units (889.6, each charged DR-026's
  coarse-unit footprint scaled by unit length): **1,875.6 um^2, 63.1 % of the
  2,972.972 um^2 headroom, 1,097.4 um^2 left.** Excluded: routing, packing and
  the output buffer. No buffer is designed; its offset and current are not in
  any number here.
- **Load**: the tap's DC output resistance is 26.29 kΩ at 27 C. **500 kΩ to
  ground moves `vref_27` by -60.07 mV** (1.202410 to 1.142337 V) with the loop
  in regulation. That exceeds the README's 1 mV rating, so the fit claim is
  restricted to the unloaded output, as for both archived taps.

## New mismatch terms and limitations

The projection record carries two projections. The issue's formula scales
the whole non-amplifier share by `B/Bstock`. The per-contributor projection
carries each budget term through its own gain and adds the divider:

- the amplifier offset and the pair's dVBE mismatch both take the measured
  gain ratio (0.741-0.743);
- the Q2 V_EB term takes the tap ratio (0.949);
- the resistor-ratio term is `dVBE * K * tap * sigma(K)/K`: the variant's
  dVBE is 1.456-1.465x the stock's (90.7 against 62.1 mV at 27 C) while
  `K * tap` falls to 0.732x and `sigma(K)/K` from 4.98e-3 to 3.87e-3, so this
  term shrinks to 0.828-0.834 of stock, less than the 0.732 of the issue's
  formula;
- the divider's tap-ratio mismatch, 0.53 mV at the tap against 0.22 mV for
  the archived divider, is new.

The per-contributor width is 0.45 mV the larger; both fit. Not modelled:
joint process x mismatch (the campaign is `tt_mm` only and the process axis
enters through deterministic means), the variant's own PNP mismatch (Q1
unchanged, Q2 larger, so assumed no worse), any buffer, and extracted
accuracy.

## Fleet use

Six committed batch records through `klt sim --backend batch
--wait-for-capacity 600`: 122 corner runs, 393 s of engine time and 392 s of
job time on c7i.4xlarge and m6i.4xlarge Spot instances. Two sets of runs are
not committed:

- A first gain probe (9 runs), withdrawn because its record graded the probe's
  own seven-digit readings against a 1e-6 tolerance.
- An earlier builder attempt's 47 runs (160 s of engine time), collected on
  2027-01-02 between 05:37 and 06:01 UTC: the 45-corner `low-gain` bench with
  the injector (jobs `klt-sim-6f2995fd7c1086d70bf03529ab39`,
  `klt-sim-c66fdfd1b5b42a2f6f8b2750052e` and
  `klt-sim-2424b385ad29561e2c3a74c14856`), one `psrr-dc` corner
  (`klt-sim-5a89e80d4665cffe93220069389e`) and one `startup-stability` corner
  (`klt-sim-7ee3bc7b23e5d38bc16edc637e1c`).

That is **178 collected runs** across the issue, above the ~58-run scale the
issue named. The earlier attempt also made 18 submissions that returned no
results: the fleet reports 12 of them (138 runs) as cancelled and 6 (48 runs)
as never started. The three local probes are single decks run one at a time on
the dispatch host. No record reports a billed cost.

## What this study does not show

- No Monte Carlo: the projected sigma is the December campaign's spread
  scaled by measured gains, not a measurement of the variant.
- Row 1c stays a measured **FAIL** under DR-005; a qualification campaign
  needs its own authorization and a `qualify_dr005.py` that can record joint
  process and mismatch coverage.
- Schematic level only; nothing is laid out or extracted.
- The 500 kohm rating needs an output buffer that is not designed.
