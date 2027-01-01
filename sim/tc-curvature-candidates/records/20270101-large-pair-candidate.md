# Large-unit 1:8 PNP pair, re-nulled and scaled to 1.20 V: candidate and screen, 2027-01-01

Issue #1030, a schematic study under DR-026's TC screen. It edits no ratified row, limit,
envelope, production schematic or layout, and starts no design-in. Based on sky130-bandgap
`9c42b8d3`, open_pdks `f6eeac7`.

## Verdict

**The candidate passes the key-corner screen and all three survivor benches.** Key corners: 5 of 5 sweeps, box TC 21.52–23.50 ppm/°C, VREF 1.1931–1.2011 V, peak Iq 43.11–44.26 µA, 80 of 80 samples on the regulated branch.
Pinned 45 corners: 45 of 45 sweeps, box TC 21.52–23.57 ppm/°C, VREF 1.1931–1.2011 V, peak Iq 43.09–45.00 µA, 720 of 720 samples regulated. PSRR at `sf` / −40 °C / 2.97 V is 65.55 dB (limit 60 dB) and both startup-stability corners pass.
Its area estimate fits and the remedy shows no stock-K regression. This is a schematic screen
result on the PDK models; it starts no design-in.

Three things qualify that result:

- The hot state is handled by the stock startup injector, which the production cell already
  has. The bare candidate core still has the state and fails the same screen at `fs` / 2.97 V.
- The scaled output is an unbuffered divider tap. A 500 kΩ load moves it by -18.29 mV at
  `tt` / 3.30 V / 27 °C, against the 1 mV this repository rates the stock output for.
- The gain is a property of the PDK's model cards and has no silicon validation (see Model dependence).

## Candidate

The circuit is the pinned snapshot's `bandgap_core` with four card edits, defined in
[`large_pair.py`](../large_pair.py), plus the stock injector:

| Element | Stock | Candidate |
|---|---|---|
| Q1 | eight `sky130_fd_pr__pnp_05v5_W0p68L0p68` | one `sky130_fd_pr__pnp_05v5_W3p40L3p40` |
| Q2 | eight `W3p40L3p40` | unchanged (1:8 pair of identical units) |
| `n_r1` | 7 | 7 |
| `n_r2` | 51 (49 coarse + 20 fine units per leg) | 63 (61 coarse + 20 fine units per leg), trim code 0 |
| `K = R2/R1` by the snapshot's per-instance terms | 7.773 | 9.487 |
| Output | the core node | a tap on 4 + 140 series 1 × 5 µm `res_high_po` units from the core node to VSS |
| Startup injector | as in the composed cell | the same cell, on GDRV and the scaled output |

`K` uses 379.705 Ω per instance for head and end and 324.827 Ω/µm of body, the figures in
the snapshot's own sizing comments: R1 = 14.027 kΩ, R2 = 133.077 kΩ.

```sh
python3 sim/tc-curvature-candidates/run_large_pair.py large-pair --bench key-corners
python3 sim/tc-curvature-candidates/run_large_pair.py large-pair --bench output-voltage-tc   # 45 corners
python3 sim/tc-curvature-candidates/run_large_pair.py large-pair --bench psrr-dc
python3 sim/tc-curvature-candidates/run_large_pair.py large-pair --bench startup-stability
```

Each command submits to the batch fleet and appends one record. The graded netlists are the
snapshots beside the records; they carry no forcing source, seed change or current probe.

### Re-null

`n_r2 = 63` is the whole-unit count nearest the zero-slope point. The candidate as graded, at
`tt` / 3.30 V on the dispatch host
([probe decks](../probes/20270101-large-pair-hot-state/README.md) `renull_n62`…`_n64`):

| `n_r2` | VREF min (V) | VREF 27 °C (V) | VREF max (V) | Box TC (ppm/°C) | Peak Iq (µA) |
|---:|---:|---:|---:|---:|---:|
| 62 | 1.186071 | 1.192406 | 1.192420 | 32.27 | 43.89 |
| 63 | 1.195733 | 1.200002 | 1.200118 | 22.15 | 44.00 |
| 64 | 1.201622 | 1.207599 | 1.208339 | 33.71 | 44.11 |

One coarse unit per leg moves the output by about 7.6 mV. The fine trim ladder was not used
to re-null and no trim code was screened.

### Output scaling

The core's zero-slope output is 1.2343 V at `tt` / 3.30 V / 27 °C, above the 1.224 V ceiling.
The divider's 140/144 ratio (35/36) brings it to
1.200009 V. All 144 units are the design's house unit, separately contacted, so the
ratio has no first-order temperature or process term in the model.

- Divider current: 4.055 µA at 125 °C and 4.095 µA at 110 °C (`fs` / 2.97 V, probes).
- Supply current cost: 12.02 µA for 4.054 µA of divider current at `fs` / 2.97 V / 125 °C,
  a factor of 2.97. The tail device mirrors the output device and the amplifier mirrors the tail.
- All of it is in V1 and counted in every Iq figure below.
- The tap is not buffered. Its source resistance is 4 units in parallel with 140, 7.79 kΩ by the
  per-instance terms. With 500 kΩ from the tap to ground at `tt` / 3.30 V / 27 °C the output
  reads 1.181721 V against 1.200009 V open (-18.29 mV) and supply current rises from
  38.83 to 45.60 µA (`load_500k` probe). `sim/load-regulation` rates the stock output at no more
  than 1 mV for that load. This study did not run that bench; the probe is one corner.

## Hot state

Diagnosis: [20270101-large-pair-hot-state-diagnosis.md](20270101-large-pair-hot-state-diagnosis.md).
At `fs` / 2.97 V the bare core gains a second stable DC state between 115 and 118 °C
(2.7547 V and 312.32 µA at 125 °C). The regulated state persists to 125 °C; the pinned sweep
lands on the other one through solver branch selection. Scaling does not remove it.

**Remedy: the stock startup injector, unchanged.** Its railed-branch clamp MNC pulls GDRV up
whenever the output is high and GDRV is low. With it the circuit has one DC solution at every
probed temperature and recovers from a forced excursion into the state. The composed
production cell already contains this injector, so the remedy adds no device. What changes is
the graded circuit: the pinned `output-voltage-tc` and `psrr-dc` benches measure the bare
core, and this candidate is graded with the injector attached to GDRV and the scaled output.

### The remedy at stock K

Key-corner sweeps of the unedited core without and with the injector:

| Variant | Sweep | VREF min (V) | VREF 27 °C (V) | VREF max (V) | Box TC (ppm/°C) | Peak Iq (µA) | Regulated samples | Grade |
|---|---|---:|---:|---:|---:|---:|---:|---|
| `stock-k` | `tt` / 3.30 V | 1.186357 | 1.210323 | 1.216902 | 152.95 | 32.67 | 16 of 16 | fail (box TC) |
| `stock-k` | `sf` / 3.30 V | 1.189062 | 1.212077 | 1.217572 | 142.56 | 32.81 | 16 of 16 | fail (box TC) |
| `stock-k` | `fs` / 3.30 V | 1.186028 | 1.210559 | 1.217780 | 158.96 | 32.68 | 16 of 16 | fail (box TC) |
| `stock-k` | `ff` / 2.97 V | 1.186174 | 1.210068 | 1.216483 | 151.80 | 32.36 | 16 of 16 | fail (box TC) |
| `stock-k` | `fs` / 2.97 V | 1.186030 | 1.210551 | 1.217767 | 158.89 | 32.68 | 16 of 16 | fail (box TC) |
| `stock-k-injector` | `tt` / 3.30 V | 1.186551 | 1.210324 | 1.216902 | 151.98 | 35.49 | 16 of 16 | fail (box TC) |
| `stock-k-injector` | `sf` / 3.30 V | 1.189881 | 1.212085 | 1.217572 | 138.46 | 35.48 | 16 of 16 | fail (box TC) |
| `stock-k-injector` | `fs` / 3.30 V | 1.186081 | 1.210559 | 1.217780 | 158.70 | 35.69 | 16 of 16 | fail (box TC) |
| `stock-k-injector` | `ff` / 2.97 V | 1.186523 | 1.210071 | 1.216484 | 150.06 | 34.73 | 16 of 16 | fail (box TC) |
| `stock-k-injector` | `fs` / 2.97 V | 1.186079 | 1.210551 | 1.217767 | 158.65 | 35.02 | 16 of 16 | fail (box TC) |

Records [`20270101-152550-90daa9e1-stock-k-key-corners`](20270101-152550-90daa9e1-stock-k-key-corners.md) and [`20270101-152550-90daa9e1-stock-k-injector-key-corners`](20270101-152550-90daa9e1-stock-k-injector-key-corners.md). All 160 samples are on the regulated branch. Every sweep
fails the box-TC row in both, which is the stock core's disclosed FAIL (rows 3a/3b); the bare
figures reproduce `sim/output-voltage-tc/records/20261112-072452-f9871d93.md`. Attaching the
injector moves VREF at 27 °C by 0.0 to 7.5 µV, box TC by -4.10 to -0.25 ppm/°C and peak Iq by
+2.34 to +3.01 µA. **No sweep gains a failure, so no regression is graded.**

The other two affected benches already have stock-K evidence for both configurations:

- PSRR at `sf` / −40 °C / 2.97 V: band minimum 67.3391 dB bare
  (`sim/psrr-dc/records/20261112-073424-f9871d93.md`) and 67.5005 dB with the injector
  (`sim/psrr-dc-with-injector/records/20261215-033954-f5ce18be.md`); both records pass 45 of 45.
- Startup stability (`sim/startup-stability/records/20261215-005818-7aa95ae9.md`, PASS) holds a bare core
  and a core with the injector in one bench. At `ff` / 125 °C / 3.63 V the stock bare core already
  shows three crossings (`ncross_bare` = 3.00001) and the core with the injector one.

## Key-corner screen

Record [`20270101-154806-90daa9e1-large-pair-key-corners`](20270101-154806-90daa9e1-large-pair-key-corners.md), check [`20270101-154806-90daa9e1-large-pair-key-corners-check`](20270101-154806-90daa9e1-large-pair-key-corners-check.md). `dc temp -40 125 11` at an outer
temperature of 27 °C (the in-deck sweep is the same deck at every outer temperature), run on
the batch fleet. Limits: box TC < 50 ppm/°C as `(Vmax − Vmin) × 10⁶ / (V27 × 165)`, VREF within
1.176–1.224 V at every sample, peak Iq < 50 µA. V27 is interpolated between the 26 and 37 °C
samples.

| Variant | Sweep | VREF min (V) | VREF 27 °C (V) | VREF max (V) | Box TC (ppm/°C) | Peak Iq (µA) | Regulated samples | Grade |
|---|---|---:|---:|---:|---:|---:|---:|---|
| `large-pair` | `tt` / 3.30 V | 1.195733 | 1.200003 | 1.200118 | 22.15 | 44.00 | 16 of 16 | pass |
| `large-pair` | `sf` / 3.30 V | 1.193119 | 1.197606 | 1.197763 | 23.50 | 43.74 | 16 of 16 | pass |
| `large-pair` | `fs` / 3.30 V | 1.196804 | 1.200965 | 1.201069 | 21.52 | 44.26 | 16 of 16 | pass |
| `large-pair` | `ff` / 2.97 V | 1.195017 | 1.199263 | 1.199375 | 22.02 | 43.11 | 16 of 16 | pass |
| `large-pair` | `fs` / 2.97 V | 1.196793 | 1.200961 | 1.201066 | 21.56 | 43.59 | 16 of 16 | pass |
| `large-pair-bare` | `fs` / 2.97 V | 1.196793 | 1.200960 | 2.754719 | 7862.02 | 312.32 | 15 of 16 | fail (1 sample(s) off the regulated branch; box TC; VREF window; peak Iq) |

**5 of 5 sweeps pass; 80 of 80 samples are on the regulated branch.** The last row is the same
core without the injector ([`20270101-151255-90daa9e1-large-pair-bare-key-corners`](20270101-151255-90daa9e1-large-pair-bare-key-corners.md)): its 125 °C sample at `fs` / 2.97 V is the
high-current state, which fails that sweep on every row. Its other four sweeps pass, and there
the injector costs +2.37 to +3.01 µA of peak Iq and moves box TC by +0.01 to +0.11 ppm/°C.

Operating-point verdicts for all 16 samples of each sweep are in the check's JSON. A sample is
`regulated` when seven checks hold; three of them separate the regulated branch from the
high-current state:

| Check | Threshold | Regulated samples | High-current state (probes) |
|---|---|---|---|
| `loop_balanced`: abs(VA − VB) | ≤ 5 mV | 0.093–0.267 mV | 144.9–149.0 mV |
| `mirror_drive`: VDD − GDRV | ≤ 1.8 V | 1.049–1.440 V | 2.089–2.238 V |
| `output_headroom`: VDD − core output | ≥ 0.5 V | 1.735–2.403 V | 0.106–0.150 V |
| `legs_equal`: the three leg currents | within 2 % | within 0.03 % (probes) | 6.5 % apart |

Regulated ranges cover the 1039 samples that pass the checks in this study's 5 fleet check files.

The others are nodes within 50 mV of the rails, supply current out of V1, and both emitter
junctions forward. A missing or off-branch sample fails its sweep. The batch request also
carries the first three as sweep-wide limits, so an off-branch sweep fails its fleet record too.

## Emitter current and density

Leg A is Q1's emitter current. The probes read it directly at `fs` / 2.97 V:
4.938 µA at 125 °C in the graded circuit. The fleet records carry each leg's head-chain
drop, which is the leg current times a resistance the `tt/ss/ff/sf/fs` corners share, so the
drop ratio at 125 °C transfers that reading to the other corners. Over the 45 corners:

| Device | Worst emitter current per unit | Density | Guidance (`design/device-characterization-summary.md` §1) |
|---|---:|---:|---|
| Q1, one 11.56 µm² unit | 4.940 µA (`ss_-40c_3.63v`, 125 °C) | 0.427 µA/µm² | about 10 µA per unit, 0.87 µA/µm² |
| Q2, eight units | 0.617 µA | 0.0534 µA/µm² | same |

The head-chain drop rises from sample to sample across every recorded sweep, and the probes read
leg A rising from 4.791 µA at 110 °C to 4.938 µA at 125 °C, so the 125 °C sample is taken as
the worst. The study has no direct leg-current reading below 110 °C. Q1 runs at about half the
guidance. The resistor skew corners `ll` and `hh` were not screened; leg current scales
inversely with sheet resistance.

## Area

Device footprints before routing, packing and matching structures, from the generator
figures the sizing record and DR-026 use: 29.26 × 9.14 µm for the eight-unit large PNP group,
12.94 × 3.70 µm for the eight-unit small group, 10.49 µm² per coarse resistor unit.

| Item | Change | Estimate |
|---|---|---:|
| Q1 | one large unit added (one eighth of the large group) | +33.43 µm² |
| Q1 | small eight-unit group retired | −47.88 µm² |
| R2 | 12 coarse units per leg, two legs | +251.76 µm² |
| Output divider | 144 coarse units | +1,510.56 µm² |
| Remedy | the injector is already drawn | 0 |
| **Net** | | **+1,747.87 µm²** |
| Net without credit for the retired group | | +1,795.75 µm² |

Headroom is 2,972.972 µm² (80,000 µm² less the 77,027.028 µm² of
`layout/bandgap-core/reports/20261215-112700-c25182b6/record.md`). The estimate uses 58.8 % of it
(60.4 % without the credit) and leaves 1,225.10 µm² (1,177.22 µm²). **It fits.** The divider is
84 % of the added area; fewer units would raise Iq, which has 5.0 µA of margin at its worst recorded corner.

## Model dependence

The result rests on the PDK's two PNP model cards, which differ in more than area:

| Parameter | `W0p68L0p68` (stock Q1) | `W3p40L3p40` |
|---|---:|---:|
| `eg` | 1.2 | 1.125 |
| `xti` | 1.1 | 5.0 |
| `xtb` | 2.2132 | 1.692 |
| `nf` | 1.028 | 1.000 |

Using the large card on both sides removes the `nf` mismatch that DR-009 names as the stock
core's TC floor, and gives Q1 the large card's `eg`, `xti` and `xtb`. The study did not vary
these parameters one at a time, so it does not say how much of the 22 ppm/°C box or of the
1.234 V zero-slope output each accounts for. Neither card's temperature parameters has silicon
validation in this repository, so the gain is a statement about the models. Local mismatch was
not run (no Monte Carlo in this study), and a single-unit Q1 has less averaging than the stock
eight-unit Q1.

## Survivor benches

The candidate passed all five sweeps, fits the area and its remedy shows no stock-K
regression, so the three survivor runs were submitted with its own replica counts and each
bench's existing grades.

### `startup-stability` (December snapshot): [`20270101-160848-fa9bdc4f-large-pair-startup-stability`](20270101-160848-fa9bdc4f-large-pair-startup-stability.md)

| Corner | Grade | `ncross_su` | `alpha_eq` | `itrav_min` | `isup_dut` | `vref_dut` | `ncross_bare` (recorded, ungraded) |
|---|---|---:|---:|---:|---:|---:|---:|
| `ss_125c_2.97v` | PASS | 1 | 0.5896 | 326.5 µA | 43.14 µA | 1.196899 V | 1 |
| stock, same corner | PASS | 1 | 0.6016 | 1.87 nA | 34.56 µA | 1.186754 V | 1 |
| `ff_125c_3.63v` | PASS | 1 | 0.6892 | 826.59 nA | 44.57 µA | 1.195630 V | 3 |
| stock, same corner | PASS | 1 | 0.7012 | 595.36 nA | 36.18 µA | 1.186636 V | 3 |

**PASS, 2 of 2**, on the bench's own limits (one crossing with the injector, `alpha_eq` 0.2–0.74,
`itrav_min` ≥ 1 nA, `isup_dut` 5–50 µA, `vref_dut` 1.1–1.3 V, `i_ref_clamp` within ±1 pA). The stock rows are
`sim/startup-stability/records/20261215-005818-7aa95ae9.md`. The bench's bare-core replica shows
three crossings at `ff` / 125 °C / 3.63 V for the candidate, as it does for the stock core; the
bench records that count without grading it.

### `psrr-dc` at `sf` / −40 °C / 2.97 V: [`20270101-162402-02885188-large-pair-psrr-dc`](20270101-162402-02885188-large-pair-psrr-dc.md)

| Circuit | `psrr_dc` (dB) | `psrr_1k` (dB) | `psrr_band_min` (dB) | `psrr_1m` (dB) | Grade |
|---|---:|---:|---:|---:|---|
| candidate (`sf_-40c_2.97v`) | 104.6926 | 65.5531 | 65.5531 | 13.5713 | PASS |
| stock bare core | 91.2586 | 67.3391 | 67.3391 | 15.8724 | PASS |
| stock with injector | 91.1425 | 67.5005 | 67.5005 | 15.5481 | PASS |

**PASS** on the bench's existing grades (`psrr_dc`, `psrr_1k` and `psrr_band_min` at least 60 dB). The band
minimum is 1.79 dB below the stock bare core and 1.95 dB below the stock core with the
injector at this corner, and 5.55 dB above the limit. `psrr_1m` has no limit and reads 2.30 dB
below the stock bare core. Only this corner was run. The stock with-injector record's own
worst corner is `sf_125c_3.63v` (65.64 dB), which this study did not run for the candidate.

### Pinned 45-corner `output-voltage-tc`: [`20270101-164650-2e8a74cc-large-pair-output-voltage-tc`](20270101-164650-2e8a74cc-large-pair-output-voltage-tc.md), check [`20270101-164650-2e8a74cc-large-pair-output-voltage-tc-check`](20270101-164650-2e8a74cc-large-pair-output-voltage-tc-check.md)

| Quantity | Over 45 corners | Worst corner | Limit |
|---|---|---|---|
| Box TC | 21.52–23.57 ppm/°C | `sf_-40c_2.97v` | < 50 |
| VREF over −40…125 °C | 1.193111–1.201093 V | | 1.176–1.224 V |
| Peak Iq | 43.09–45.00 µA | `fs_-40c_3.63v` | < 50 µA |
| Regulated samples | 720 of 720 | | all |

**PASS, 45 of 45 sweeps** on the screen limits; the fleet record's own verdict is PASS.
The bench's three outer temperatures run the same in-deck sweep, so the 45 corners are 15 distinct
(process, supply) sweeps, each recorded three times.

## Run notes

- The issue asked for the diagnosis and the key screen to run locally. This host's rules send
  multi-corner SPICE to the batch fleet, so the key screen ran there. The diagnosis, re-null
  and load probes are single-corner decks run one process at a time on the dispatch host.
- The candidate's key-corner screen took three submissions. The first measured the same five
  passes, then failed to store its logs (`presigned PUT was rejected: HTTP 503 (SlowDown)`), so
  the harness wrote no record. The second lost its 3.30 V job to `batch_no_capacity` (shared
  vCPU budget) after the 600 s capacity wait. The third is the record above.
- `psrr-dc` took two submissions: the first was refused with `batch_no_capacity` after the 600 s wait.
- `output-voltage-tc` took three submissions. The first was refused with `batch_no_capacity` on all three
  supply groups after the 600 s wait. The second was admitted for launch 14 minutes after submission;
  this session was then paused for a Loom daemon roll and its submit clients were stopped mid-launch
  (`client terminated by SIGTERM`), so no instance started. The third is the record above.
- Jobs this session left queued or admitted without an instance were withdrawn with `klt sim --cancel`
  (state `cancelled` confirmed for each): `klt-sim-3d08549acea67f060d711227cfd9` (key screen),
  `klt-sim-faa7b819a4b3b38bddbd5d20c422` (PSRR), `klt-sim-af3372125af4453cc55595c6137a`,
  `klt-sim-47fa0fbf3dbe255344d34debfe4c`, `klt-sim-9a5fe6cc7bbd4047862eb7a414e6`,
  `klt-sim-af3372125af4453cb47a3134d725`, `klt-sim-47fa0fbf3dbe25532174f4fc8b40` and
  `klt-sim-9a5fe6cc7bbd4047d079b2cd2619` (45-corner). The last three each kept a 32 vCPU launch
  reservation in `klt sim --list-jobs` for some minutes after the cancel; all three were gone by 16:53Z.
- Fleet use behind the 7 committed fleet records: 14 jobs, 287 s of job time on Spot (13 jobs on
  m6i.4xlarge; the 3.30 V job of `20270101-154806` on c7i.4xlarge), 247 s of ngspice time. The fleet
  reports no dollar figure; the issue budgeted 5 USD.
- 3 of this study's fleet records report a dirty tree (`20270101-152550-90daa9e1-stock-k-injector-key-corners`, `20270101-152550-90daa9e1-stock-k-key-corners`, `20270101-154806-90daa9e1-large-pair-key-corners`):
  untracked evidence files of this study were present when they ran. No tracked file differed
  from the named commit.
