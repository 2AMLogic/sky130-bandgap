# divider-tap-trim: a magnitude-only trim at the #1029 divider tap

Issue #1031. A study, not a design-in. Nothing here edits
`design/bandgap_core.sch`, a ratified row or limit, an envelope or an existing
record.

## Result

**A tap trim on the #1029 output divider moves VREF by 63.3 mV each way in
2.44 mV steps without a resolvable change in box TC.** Across 53 codes and 15
process and supply corners the largest change from code 0 is 0.0077 ppm/°C,
against a bench resolution of 0.034 ppm/°C. The DR-002 trim on R2 moves the
stock core's box TC by 6.03 to 6.29 ppm/°C per code.

| Question | Answer | Record |
|---|---|---|
| How much does the R2 trim move box TC? | +6.26 (`tt`), +6.03 (`sf`), +6.29 (`fs`) ppm/°C per downward code at 3.30 V | [stock comparison](records/20270101-171302-57825afc-stock-r2-trim-tc.md) |
| How much does a tap code move box TC? | At most 0.0077 ppm/°C, below resolution. Box TC is 31.23 to 37.94 ppm/°C at every code and corner. | [study](records/20270101-171408-d7254c07-study.md) |
| DR-005 trim row at 27 °C | Limits met at all 15 corners: 63.30 mV up, 63.30 mV down, 2.440 mV largest step, 53 levels (5.73 bits) | [study](records/20270101-171408-d7254c07-study.md) |
| DR-002 engineering checks | 75 of 75 pass | [study](records/20270101-171408-d7254c07-study.md) |

These are nominal, unloaded, schematic-level results. "What this does not
show" lists what stands between them and a usable trim, starting with the
tap's output resistance.

## The proposal

The #1029 divider is 260 identical units in series with the tap 14 units
below the regulated node. One unit is 4.88 mV at the tap, over the 3 mV step
limit. The proposal keeps the 260 units and adds one half-value element at
each end of the chain: two of the same units in parallel. A metal strap
shorts one of the two pairs.

```
state a (even codes)                    state b (odd codes)

VCORE ──┬──────┐  top pair strapped     VCORE ──┬──────┐  top pair in circuit
        R      R  (both ends on VCORE)          R      R
        └──┬───┘                                └──┬───┘
           R  ┐                                    R  ┐
           :  │ j units                            :  │ j units
           R  ┘                                    R  ┘
           ├──── VREF (metal tap)                  ├──── VREF (metal tap)
           R  ┐                                    R  ┐
           :  │ 260 − j units                      :  │ 260 − j units
           R  ┘                                    R  ┘
        ┌──┴───┐                                ┌──┴───┐
        R      R  bottom pair in circuit        R      R  bottom pair strapped
        └──┬───┘                                └──┬───┘  (both ends on VSS)
          VSS                                     VSS
```

The chain is 260.5 units in either state. Moving the half unit from the bottom
to the top lowers every whole-unit tap by half a unit, so whole-unit taps and
one strap give half-unit steps.

### Code map

Code `c` runs from −26 to +26. With `h = 28 − c`:

- **Strap:** `h` even is state a, `h` odd is state b.
- **Tap:** `j = floor(h / 2)` series units above it.
- **Ratio:** VREF = VCORE × (493 + c) / 521.

| Code | State | Units above tap, `j` | Ratio | Tap at 27 °C, `tt` / 3.30 V |
|---:|---|---:|---:|---:|
| +26 | a | 1 | 519/521 | 1.263748 V |
| +25 | b | 1 | 518/521 | 1.261313 V |
| +2 | a | 13 | 495/521 | 1.205308 V |
| +1 | b | 13 | 494/521 | 1.202873 V |
| **0** | **a** | **14** | **493/521** | **1.200439 V** |
| −1 | b | 14 | 492/521 | 1.198004 V |
| −2 | a | 15 | 491/521 | 1.195569 V |
| −25 | b | 26 | 468/521 | 1.139564 V |
| −26 | a | 27 | 467/521 | 1.137129 V |

Code 0 is the reference tap position, `j` = 14, in state a. All 53 codes are
in the study record.

### Geometry and counts

- **Unit:** `sky130_fd_pr__res_high_po`, W = 1 µm, L = 5 µm, 2,003.84 Ω. It is
  the core's own coarse unit and the reference divider's unit.
- **Count:** 264 units. 260 in series, as in the reference, plus two parallel
  pairs.
- **Every unit is the same cell.** The half step is two whole units in
  parallel, not one short unit, because a short unit does not track a long
  one over temperature. A 1.9155 µm unit is half of a 5 µm unit at 27 °C, but
  the ratio runs from 0.5022 at −40 °C to 0.4956 at 125 °C, a 1.3 % drift. The
  parallel pair is 0.5000 at every temperature
  ([`probes/units.cir`](probes/README.md)).

### Core

Unchanged at every code: R1 is 7 coarse units (14.03 kΩ), each R2 leg is
55 coarse + 22 fine units (122.14 kΩ), K = R2/R1 = 8.707. The trim does not
touch R1, R2 or the core's fine ladder.

### Loading

- **On the core:** 522.0 kΩ at every code, in both states. The reference is
  521.0 kΩ, so the chain draws 4.7 nA less (0.19 %).
- **On the tap:** none in this bench. The TC bench attaches only a solver seed
  to VREF, as it does for the reference.
- **Tap output resistance changes with the code.** Calculated from the ideal
  ratio: 2.0 kΩ at +26, 26.5 kΩ at 0, 48.5 kΩ at −26. The reference measured
  26.49 kΩ at its tap. The same 500 kΩ load would pull the tap down by about
  5 mV at +26, 61 mV at 0 and 101 mV at −26. A loaded tap therefore has
  different steps and travel; the figures here are for an unloaded tap.

### Selection

Metal, fixed per die or per run, as DR-002 chose for the R2 ladder: one jumper
from VREF to one of 27 tap nodes, and one strap across the top or the bottom
pair. There is no switch device in the ladder. Coded switches are not
proposed: the strap position carries the chain current, so a switch there
would put its on-resistance, and that resistance's temperature coefficient,
into the ratio.

### Area

Footprints before routing and packing, at DR-026's 10.49 µm² per coarse unit,
against its 2,972.972 µm² of headroom.

| Item | Units | Area (µm²) |
|---|---:|---:|
| Ladder | 264 coarse | 2,769.0 |
| Reference divider, for comparison | 260 coarse | 2,727.0 |
| #1029's extra R2 units | 12 coarse + 4 fine | 125.9 to 167.8 |
| **Ladder plus R2 units** | | **2,894.9 to 2,936.8** |

That is 97.4 to 98.8 % of the headroom, 42.0 µm² more than #1029. The 27 tap
nodes, the jumper and the strap are not sized, and nothing is left for
routing, packing or an output buffer.

### Code 0 against the reference

The pin at code 0, against the #1029 record at the same corner, over all 15
corners:

| Quantity | Change from the reference |
|---|---:|
| VREF at 27 °C | +0.130 to +0.131 mV |
| Box TC | −0.0001 to +0.0017 ppm/°C |
| Regulated node at 27 °C | −0.9 to 0.0 µV |
| Supply current at 27 °C | −13.8 to −13.5 nA |
| Peak supply current | −13.1 to −12.9 nA |

The voltage change is the ratio, 493/521 against 246/260. The supply-current
change is the 4.7 nA the chain no longer draws, counted about three times: the
supply feeds the output branch, the amplifier tail that mirrors it, and the
amplifier's two mirror branches, which together carry the tail current again.

## Why one sweep reads every code

A metal tap draws no current, and this bench puts nothing on VREF but a
solver seed. The circuit is therefore the same wherever the pin sits within a
state, and the chain's whole-unit nodes are the unloaded tap voltages. Each
state needs one deck:

- **Pin at code 0**, state a: reads the 27 even codes at 15 corners.
- **Pin at code −1**, state b: reads the 26 odd codes at 15 corners.

Every reading is one code held for the whole 16-point sweep from −40 to
125 °C. The 27 °C value is the linear interpolation between the 26 °C and
37 °C points, which is what the manifest's own `vref_27` does; the two agree
on the pin.

Two further decks test the claim. They move the pin, and its seed, to code
+26 and to code −26 at 2.97 V and re-read all 27 state-a codes at five
process corners. All 270 code readings (27 °C, minimum and maximum each) match
the full-matrix record to the last reported digit. State b has no such deck;
its 26 codes are read on chain nodes of the pin −1 deck, except code −1
itself.

This reuse holds for an unloaded tap only. With a DC load the loaded code
changes the circuit and each code needs its own deck.

## Measurement resolution

The bench resolves a box-TC difference of 0.034 ppm/°C. A difference of two
box TCs rests on four sweep extremes, each good to the solver's relative
tolerance (1.2 µV at 1.2 V) plus half of the seventh digit klt reports
(0.5 µV). The changes the study finds, up to 0.0077 ppm/°C, are that seventh
digit: one microvolt on one extreme is 0.005 ppm/°C.

For a pin check, the study compares the VREF pin and each tap with the
corresponding full-matrix tap. The allowed differences are 3.4 µV at 27 °C
and at each sweep extreme (two readings at 1.7 µV each) and 0.034 ppm/°C
for box TC (four extremes). A discrepancy above either bound leaves that
corner ungraded for both DR-005 and DR-002.

The result is expected. Every unit is the same cell, so each tap is a fixed
fraction of the regulated node at every temperature, and the box TC is a
ratio of voltages on one node.

## Metal-stage K adjustment

A calculation, in the [study record](records/20270101-171408-d7254c07-study.md).
One increment is one fine R2 unit per leg, set once in metal for the mask and
not per die.

- **Unit:** 542.12 Ω, of which 379.705 Ω is head and end. The coarse unit is
  2,003.84 Ω, a ratio of 0.271. One increment is 0.0386 of K.
- **Resolution:** 6.03 to 6.38 ppm/°C per increment on the stock core. On the
  #1029 core at `tt` / 3.30 V it is 1.9 ppm/°C up and 2.4 ppm/°C down beside
  the null, and 3.9 ppm/°C per increment further down
  ([five local probes](probes/README.md)). The filed goal of about 2 ppm/°C
  is met only beside the null.
- **A finer increment cannot be a shorter unit.** A 2 ppm/°C increment would
  be 170 to 275 Ω, below the 380 Ω head and end of any series unit. Three
  fine units in parallel give 181 Ω.
- **Estimated correction and residual:** if the layout moved the #1029 core by
  the seven increments the stock layout's VREF moved, box TC at `tt` / 3.30 V
  would read 46.4 ppm/°C, and removing seven units would recover 14.8 ppm/°C.
  The stock layout's box TC moved by only 5.2 to 6.1 increments' worth, so a
  correction sized from VREF alone would leave 2.3 to 5.6 ppm/°C.

## What this does not show

- **The tap under load.** Output resistance is 2 to 48 kΩ depending on the
  code, so the README's DC-load rating does not carry over, as #1029 already
  found. Travel and step under load are not measured. A buffer after the tap
  is not designed here.
- **Mismatch.** No Monte Carlo was run. Step uniformity, monotonicity and the
  zero TC change all rest on unit matching. A string of 260 units is
  monotonic between whole-unit taps by construction; the half step is
  monotonic only while the pair is between zero and one unit.
- **Resistor skew.** The five process corners use nominal resistors. `ll` and
  `hh` were not run.
- **Layout.** No layout, extraction or metal-option mask exists for the
  ladder, and the strap's own resistance is not modelled.
- **Startup, PSRR and the injector.** The TC bench omits the startup
  injector, which senses the tap in #1029's regression. No code other than
  the reference's was run on those benches.
- **Departure from DR-005's wording.** The trim row says "binary-weighted
  segments, `res_high_po`". This ladder is `res_high_po`, but it is a tapped
  string with one half step. Whether that satisfies the row is not decided
  here.
- **The one-sided question.** Both directions reach 5 %, so these results do
  not depend on `docs/ROADMAP.md`'s open question about "magnitude only". The
  question stays with the operator.
- **The K sizing.** It rests on one process corner and on treating the
  post-layout shift as a K change (#1003).

## Files and replay

| File | What it is |
|---|---|
| `run_divider_tap_trim.py` | Builds the ladder netlist and runs one state on the batch fleet |
| `study.py` | Grades the committed batch records; no simulation |
| `stock_r2_trim_tc.py` | Box TC of the stock core at every DR-002 code, from the archived record |
| `records/*-pin-c0.*`, `*-pin-cn1.*` | Full-matrix batch records, 15 corners each |
| `records/*-pin-cp26.*`, `*-pin-cn26.*` | Pin-check batch records, 5 corners each |
| `records/*-study.*` | The study: `.md`, `.json` and a `-codes.csv` with all 795 code readings |
| `records/*-stock-r2-trim-tc.*` | The stock comparison |
| `netlist-snapshots/` | The netlist each batch record ran |
| `probes/` | Single-corner local probes: five for the K sizing, one for the unit's temperature tracking |

The runner defaults to pin 0. Use `--dry-run` to build requests without
submitting them. The study requires full matrices with the pin at 0 and −1
in either order. Supply additional decks through `--pin-check`, which takes
several files and may be repeated.

Batch blockers and failed spread checks invalidate the corners covered by
that record. For each matrix and pin check, the study repeats the five
`renull-divider` operating-point checks on all 16 samples. It checks the
loop and VBE gaps as recorded and again as VA − VB and VA − VBQ, and the
two must agree within 1 µV. The sweep-wide extremes (`loop_gap_max`,
`va_min`, `vb_max`, `vbq_min`) must match the samples as closely, and a
`loop_gap_max` over 5 mV fails by itself. The supply-current summaries
(`iq_peak_ua`, `iq_floor_ua`, `iq_cold_ua`, `iq_27_ua`, `iq_hot_ua`) must match
the current samples within 0.00001 µA, and an `iq_floor_ua` that is not
positive fails by itself. A current over its 50 µA limit that agrees with its
samples is a measured result and does not affect the trim grades. The VREF
pin's summary must match its own samples. A failure in the record or on
replay leaves that corner ungraded for both trim grades.

One current flows down the divider, so its nodes rise in order from VSS
through a deck's codes to the regulated node. The study holds every tap's
sweep minimum, maximum and 27 °C value to that order, and the VREF pin to
0 V and the regulated node at each temperature. A tap out of order within
one deck is invalid evidence. A reversed step between the two decks is a
measured failure, and a large box-TC change that keeps the order is reported
as a result.

DR-002 also requires the regulated node's peak in **each** ladder state to
fall within 1.10–1.30 V. An out-of-range peak fails the regulation check
even if the other state passes.

NaN and infinity count as missing. A code has a box TC only if its 27 °C
voltage is positive and lies between its sweep extremes, within 1 µV for
rounding, and its minimum does not exceed its maximum. Any other code
leaves its corner ungraded. Without a code-zero box TC, the other codes
retain their readings and ΔTC is unavailable. A
missing current summary (`iq_27_ua` or `iq_peak_ua`) affects only its own
reference difference. Unknown durations appear as `n/a` in the fleet
table and its totals. If collection ends while a job is still running,
the study omits the cost bound. It exits 2 for incomplete evidence or a
failed trim grade. An input from outside the repository is recorded by file
name and sha256, without its path.

```sh
# fleet runs (each mints a new record)
python3 sim/divider-tap-trim/run_divider_tap_trim.py --pin-code 0
python3 sim/divider-tap-trim/run_divider_tap_trim.py --pin-code=-1
python3 sim/divider-tap-trim/run_divider_tap_trim.py --pin-code 26 --supply 2.97
python3 sim/divider-tap-trim/run_divider_tap_trim.py --pin-code=-26 --supply 2.97

# regrade the committed records without writing anything
R=sim/divider-tap-trim/records
python3 sim/divider-tap-trim/study.py \
  $R/20270101-170234-66a3d7cb-pin-c0.json $R/20270101-170236-66a3d7cb-pin-cn1.json \
  --pin-check $R/20270101-170239-66a3d7cb-pin-cp26.json $R/20270101-170242-66a3d7cb-pin-cn26.json \
  --print
python3 sim/divider-tap-trim/stock_r2_trim_tc.py --print
```

The runner edits the archived stock netlist
`sim/output-voltage-tc/netlist-snapshots/20261112-072452-f9871d93.spice`
through #1029's own `renull-divider` variant, then replaces only the divider.
Batch fleet, ngspice 47, open_pdks `f6eeac7`.

**Fleet use:** 8 Spot jobs, 40 corner runs, 151.0 s of engine time. The
records report no billed cost; the study record gives the bound that keeps
the issue under its $2 estimate.
