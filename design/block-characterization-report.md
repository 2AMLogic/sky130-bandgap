# Block-level characterization report — `bandgap-core` (sky130)

**T1/bronze checklist item 8 artifact** (the gap #39 flagged 2026-08-04 and #175's
2026-08-15 re-read confirmed still open). This is the single, current, block-level
roll-up of items 3–7's evidence — one row per **ratified** spec parameter
([DR-005](../spec/decision-records/DR-005-ratify-target-spec.md), amended by
[DR-006](../spec/decision-records/DR-006-psrr-frequency-qualification.md),
[DR-007](../spec/decision-records/DR-007-mcc-area-budget.md),
[DR-008](../spec/decision-records/DR-008-psrr-post-layout-margin-proposal.md)) —
with target, measured value, binding corner, verdict, and the evidence record each
verdict rests on.

**Coverage-honesty rule (this repo's own, restated so it travels with the claim
below): a FAIL is reported as FAIL, with its number, not omitted or rounded toward
the target.** One row (box-method temp coefficient, schematic and post-layout) fails
at every corner on the freshest evidence — the TC-floor disposition is an open
operator question tracked in #179, out of this report's scope to resolve. The
post-layout output-accuracy row (1b) also fails 15/15, now on the **high** side:
the extracted `vref_27` is 1.2268–1.2291 V (record `20261227-191637-333be490`;
extracted netlist, not silicon). The earlier ~1.00 V reading was an extraction
artifact (scalar per-net resistance spread over terminals;
[#974](https://github.com/2AMLogic/sky130-bandgap/issues/974), #613 / PR #991) and is superseded.
The remaining residual's extractor-convention question
([klayout-tools#11573](https://github.com/2AMLogic/klayout-tools/issues/11573)) has not been re-measured
here; [#1003](https://github.com/2AMLogic/sky130-bandgap/issues/1003) tracks it. See row 1b.

**Row 4b on the eleven-device layout passes 45 of 45 measured corners.**
The band minimum is 66.02–80.13 dB against the 60 dB floor, binding at
SF, 125 °C, 3.63 V (record `20261216-121758-ae4c8352`, 2026-12-16). It is the
first post-layout PSRR record on an extraction that keeps gate poly off
non-gate legs; the earlier record on the same GDS, `20261215-091421-17093ac6`,
failed 44/45 on a collapsed operating point. The extracted output still sits
2.5–4.2 % below its schematic. On that extraction row 5c measures line
regulation within 0.23 mV at every corner but misses its 1.14 V sanity floor
at four 125 °C corners (11/15), and row 8e starts in 1.41 ms at one corner,
SF, −40 °C, 2.97 V (44/45), which the `GDRV` net's parasitic capacitance
explains.

On the historical six-device layout, row 4b failed 25 of 45 corners (#285).
The original row 4d reproduced the collapse at schematic level at the same
corner (24.78 dB schematic, 22.75 dB extracted). Row 4e (#306) localized
the six-device loss. Cutting the
`MPC1`/`MPC2` diode-connected PMOS reference stack recovers the bench to PASS 45/45
(worst 65.64 dB), while cutting the `MNC` clamp changes nothing (≤0.25 dB at every
corner) — so the `MPC1`/`MPC2` attribution is no longer a corner-signature
inference. **The schematic half of the fix has landed (2026-12-15, #315)**: three resize
candidates were tried and rejected
([DR-011](../spec/decision-records/DR-011-startup-injector-psrr-fix-infeasible-by-resize.md)),
and the fix that clears every gate is DR-022's `mpc2_vs_flag` (MPC2's gate on
VSENSE plus a level-flag clamp on NG), now in `design/startup_injector.sch` at
DR-024's budgeted 2–6 uA of standing current — row 4d flips **FAIL 24/45 →
PASS 45/45** (worst 65.64 dB) and row 8a re-certifies 45/45 on it.
Rows 5c and 8e were re-measured on the eleven-device layout on 2026-12-16:
line regulation passes 15/15, and each bench carries the misses named above.
Rows 8b and 8d still describe the six-device cell.
The level-flag schematic passes both startup-ramp checks at all 45 corners.
The six-device layout meets the time limit and exceeds the 1 mV spread limit at 13 corners. Trim now has
current-design evidence and passes DR-002's engineering checks (issue #327), but
**fails** the literal DR-005 Trim row on range and ≥5-bit code coverage
(resolution passes; issue #333, row 2). Everything else — output
accuracy (schematic), Iq, supply operability, line regulation, area, and startup
self-starting — passes (schematic accuracy). The mismatch Monte Carlo passes only its
≥50 % harness sanity floor; the literal DR-005 3σ accuracy qualification **FAILS** — on the
sized 2026-12-19 campaign, with N now sufficient at every temperature — and remains
incomplete on joint coverage (row 1c). [#956](https://github.com/2AMLogic/sky130-bandgap/issues/956) tracks remediation; its derived diagnosis, `sim/monte-carlo-untrimmed/records/20261219-163028-d45bfd82-dr005-diagnosis-r5.md`, finds the failure joint (a 32.1 mV cold-to-hot excursion of the mean plus a 42.2 mV 3σ pair against the 48 mV window, either term fitting alone), names the mean's temperature excursion as the primary correction target, and screens a `mixed-r1` scenario at `tt`. Pairing the sweep maximum with −40 °C and its minimum with 125 °C gives a target of 2.2 % less total spread and a −7.7 mV nominal shift across the three qualification temperatures. Row 1c stays **FAIL** pending authorized qualification of a corrected design. **The startup-time row 8e's post-layout half flips the other
way, FAIL 45/45 → PASS 45/45**, for the same reason: the composed cell that used to
ship no injector now draws one. All of that is stated plainly below, not summarized
away.

## 0. Freshness / regeneration rule

- **Regenerated against**: the newest record under every cited `sim/*/records/`
  directory as of 2026-11-13 (issue #370, [DR-021](../spec/decision-records/DR-021-requalify-reference-evidence-under-open-pdks-f6eeac7.md)),
  on `main` at `64c42cad`. **Nineteen of the twenty** benches this report cites were
  re-run under the open_pdks pin `f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7` that issue
  #369 moved to. Exactly one was not — `monte-carlo-untrimmed`, row 1c and §3 item 6,
  which says so in its own cells. **No verdict in this report moved** — see the
  2026-11-13 revision note below for what did. **Updated 2026-12-19 (issue #370,
  DR-021 slice H):** `monte-carlo-untrimmed` now also cites an `f6eeac7` record —
  row 1c and §3 item 6 take its three `all` points from #435's campaign
  `20261219-163028-d45bfd82` and keep the 2026-08-17 record for the contributor
  breakdown, MC-off control and second-seed check; see "Revision 2026-12-19" at
  the end of this file.
- **Generated against**: commit `e8e2e46` (2026-09-09), the tip of `main` at the time
  this report was written (regenerated by issue #279, re-running the PSRR / Iq /
  startup benches — the five ratified rows issue #178/#193 left on superseded
  evidence — and re-deriving every other row from the newest record on disk).
  **Read every citation's own commit/record-id, not this header** — this report is a
  snapshot; a record it cites is authoritative for its own claim only as of that
  record's own `Repo state` field.
- **Historical six-device layout**: `layout/bandgap-core/reports/20260923-070209-dbd57a9/`
  (routed, DRC-clean, met2-DRC-clean, `klt lvs`-clean, `mismatch_count: 0`, **22/22
  devices matched — 16 core + the 6 startup-injector devices #285 drew in**,
  generated against the current chained-array `n_r2=51` design). It supersedes
  `20260817-020222-13476b7`, which is still on disk but is no longer cited by any row:
  rows 8b/8d, the last two holdouts, were restructured and re-run against the
  injector-inclusive record by issue #299. The November 24 revision describes
  the later split VDD route in `20261121-082021-3f43042b`. Row 5c records the
  effect of its repair. **Rows 4b, 5c and 8e** cite layout record
  `20261215-112700-c25182b6`, the eleven-device cell selected by
  `reports/LATEST`, and one parasitics snapshot of it.
- **This artifact is stale, not wrong, the moment any of the following changes**:
  a new `sim/output-voltage-tc(-post-layout)/`, `sim/monte-carlo-untrimmed/`,
  `sim/psrr-dc(-post-layout)/`, `sim/psrr-dc-with-injector/` (row 4d),
  `sim/psrr-injector-attribution/` (row 4e), `sim/quiescent-current(-post-layout)/`,
  `sim/startup-*/` record is appended, a new `layout/bandgap-core/reports/<stamp>/`
  lands, or a spec/DR is ratified/amended. **Regeneration rule**: re-derive every row
  below from the *newest* record under each cited `sim/*/records/` and
  `layout/bandgap-core/reports/` directory (not the ones named here) before relying on
  this report; `sim/README.md`'s "Draft-graded vs. ratified-graded records" section is
  the authoritative way to tell which record is graded against which spec vintage —
  read the record's own `**Claim**` line, never infer from its date or this report's.
  Whoever regenerates this report should append a **new** file revision noting the
  commit/report-dir it was generated against (this file is a normal committed doc, not
  an append-only `sim/` record, but should still name its own freshness basis in its
  first commit and every subsequent one).
- **A pointer to this rule also lives in [`sim/README.md`](../sim/README.md)** (added by
  this same change) so a reader who starts there is routed here.
- **Revision, 2026-09-23 (issue #292) — tool-claim correction only, no row re-derived.**
  §1, §3 row 7, and §4 asserted three things about `klt` that had gone stale since this
  report was generated: that `klt signoff --manifest` "does not work in this
  environment" (klayout-tools#1050, closed upstream 2026-08-16) and that `klt pex` "is
  still not implemented upstream" (klayout-tools Epic #709, closed 2026-08-14). Both are
  corrected in place, with the superseded claim quoted rather than deleted. **No
  measured value, verdict, binding corner, or citation in §2/§3 was touched** — the
  "Generated against `e8e2e46`" basis above still describes every row, and this revision
  is not a regeneration. It does change this file's bytes, which is deliberate: T1 item
  8 pins this report's `sha256`, so `./signoff/regenerate.sh` was re-run and
  `signoff/evidence/characterization.generic.json`, `signoff/block-manifest.json`, and
  `signoff/signoff-report.json` were re-committed with it.
- **Revision, 2026-09-23 (issue #285) — the composed cell now contains the startup
  injector, and six rows are re-derived against it.** `design/startup_injector.sch`
  had no layout, so every post-layout row in this report was a measurement of a
  circuit the schematic rows do not describe. It is now drawn into the composed cell
  (`layout/bandgap-core/reports/20260923-070209-dbd57a9/`, DRC-clean, LVS-clean at
  22/22 devices) and `layout/bandgap-core/reference.spice` carries its six devices
  too, so both sides of LVS stop sharing the omission. Rows **1b, 3b, 4b, 4c, 5c, 6b,
  7 and 8e** are re-derived from post-layout records appended the same day against
  that layout record; rows **8b and 8d** are deliberately **not** re-run (see their
  own rows and #299). Two verdict flips, both real and both disclosed: 8e's
  post-layout half FAIL 45/45 → **PASS 45/45**, and 4b PASS 45/45 → **FAIL 25/45**
  (tracked as #300). §3 items 3/4/5/7 are re-derived to match.
- **Revision, 2026-09-23 (issue #300) — row 4b's cause determined by a new
  schematic-level experiment; one row added, no existing row re-measured.** #285 changed
  two things at once in row 4b's record (the injector was added to the cell, *and* the
  injector was extracted), so that record alone could not say whether the PSRR collapse
  is a property of the design or of `klt extract --parasitics` (klayout-tools#2359, the
  defect implicated on rows 1b/6b at the time — an attribution #540 later refuted by
  measurement; the design-vs-extraction conclusion this bench established for row 4b
  is unaffected, since it rests on a schematic-level control, not on #2359). A new schematic-level bench,
  `sim/psrr-dc-with-injector/`, attaches `design/startup_injector.sym` to
  `design/bandgap_core.sym` with **no extraction step in the loop** and reuses
  `sim/psrr-dc/experiment.json`'s 45-corner matrix, measurements and DR-006 floor
  unchanged. It reproduces the collapse: **FAIL 24/45, `psrr_band_min` 24.78 dB at the
  same binding corner** `ff / 125 °C / 3.63 V`, median per-corner agreement with row 4b
  of 0.21 dB, exactly one corner differing in verdict. **Row 4d is new** (the bench and
  its record); rows **4b and 4c** gain that disposition and the new citation; **no
  measured value, verdict or binding corner on any pre-existing row changed** — row 4b is
  still FAIL 25/45 on the same record, now with its cause attributed. §3 items 5/7 and §5
  are updated to match. The remaining `MPC1`/`MPC2`-side circuit fix is deliberately not
  in this revision (see row 4d's own note and #300's scope); it is filed as **#306**.
- **Revision, 2026-09-24 (issue #299) — rows 8b and 8d re-derived against the
  injector-inclusive layout; the last superseded-layout citations in this report are
  retired.** #285's revision entry above left these two rows deliberately un-re-run,
  because their DUT was the extracted core wired to a *separately netlisted* schematic
  injector plus bare-core control instances — a construction that, against a cell which
  now draws its own injector, would have put two injectors on every DUT instance and
  silently made the controls injector-equipped, with nothing in the output saying so.
  **The decided DUT shape is the composed cell alone, with no schematic-level control.**
  Each bench now carries its own testbench (`tb_startup_stability_pl.sch`,
  `tb_startup_ramp_pl.sch` — `design/bandgap_core.sym` instances only, no
  `design/startup_injector.sym` anywhere) and its own `experiment.json`, which drops the
  control-dependent measurements **with a stated reason and a pointer to where the claim
  still lives** rather than silently. What is dropped: `imin_off_bare`, `i_off_bare`,
  `ncross_bare`, `dvref`, `i_standing`, `i_su_standing` (8b) and `vref_n`, `gn_n` (8d).
  Where those claims live instead: rows **8a/8c** (bare-core statements, schematic level,
  where the control is a real instance) and row **8e** (`gdrv_final`, the post-layout
  counterpart of `gn_n`, on this same composed cell). The injector-attach *cost* —
  `dvref`/`i_standing` — is **not representable** against a monolithic drawn cell and is
  no longer claimed post-layout; that is a real, disclosed reduction in this report's
  coverage, not a re-derivation. Rows **8b and 8d** are re-derived; §0's freshest-layout
  bullet, §2's "Reading the Startup row as one ratified claim" subsection and §3 item 7
  are updated to match. **No verdict changed in kind**: 8b stays PASS (8/8), 8d stays
  MIXED with its ratified `< 1 ms` half PASS 45/45; 8d's DR-010 consistency-check count
  moves 16/45 → **13/45**, which is now identical to row 8c's schematic-level count
  (12 of the 13 corners are the same corners). No other row was touched.
- **Revision, 2026-10-02 (issue #306) — the PSRR violation is now localized to a
  device by measurement; no verdict moves, and no fix lands.** #300's revision above
  closed the design-vs-extraction question but explicitly left open *which* of the
  injector's six devices dominates — row 4d attaches the whole cell at once, so the
  `MPC1`/`MPC2` attribution was a corner-signature inference. A new bench,
  `sim/psrr-injector-attribution/`, closes that: it runs the full 45-corner matrix on
  **five bodies that differ by exactly one GDRV-touching device branch each** (225
  ngspice points), cutting the netlist snapshot row 4d's own record measured rather
  than re-netlisting `design/`, so every number is corner-for-corner comparable to
  rows 4a/4d. Result (**new row 4e**): cutting `MPC1`/`MPC2` recovers **PASS 45/45**
  (worst 65.64 dB, vs. the bare core's 67.34 dB), cutting `MNI` recovers only to
  **43/45** (worst 48.48 dB), and cutting `MNC` recovers **nothing** (FAIL 24/45,
  ≤0.25 dB from `base` at every corner — the #52 railed-branch clamp is exonerated).
  **Reported honestly, the record's own verdict is `Overall: FAIL`** — 425 of its 429
  attribution assertions hold, and the 4 that do not are the limit of the claim: at
  `sf, 125 °C, 3.30/3.63 V` cutting the stack leaves **2.03/3.07 dB** unrecovered
  against the bare-core control, and at `ff, 125 °C, 3.30 V` / `sf, 125 °C, 3.63 V`
  cutting `MNI` instead recovers marginally *more* than cutting the stack (by 0.69 dB
  and 0.10 dB). So the stack is the **dominant** contributor, not the only one, and
  `MNI`'s own GDRV conductance is a measured hot-corner residual. **No fix lands in
  this revision, and not for lack of trying**: three device-resize candidates (a
  3-high `MPC1`/`MPC2`/`MPC3` stack, resizing `MNI`, and re-verifying the 3-high
  stack) were each investigated and rejected — see
  [DR-011](../spec/decision-records/DR-011-startup-injector-psrr-fix-infeasible-by-resize.md),
  which records why, including that the 3-high candidate's `sim/startup-stability`
  re-run was *inconclusive* (per-corner `gmin` homotopy stepping past the harness
  timeout), not failed. **Row 4e is new**; rows **4b and 4d** gain the measured
  attribution and the new citation; **no measured value, verdict or binding corner on
  any pre-existing row changed** — row 4b is still FAIL 25/45 and row 4d still FAIL
  24/45, on the same records. §3 item 5, §4's localization bullet and §5 are updated
  to match. The remaining circuit fix plus its whole layout/DRC/LVS/post-layout
  re-sim cycle is tracked in **#315**; #306 stays open until its own criteria can be
  checked against that work. This revision changes this file's bytes, so — as with the
  #292 revision above — `./signoff/regenerate.sh` was re-run and
  `signoff/evidence/characterization.generic.json`, `signoff/block-manifest.json` and
  `signoff/signoff-report.json` were re-committed with it.
- **Revision, 2026-10-02 (issue #315) — DR-011's three-high-stack candidate is
  dead on *startup margin*, not on convergence; a non-resize `NG` clamp is the
  surviving half; no verdict moves.** The #306 revision above left two things
  open: whether that candidate survives its own `sim/startup-stability`
  regression, and what a *non-resize* fix for `MNI`'s residual GDRV conductance
  would look like. Both are answered, in
  [DR-012](../spec/decision-records/DR-012-startup-injector-psrr-ng-clamp-and-stack-height-margin.md),
  and neither answer moves a verdict. (i) A second bench,
  `sim/psrr-injector-candidates/`, is the **ADD-side counterpart** of row 4e's
  cut-side attribution: it adds candidate devices to the same committed snapshot
  row 4d's FAIL was measured on, and runs the same 45-corner matrix (**new row
  4f**). It records the three-high stack alone at **27/45** (worst 30.35 dB,
  reproducing DR-011's hand-run FAIL 18/45) and the two-device candidate
  `+MPC3` + `+MNG` at **45/45** (worst 65.64 dB). (ii) **That 45/45 is still not
  a fix**: a targeted 11-point probe of `sim/startup-stability`'s own
  degenerate-region window — the only quantity needed, at 340 s per body instead
  of 6.4 ks, validated against the committed record to within 1.5 % on the stock
  design — measures `+MPC3` taking the matrix's tightest `itrav_min` corner
  (`ss, 125 °C, 2.97 V`) from **6.87 nA (6.9× the 1 nA floor) to 0.65 nA, below
  it**, while `+MNG` alone costs 3 %. So the device that buys the hot corners is
  the device that breaks the startup floor, and DR-011's candidate 1 is dead for
  a *measured margin* reason rather than an inconclusive run. (iii) The
  certifying 45-corner regression is also unaffordable here, priced rather than
  asserted: that bench's 251-point DC sweep costs **≈ 114 s + ≈ 25 s per sweep
  point ≈ 1.8 h per corner** on an x86_64 Linux sweep host (≈ 17–33 h for the
  matrix), against 285.8 s for the identical deck and corner on the Darwin host
  that minted its 45/45 record — and ≈ 10× faster again under `ngspice-47`, per
  that bench's own record chain; filed as **#320**.
  **Row 4f is new**; **no measured value, verdict, binding corner or
  citation on any pre-existing row changed** — rows 4b/4d keep their FAIL
  verdicts and their records, because `design/startup_injector.sch` is
  unchanged. §4's PSRR bullet is updated to match. This revision changes this
  file's bytes, so `./signoff/regenerate.sh` was re-run and
  `signoff/evidence/characterization.generic.json`, `signoff/block-manifest.json`
  and `signoff/signoff-report.json` were re-committed with it.
- **Revision, 2026-11-13 (issue #370 / [DR-021](../spec/decision-records/DR-021-requalify-reference-evidence-under-open-pdks-f6eeac7.md)) — every cited bench
  re-qualified under open_pdks `f6eeac7`; no verdict, binding corner or disposition
  moved.** Issue #369 moved this repo's open_pdks pin from
  `c6d73a35f524070e85faff4a6a9eef49553ebc2b` to
  `f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7`, which invalidated this report's freshness
  basis for every row at once: each row cited a record minted under the old pin. DR-021
  re-ran the reference set on the Spot batch fleet, and this revision re-derives the rows
  from those new records. **Nineteen benches now carry an `f6eeac7` record**; the
  per-bench old→new index and the per-measurement deltas live in DR-021, not here. What
  actually changed in this file:
  - **Citations**, on rows 1a, 1b, 2, 3a, 3b, 4a, 4b, 4c, 4d, 4e, 4f, 5b, 5c, 6a, 6b, 8a,
    8b, 8c, 8d, 8e, and in §3 items 5–7.
  - **Three last-printed-digit updates**, none of which changes a verdict or a binding
    corner: row 1b's `vref_27` range 1.193300–1.199550 V → **1.193297–1.199547 V**; row
    4f's check denominator 317 → **363** and its body count 3 → **4** variants / 135 →
    **180** points (the re-qualified candidates record carries a fourth variant,
    `ngclamp`, that the superseded one did not — the two unmet ceiling checks are the
    same two, at the same two corners, to the same 2.018/3.062 dB).
  - **One rounding correction** carried over from an earlier revision, not a new
    measurement: rows 8d and 8e printed `gdrv_final`'s floor as 1.598 V where both the
    superseded and the re-qualified record read **1.597262 V**; it now reads 1.597 V. The
    records' own text is append-only and is not edited.
  - **Row 8a's citation jumps two records, and that is disclosed rather than absorbed.**
    This row cited `20260909-232410-e8e2e46`. Since then `sim/startup-stability/` minted
    `20261015-133821-9f956c4`, which this report never cited and which **failed 10 of 45
    corners** (`itrav_min` / `imin_off_su` / `i_off_su`, all at 125 °C). Those failures
    **do not reproduce** under `f6eeac7`: the new record passes all 15 measurements at all
    45 corners. DR-021 records that it did not investigate whether the old failures were a
    PDK effect or a transient of that run, and neither does this report — the row's PASS
    rests on the new record, not on the one it skipped. `dvref`'s maximum more than
    doubled over that record (6.6 mV → 14.7 mV) but stays inside its ±20 mV bound, so no
    ratified row is affected.
  - **`error-amp-offset-mc` is re-qualified in this same change** (DR-021 slice F), and
    it is the **one** bench in the set whose numbers are not reproduced to the printed
    precision. That is a property of Monte Carlo, not a result that moved: the MC-off
    control point is bit-identical, the mismatch draws are not, because the batch backend
    derives each sample's seed from klt's `monte_carlo` contract instead of replaying the
    superseded record's `setseed` loop — a different draw stream by construction, on any
    platform. The largest move is σ(`dvbe1`) at −40 °C (−15.1 %), whose `anchor_sigma`
    check is graded against a published value and stays well inside its band. The verdict,
    all 6 cross-point checks and `budget_closure` are unchanged. §3 item 6 carries the
    numbers and the caveat; DR-021 slice F carries the fact that this run cannot separate
    the pin, the platform and the seeding scheme, and why nothing here depends on it.
  - **One bench was deliberately not re-qualified**, and its rows now say so instead of
    silently citing a pre-pin record as "the newest on disk": `monte-carlo-untrimmed`
    (row 1c, §3 item 6) has three newer batch attempts on disk and every one lost samples
    — **#444** — so the 2026-08-17 record stays the cited evidence even though it is not
    the newest file in its directory. It is indexed in DR-021's "Not yet re-qualified"
    table, and it is now the only pre-`f6eeac7` evidence this report rests on.
  - **Layout reports are out of scope of the re-pin by construction** — their DRC / LVS /
    extraction verdicts come from KLayout's curated sky130 deck at a pinned `klt`, not
    from the open_pdks ngspice model cards `f6eeac7` changed — so §3 items 3/4 and row 7
    keep their `20260923-070209-dbd57a9` citations unchanged, and the post-layout benches
    re-ran against that same layout record and the same reused parasitics snapshot.
  - **This revision changes this file's bytes**, so — as with the #292, #306 and #315
    revisions above — `./signoff/regenerate.sh` was re-run and
    `signoff/evidence/characterization.generic.json`, `signoff/block-manifest.json` and
    `signoff/signoff-report.json` were re-committed with it.
- **Revision, 2026-11-24 (issue #621) — all seven post-layout benches re-run on #620's
  thick-oxide record; every one FAILs, dominated by that record's unrouted VDD split.**
  `layout/bandgap-core/reports/LATEST` now selects
  `layout/bandgap-core/reports/20261121-082021-3f43042b` (issue #620 via PR #627:
  thick-oxide geometry, HV-DRC/ERC/flavour clean, LVS `mismatch_count: 5`, composed
  bbox 75,481 µm², store-backed GDS resolved through its artifact manifest since this
  issue). The seven records of 2026-11-24 — one per bench, each superseding its
  predecessor and all sharing one PDK-bound parasitics snapshot (pex spice sha256
  `b4e37d42…`, flavour-gated clean at 19 nfet + 54 pfet `g5v0d10v5` wrappers) —
  **FAIL at every corner** with `vref` riding `VDD − 0.24…0.3 V`: rows 1b/3b
  (`vref_27` 2.603–3.504 V), 4b (`psrr_dc` −3.6…+0.3 dB), 5c (31–38 %/V), 6b
  (52–309 µA), 8b/8d/8e (startup numbers that characterize a supply-tracking output,
  not a working reference). **Attribution**: the record's own `bus-summary.json`
  states `VDD` has 2 drawn components (its inter-block table marks VDD `routed: NO`),
  and the extraction strands `amp_pmirr` n-well/gate fingers and 11/16 `amp_cc`
  VDD-spine fingers on floating islands — a DC repair probe of those islands moves
  `vref_27` 3.06 → 1.00 V at tt/27 °C/3.30 V, so the connectivity split, not the
  oxide geometry, dominates these verdicts. The layout-side fix is tracked in
  [#669](https://github.com/2AMLogic/sky130-bandgap/issues/669). Per this section's
  own rule the newest record under each cited `sim/*/records/` directory is
  authoritative for its own claim; this revision does not re-derive the §2 rows from
  the failing records (they are superseded-in-waiting of #669's corrected layout),
  and the rows' pre-thick-oxide citations stay as the last measurements of a
  regulating extracted core. `./signoff/regenerate.sh` was re-run with this change.

## 1. What `klt signoff` already produces, and what it does not

Per this issue's own instruction, this was evaluated **before** hand-rolling the table
below.

- **Envelope-aggregation mode (`klt signoff <files...>`) works and is used**: running it
  against the freshest layout report's own four `klt`-envelope JSON files —

  ```
  klt signoff layout/bandgap-core/reports/20260817-020222-13476b7/{drc,met2-drc,lvs.combined,extract}.json
  ```

  returns `status: "pass"`, `check_count: 4`, `passed_count: 4`, `failed_count: 0`,
  `provenance_consistency.ok: true` — a machine-checked, cross-validated (same
  input-layout `content_hash` on every check) confirmation of DRC, the met2 DRC
  supplement, LVS (11/11 nets, 16/16 devices matched, `mismatch_count: 0`), and
  extraction agreeing on one input. That result backs item 3/4's rows in Section 2
  directly, instead of this report re-deriving pass/fail by hand. Re-run directly for
  this regeneration (issue #279), not merely re-cited.
- **Tier-verdict mode (`klt signoff --manifest`) works, and is now this block's T1
  verdict of record** (corrected 2026-09-23, issue #292 — see the revision note in §0).
  `signoff/block-manifest.json` + the committed, mechanically re-graded
  `signoff/signoff-report.json` are the authoritative per-item T1 reading for this
  block; [`signoff/README.md`](../signoff/README.md) explains the verdict row by row and
  CI re-grades it on every push/PR. **This report is no longer the T1 checklist's
  reading**; it remains item 8's own evidence artifact (the aggregated per-spec-row
  roll-up in §2), cited from that manifest via
  `signoff/evidence/characterization.generic.json`.

  The earlier revision of this section recorded the opposite, correctly for its time:
  the then-pinned `klt` build (`0.2.0`, `uv tool install`) could not locate
  `docs/design-evidence-tiers.md`, because the doc-parsing modes computed that path
  relative to the installed package's own site-packages location, which resolves only
  for an in-place source checkout and not a packaged install — and there was no
  `--tiers-doc` override flag. That was a packaging gap in `klt` itself, generic to any
  consumer installing it the documented way, and was filed upstream per this repo's
  friction protocol as
  **[2AMLogic/klayout-tools#1050](https://github.com/2AMLogic/klayout-tools/issues/1050)** —
  **closed upstream 2026-08-16**. `--tiers-doc` is exactly how `signoff/regenerate.sh`
  now grades (against a vendored, pinned copy of the checklist doc).

  What has *not* changed: items 5–7 (PVT vs. ratified spec, Monte Carlo, post-layout)
  are still graded by hand below, and are still **uncited** in the manifest. This repo's
  `sim/*/records/*.json` use **this repo's own** corner-run/record schema
  (`record_id`/`matrix`/`corners`/…), not `klt`'s `schema_version`/`kind` envelope
  contract (`klt` has no `sim` verb of its own), so a working `--manifest` mode still
  needs a translation step for items 5–7 that items 3/4 do not — citing a near-miss
  envelope to turn those rows green is the documented anti-pattern, not a shortcut.

## 2. Per-ratified-spec-row scoreboard

Read against DR-005's eight rows (Output reference, Trim, Temp coefficient, PSRR,
Supply, Iq, Area, Startup), each amended where a later DR applies.

| # | Parameter | Target | Measured (binding corner) | Verdict | Evidence |
|---|---|---|---|---|---|
| 1a | Output reference — untrimmed, corner-matrix half (schematic) | 1.20 V ±2 % (1.176–1.224 V), −40…125 °C | `vref_27` 1.210068–1.212093 V; `vref_min` 1.186028–1.189076 V — inside the [1.176, 1.224] V window at **every** corner (this row's own `vref_min`/`vref_27`/`vref_max` measurements all pass; the bench's separate `tc_ppm` measurement is what fails, see row 3a — the two are graded independently within the same corner run) | **PASS 45/45** — a verdict flip from the pre-#193 evidence, which measured `vref_min` as low as 1.12969 V (below the floor at every corner) | `sim/output-voltage-tc/records/20261112-072452-f9871d93.md` (re-qualified under open_pdks `f6eeac7` by #370/[DR-021](../spec/decision-records/DR-021-requalify-reference-evidence-under-open-pdks-f6eeac7.md); `Supersedes` the post-#193 record `20260817-015751-13476b7`, whose per-corner `vref_27`/`vref_min`/`vref_max` it reproduces to the printed precision at all 45 corners) |
| 1b | Output reference — untrimmed, corner-matrix half, post-layout (extracted) | same | `vref_27` **1.2268–1.2291 V** and `vref_max` 1.2311–1.2327 V, both above the 1.224 V ceiling at all 15 corners; `vref_min` 1.2069–1.2113 V (inside the window). Extracted netlist, not silicon; layout `20261215-112700-c25182b6`, graph-based extraction at `klayout-tools==0.10.1`. **Residual:** +17 mV against the schematic, attributed to resistor-chain interconnect; a head/contact term counted twice is only the leading hypothesis for part of it (`sim/pex-native/README.md`, "Same-temperature attribution" and "Disposition"; #990 / PR #993). The extractor's terminal convention (klayout-tools#11573) has not been re-measured here (#1003). **History, superseded:** the 1.002–1.007 V reading of `20261124-181216-d436ab4c` was an extraction artifact, from how `klt`'s scalar per-net resistance was spread over terminals ([#974](https://github.com/2AMLogic/sky130-bandgap/issues/974) single-corner probes; #613 / PR #991 re-extraction). Earlier attributions to klayout-tools#800 and #2359 were withdrawn or refuted (#283, #540; see `sim/output-voltage-tc-post-layout/README.md`) | **FAIL 15/15** (high side) | [`sim/output-voltage-tc-post-layout/records/20261227-191637-333be490.md`](../sim/output-voltage-tc-post-layout/records/20261227-191637-333be490.md) (`Supersedes` `20261124-181216-d436ab4c`) |
| 1c | Output reference — untrimmed, mismatch-MC half (3σ, N≥300, local mismatch, `tt_mm`) | The record's own per-point PASS/FAIL gate: ≥50 % of converged draws inside the ±2 % window — a **sanity floor**, per the record's own caveat, not itself the literal 3σ spec threshold | Yield (of draws that reached the operating solution) inside [1.176, 1.224] V, on record `20261219-163028-d45bfd82` under open_pdks `f6eeac7`: **80.99 %** (7 864 of 9 710; −40 °C) / **97.20 %** (4 860 of 5 000; 27 °C) / **91.92 %** (4 596 of 5 000; 125 °C). Binding: **−40 °C** (80.99 %, above the 50 % sanity floor; also the only temperature where draws missed the operating solution — 3 290 of 13 000, a startup observation under issue #10, not a mismatch one) | Three separately graded verdicts (issue #334). **(i) Evidence existence: PRESENT.** **(ii) Harness sanity floor (≥50 % in window): PASS** — a verdict flip from the pre-#193 evidence, which measured 0.00 % yield at 125 °C; this is a sanity check, not conformance. **(iii) DR-005 spec (mean ± 3σ inside [1.176, 1.224] V): FAIL** — mean/sample σ/mean±3σ: −40 °C 1.21847 V / 6.660 mV / [1.19849, 1.23845] V (upper bound 14.4 mV outside); 27 °C 1.21045 V / 7.111 mV / [1.18912, 1.23178] V (upper bound 7.8 mV outside); 125 °C 1.18641 V / 7.394 mV / [1.16423, 1.20860] V (lower bound 11.8 mV outside) — outside the window at every temperature, as on the superseded record; empirical yield 80.99 % [80.19, 81.76] / 97.20 % [96.70, 97.64] / 91.92 % [91.13, 92.66] (Clopper-Pearson 95 %). Converged N is 9 710 / 5 000 / 5 000 — at or above N≥300 at every temperature, where the superseded record had only **238** at −40 °C. Disclosed: a 3σ calculation is parametric, not an empirical confidence guarantee (the −40 °C set is not normal, so its parametric bound is indicative); `tt_mm` is local mismatch at the nominal process point only; joint process×mismatch coverage is **unavailable** and the process-corner extrema (row 1a) are deliberately not combined with the MC spread. [#956](https://github.com/2AMLogic/sky130-bandgap/issues/956) tracks remediation against the ratified DR-005 limits. **Diagnosed 2026-12-20 (#956, from committed evidence, no new simulation):** `sim/monte-carlo-untrimmed/records/20261219-163028-d45bfd82-dr005-diagnosis-r5.md` — the failure is joint: the mean's cold-to-hot span (32.1 mV, 43 % of the demand) plus the 3σ pair at the two extremes (42.2 mV, 57 %) demand 74.2 mV of the 48 mV window, 26.2 mV over, which is exactly the 14.4 + 11.8 mV excesses; each term fits the window alone (spread around a centred mean +4.0 / +2.7 / +1.8 mV; excursion with zero spread +5.5 / +13.6 / +10.4 mV). The excursion is the term the offset budget does not carry (`design/error-amp-offset-budget.md` §10 grades the spread around a centred mean) and is the primary correction target: at the campaign's 32.055 mV span (160.5 ppm/°C), σ must fall to ×0.378 to fit the 48 mV window. The idealized area estimate is ×6.99 if every mismatch contributor scales with inverse square-root area. The campaign's cold set is 25.3 % censored (deck `.nodeset v(gdrv)=2.2`); the uncensored sibling deck `20261113-140022-64c42cad` reads σ 6.917 mV / mean 1.217152 V at −40 °C and leaves the cold upper bound 13.9 mV outside, so the verdict does not rest on the censoring. **Candidate scenario.** At `tt` / 3.30 V, `mixed-r1` (box TC 34 ppm/°C, 33/45 corners on the operating point) fits the three qualification temperatures with 2.2 % less total spread and a −7.7 mV nominal shift (rounded, zero margin). This scenario pairs the sweep maximum with −40 °C and its minimum with 125 °C and uses the campaign sigmas before applying the common spread factor. The corrected design needs an authorized qualification campaign and a new qualification record superseding the one diagnosed | For the `all`-family distribution at each temperature (the spec claim): `sim/monte-carlo-untrimmed/records/20261219-163028-d45bfd82.md` — the sized yield campaign #435 minted on the batch fleet under `f6eeac7` (ngspice-47, Linux x86_64), reused here rather than re-run (#370/[DR-021](../spec/decision-records/DR-021-requalify-reference-evidence-under-open-pdks-f6eeac7.md) slice H); it declares no `Supersedes`, so supersession is recorded by DR-021's index row alone. Derived qualification, minted from that record's converged draws with no new simulation: `sim/monte-carlo-untrimmed/records/20261219-163028-d45bfd82-dr005-qualification.md` (supersedes `20260817-121131-d7d85b6-dr005-qualification.md`). **Still cited from the 2026-08-17 record `20260817-121131-d7d85b6`** (old pin `c6d73a35`, post-#193 chained-array design, issue #180/PR #196): the PNP / resistor / MOS contributor breakdown, the MC-off control and the second-seed check — the campaign drew none of the nine isolation points, the control or the seed repeat, so they are **not re-qualified** under `f6eeac7` and stand as measured (σ at −40 / 27 / 125 °C, mV: PNP 1.26 / 1.50 / 2.00; resistor 2.23 / 2.83 / 3.62; MOS 6.40 / 6.56 / 6.34; closure ratio 0.98 / 0.98 / 0.97). The N=20 batch smoke `20261214-053054-83424b7a` (#444) and the three 2026-11 smoke attempts stay on disk as batch-route evidence and are cited by no row. Derived diagnosis (no new simulation): `sim/monte-carlo-untrimmed/records/20261219-163028-d45bfd82-dr005-diagnosis-r5.md`, minted by `sim/monte-carlo-untrimmed/diagnose_dr005.py` from the qualification, the campaign's committed sample set, the offset-budget record `20261113-140022-64c42cad`, the corner-matrix record `20261112-072452-f9871d93`, the three TC-candidate records, the campaign and offset-budget records' linked netlist snapshots and DR-026's `unit-pair` replay, all hash-pinned. It reproduces the qualification's rows exactly and supersedes `20261219-163028-d45bfd82-dr005-diagnosis-r4`. **Deterministic spread study 2027-01-02 (#956, measured gains, no Monte Carlo):** `sim/row1c-spread-study/records/20270102-085123-f4f4a662-projection.md` — the replayed amplifier-offset gain is 9.864 / 9.917 / 9.953 V/V for stock and 10.225 / 10.279 / 10.315 V/V for `renull-divider` at −40 / 27 / 125 °C (within 0.06 % of the provisional inputs) and 7.331 / 7.358 / 7.371 V/V for a `low-gain` variant of it (24-unit Q2, 12-unit R1, re-nulled R2, 4 + 75 narrow-unit divider). With the campaign σ and the archived sweeps as mean proxies, `renull-divider` as archived projects a 53.37 mV width (5.37 mV over the 48 mV window; worst margin −4.87 mV at `fs` / 125 °C), and the variant at one realizable setting projects 38.67 mV (39.21 mV with each budget term carried through its own gain), worst margin +4.39 mV: a **projected fit at schematic level, unloaded output only**. Its 45-corner TC bench (bare and with the injector), `psrr-dc`, `startup-stability` and the `ll` / `hh` supply-current probes pass, the additions take 63 % of the area headroom before routing, packing and a buffer, and a 500 kΩ load moves the tap by −60 mV. None of this is a qualification: row 1c stays **FAIL** |
| 2 | Trim (1-point `res_high_po`, ≥±5 % range, ≤0.25 %/step) — two separately graded layers: **(i) DR-002 engineering checks**, **(ii) DR-005 ratified-spec qualification** | (i) monotonic-in-code, downward span ≥1.5×3σ MC spread, LSB ≤25 % of window half-width; (ii) range ≥±5 % of 1.20 V (60 mV each direction), adjacent-code step ≤0.25 % (3.0 mV), ≥5 bits equivalent (≥32 effective codes) | Re-derived at the current design (`n_r1=7`, `n_r2=51`, `r_lseg_trim=0.5` µm, explicit chained fine-trim topology, 5 process × 3 supply × 17 codes, −40…125 °C, Spot batch fleet). Monotonic 15/15; downward span 38.46–38.75 mV (needs ≥23.43 mV on DR-002's ratified 3σ and ≥33.06 mV on the current-design MC 3σ) 15/15; LSB 2.404–2.422 mV/code vs ≤3.000 15/15; collapse-free 15/15; schematic lumped model agrees with the explicit chain to 0.0000 mV. The figures above are schematic-level. **Post-layout (issue #1010, `sim/trim-lsb-extracted/records/20261229-225455-c140771d.md`, extracted layout `20261215-112700-c25182b6`, codes −1…−16 constructed, startup injector included): DR-002 FAIL on LSB** — span 55.44–56.25 mV, monotonic 15/15, mean step (span/16) 3.465–3.516 mV against ≤ 3.000 mV (FAIL 15/15); range and collapse-free pass. The DR-005 qualification is not re-graded on it. **DR-005 qualification (issue #333, derived from the same measurements, no new simulation):** range up **0.000 mV** (no upward code exists; DR-002 certifies downward only) vs 60 mV; range down **38.46–38.75 mV = 3.20–3.23 % of 1.20 V** vs 60 mV (5 %); largest adjacent step **2.43 mV = 0.2025 %** vs ≤0.25 %; effective coverage **17 monotonic codes = 4.09 bits** vs ≥5 bits (32 codes). 'Magnitude only' is undefined in DR-005; the range verdict is the same under either reading (even a one-sided trim must reach 5 % and reaches only 3.2 %), narrow operator question disclosed in the qualification record, range not waived | **(i) DR-002 engineering: PASS** schematic (15/15 corners, unchanged), **FAIL** post-layout (LSB). **(ii) DR-005 qualification: FAIL** — range up FAIL, range down FAIL, resolution PASS, ≥5-bit coverage FAIL | `sim/trim-lsb-chained/records/20261112-224417-24a14a1.md` (re-qualified under open_pdks `f6eeac7` by #370/[DR-021](../spec/decision-records/DR-021-requalify-reference-evidence-under-open-pdks-f6eeac7.md); `Supersedes` `20261008-163545-ffa415c`, whose per-corner graded `chained` table — VREF at codes 0/−16, span, LSB, min/max step, monotonicity — it reproduces identically at all 15 corners; that record supersedes the STALE `20260806-052035-dea0ca5.md`, left unchanged). DR-005 qualification: carried **inline** in the new record's own `dr005_qualification` section, **bit-identical** to the superseded derived file `sim/trim-lsb-chained/records/20261008-163545-ffa415c-dr005-qualification.md` (#333, append-only, still on disk) — every per-corner field, every requirement verdict and the `FAIL` overall |
| 3a | Temp coefficient (schematic) | < 50 ppm/°C (box method) | 142.44–158.97 ppm/°C at **every** corner. Binding: **fs** (158.97 ppm/°C, worst; best corner `sf` at 142.44 ppm/°C still fails) | **FAIL 45/45** | `sim/output-voltage-tc/records/20261112-072452-f9871d93.md` (re-qualified under open_pdks `f6eeac7` by #370/[DR-021](../spec/decision-records/DR-021-requalify-reference-evidence-under-open-pdks-f6eeac7.md); TC-floor disposition still tracked in #179 — `tc_ppm` fails all 45 corners in the new record too, over the same 142.44–158.97 ppm/°C range and at the same binding corner) |
| 3b | Temp coefficient, post-layout | same | 105.33–125.36 ppm/°C (extracted netlist, not silicon). Binding: **fs, 3.30 V** (125.36 ppm/°C, worst); the best corner (`sf, 3.63 V`, 105.33 ppm/°C) is still 2.1× the 50 ppm/°C line | **FAIL 15/15** | [`sim/output-voltage-tc-post-layout/records/20261227-191637-333be490.md`](../sim/output-voltage-tc-post-layout/records/20261227-191637-333be490.md) (same record as row 1b) |
| 4a | PSRR (schematic) | > 60 dB DC–1 kHz (band-min, DR-006) | `psrr_band_min` 67.34–75.18 dB. Binding: **sf, −40 °C, 2.97 V** (67.34 dB, closest to the floor). **This row instantiates `design/bandgap_core.sym` ALONE** — no startup injector. That is not a defect in the row (it is the bare-core claim, and the core is what DR-006's PSRR line was written against), but it does mean this row does not describe the composed cell, which has contained the injector since #285: **see row 4d for the same bench with the injector attached** | **PASS 45/45** | `sim/psrr-dc/records/20261112-073424-f9871d93.md` (re-qualified under open_pdks `f6eeac7` by #370/[DR-021](../spec/decision-records/DR-021-requalify-reference-evidence-under-open-pdks-f6eeac7.md); `Supersedes` the post-#193 re-run `20260909-232410-e8e2e46`, which supersedes `20260815-020301-001d1b7`) |
| 4b | PSRR, post-layout | same | **On the DR-022 eleven-device layout, revision-4 extraction** (record `20261216-121758-ae4c8352`, layout `20261215-112700-c25182b6`, parasitics snapshot `52318dd5…`): `psrr_band_min` **66.02**–80.13 dB, **45/45 corners clear the floor**. Binding: **sf, 125 °C, 3.63 V** (66.02 dB, 6.02 dB above the floor). Against schematic row 4d the extracted cell is 0.38–5.60 dB higher at every corner, with the same binding corner. The extracted output regulates 2.5–4.2 % below its schematic (1.171 V against 1.210 V at tt, 27 °C, 3.30 V): the metal routing resistance the star model still places in series with the drawn resistors. **History, pre-fix extraction of the same GDS** (record `20261215-091421-17093ac6`, layout `20261215-084825-6bf2f3db`, `FAIL 44/45`, not gradeable): `psrr_band_min` 59.89–75.41 dB with one miss at `ss, 27 °C, 3.30 V` (59.89 dB) on a DUT at 0.965400 V. The extractor distributed each net's gate-poly resistance over all of its terminals, placing 16.3 kΩ in series with R1's head; klayout-tools#9918 was closed by PR #9922, and the revision-4 star keeps that share on the gate legs (R1's head 16.28 → 1.42 kΩ). Probe tables for both records: `sim/psrr-dc-post-layout/README.md`. **History, six-device injector on the thin-oxide layout `20260923-070209-dbd57a9`:** `psrr_band_min` **22.75**–74.32 dB. Binding: **ff, 125 °C, 3.63 V** (22.75 dB — **37.25 dB below** the floor). **Verdict flip, and a real open spec violation (#300), not a re-grade**: the bench, its manifest and the harness are unchanged from the 45/45-PASS baseline (`20260909-232410-e8e2e46`, 66.30–75.54 dB); the only variable is that the composed cell now contains the startup injector (#285). Degradation is monotone in supply and fast-PMOS-selective (worst at `sf`/`ff` and 3.63 V, ~0 dB at `fs`/−40 °C), the signature of MPC1/MPC2's supply-dependent standing current out of the amplifier's high-impedance GDRV node. Independently corroborated by row 5c, which moved the same way at the same corners. **This is the first PSRR number this repo has ever measured with the injector attached at all** — row 4a instantiates `design/bandgap_core.sym` alone — so it is newly *measured*, not necessarily newly *introduced*. **Cause determined 2026-09-23 (#300): DESIGN, not extraction.** The six-device schematic record in row 4d reproduced this collapse — same binding corner, 24.78 dB vs. 22.75 dB, median per-corner agreement 0.21 dB across all 45 points, exactly one corner differing in verdict. `klt extract --parasitics` (klayout-tools#2359) is therefore **exonerated as the dominant term here** (unlike rows 1b/6b as then attributed) and accounts for at most ≈2 dB, concentrated at the 125 °C corners. (#540, 2026-11-14: rows 1b/6b's own attribution to #2359 has since been refuted — #2359's fix is in the ratified pin and row 1b fails harder with it. **This row's conclusion is untouched**, because it never rested on #2359: it rests on row 4d's extraction-free schematic control.) **Device localized 2026-10-02 (#306): the `MPC1`/`MPC2` hypothesis in #300's body is now PROVEN by measurement, not just corroborated.** Row 4d attaches the whole injector cell at once, so it identified *the injector*, not which of its six devices dominates; new row 4e cuts one GDRV-touching device branch at a time on row 4d's own netlist snapshot and measures the recovery — cutting `MPC1`/`MPC2` restores PASS 45/45, cutting `MNC` restores nothing, cutting `MNI` restores only 43/45. The six-device layout still fails at 25/45 corners. Row 4d measures the #315 fix at schematic level (PASS 45/45); its post-layout re-measure on the eleven-device layout is the record above, which passes 45/45 | **PASS 45/45** (was FAIL 44/45, not gradeable, on the pre-fix extraction; FAIL 25/45 on the six-device layout; PASS 45/45 before the injector) | `sim/psrr-dc-post-layout/records/20261216-121758-ae4c8352.md` (eleven-device layout `20261215-112700-c25182b6`, batch backend, ngspice-47, open_pdks `f6eeac7`, extracted by `klt 0.10.6.dev83` at `parasitics.model_revision` 4; supersedes `20261215-091421-17093ac6`, FAIL 44/45 on the pre-fix extraction of the same GDS, which supersedes `20261124-181909-d436ab4c`, the six-device thick-oxide layout at 18/45); earlier: `sim/psrr-dc-post-layout/records/20261112-165538-ffb50731.md` (re-qualified under open_pdks `f6eeac7` by #370/[DR-021](../spec/decision-records/DR-021-requalify-reference-evidence-under-open-pdks-f6eeac7.md); `Supersedes` `20260923-073641-dbd4dda`, every measurement bit-identical at all 45 corners, which supersedes `20260909-232410-e8e2e46`); cause established by `sim/psrr-dc-with-injector/records/20261112-033711-4182dd56.md` (row 4d); dominant device established by `sim/psrr-injector-attribution/records/20261113-111649-7efdcf3b.md` (row 4e); disposition tracked in **#300** (cause) and **#315** (fix) |
| 4c | PSRR stretch (> 30 dB @ 1 MHz) | informational | `psrr_1m` 15.72–16.87 dB (schematic, bare core), **15.40–16.53 dB (schematic, level-flag injector attached — row 4d; 15.53–16.71 dB on the diode-connected injector)**, 13.40–14.69 dB (post-layout) — **below** the stretch line at every corner. Across 45 matched corners, bare-core rejection minus level-flag rejection is 0.284–0.355 dB at 1 MHz. The largest loss in band is 3.063 dB at `sf, 125 °C, 3.63 V`. The 20–44 dB in-band losses at the worst corners belong to the old six-device injector. The cited post-layout spot also measures that older circuit | **FAIL (stretch, non-blocking)** | `sim/psrr-dc/records/20261112-073424-f9871d93.md` (schematic), `sim/psrr-dc-with-injector/records/20261215-033954-f5ce18be.md` (schematic + level-flag injector), `sim/psrr-dc-post-layout/records/20261112-165538-ffb50731.md` (post-layout) — all measured under open_pdks `f6eeac7` |
| 4d | PSRR, schematic, **with the startup injector attached** — level-flag schematic (#315), with the matching six-device control for row 4b retained below (#300) | same (> 60 dB DC–1 kHz band-min, DR-006) | `psrr_band_min` **65.64**–75.25 dB (`psrr_dc` 68.25–130.98 dB). Binding: **sf, 125 °C, 3.63 V** (65.64 dB — 5.64 dB above the floor), then `sf, 125 °C, 3.30 V` (66.48 dB) and `ff, 125 °C, 3.63 V` (67.07 dB). **The injector fix has landed (2026-12-15, #315)**: `design/startup_injector.sch` now carries DR-022's `mpc2_vs_flag` — MPC2's gate on VSENSE (DR-020), the MFL/MFI/MFP/MFN level flag and the MNF clamp that holds NG at ~0 V once the core runs — and this row flips **FAIL 24/45 → PASS 45/45** on the committed schematic, at the same worst case DR-022 measured in explore mode (65.64 dB). Bench is unchanged: `sim/psrr-dc/testbench/tb_vref_psrr.sch` with exactly one change — an `XSU` `design/startup_injector.sym` instance on GDRV/VREF — reusing `sim/psrr-dc/experiment.json`'s corners, deck, measurements, limits and spread checks, so the injector is still the only variable between this row and row 4a. History this row carries: on the diode-connected injector it read 24.78–73.03 dB, FAIL 24/45 (`20261112-033711-4182dd56`), reproducing row 4b's post-layout collapse with no extraction step in the loop — the decisive #300 result, which attributed the collapse to the design and (row 4e) to the `MPC1`/`MPC2` stack. That evidence stands; what changed is the circuit. The cost is DR-024's budgeted 2–6 uA of standing current (row 8a). Row 4b is re-measured on this circuit's eleven-device layout (record `20261216-121758-ae4c8352`, PASS 45/45, worst 66.02 dB at the same binding corner, 0.38 dB above this row), so the circuit's DR-006 pass now has a schematic half and a post-layout half | **PASS 45/45** | `sim/psrr-dc-with-injector/records/20261215-033954-f5ce18be.md` (batch backend, ngspice-47, open_pdks `f6eeac7`, scope correction to `20261215-004930-7aa95ae9`, the batch measurement on schematic commit `7aa95ae9` that superseded `20261112-033711-4182dd56`) |
| 4e | PSRR, schematic, **per-device attribution inside the startup injector** — which of the original six devices dominated row 4d's loss (#306) | not a spec row: an **attribution**, graded against row 4a's bare-core control and DR-006's 60 dB floor as a recovery target | Five bodies differing by exactly one GDRV-touching device branch, each over the full 45-corner matrix (225 ngspice points), cut from row 4d's own committed netlist snapshot (`sim/psrr-dc-with-injector/netlist-snapshots/20260923-124813-af9ff1e.spice`) rather than from a fresh netlist of `design/`, so every number is corner-for-corner comparable to rows 4a/4d. `base` (all six devices) reproduces row 4d exactly: worst **24.78 dB** at `ff, 125 °C, 3.63 V`, 21/45 above the floor. `ref_open` (**`MPC1`/`MPC2` cut**, `NG` held at `VSS`): worst **65.64 dB**, **45/45** — a recovery to within 1.7 dB of the bare core's 67.34 dB, and up to **+42.29 dB** at the binding corner. `inj_open` (**`MNI` cut**): worst **48.48 dB**, 43/45 — partial only. `clamp_open` (**`MNC` cut**, the #52 railed-branch clamp): worst **24.78 dB**, 21/45, within **0.25 dB of `base` at every corner** — exonerated outright. `core_only` (CONTROL, no injector): 45/45, matching row 4a. **Mechanism**: at the binding corner `v(NG)` reads **0.2560 V** in `base` and 0 V in `ref_open` — the reference stack's failure to switch fully off is what leaves `MNI`'s gate biased and turns it into a supply-dependent drain current out of the amplifier's high-impedance GDRV node. **Limits of the claim, reported rather than rounded away (the record's own verdict is `Overall: FAIL` — 425 of 429 attribution assertions hold, 4 do not)**: at `sf, 125 °C, 3.30 V` and `sf, 125 °C, 3.63 V`, cutting the stack leaves **2.03 dB** and **3.07 dB** unrecovered against the bare-core control (over the record's 2.0 dB "nothing large left unattributed" bar); and at `ff, 125 °C, 3.30 V` and `sf, 125 °C, 3.63 V`, cutting `MNI` instead recovers marginally *more* than cutting the stack (+0.69 dB, +0.10 dB). So `MPC1`/`MPC2` is the **dominant** contributor, not the sole one, and `MNI`'s own GDRV conductance is a measured hot-corner residual — which is exactly the residual DR-011 found blocks a resize-only fix | **ATTRIBUTION ESTABLISHED** (`MPC1`/`MPC2` dominant; `MNC` exonerated; `MNI` a measured residual). Record's own `Overall: FAIL` — 4/429 assertions unmet, quantified above. **No spec verdict is claimed or changed by this row** | `sim/psrr-injector-attribution/records/20261113-111649-7efdcf3b.md` (re-qualified under open_pdks `f6eeac7` by #370/[DR-021](../spec/decision-records/DR-021-requalify-reference-evidence-under-open-pdks-f6eeac7.md): the same 5-variant × 45-corner matrix, cutting the same committed `20260923-124813-af9ff1e` snapshot, and **bit-identical** to the superseded `20261002-070506-29da08e` — maximum absolute difference 0 over all 225 points and all 14 measurements, the same 429 checks with the same 4 unmet. The runner has no `--supersedes` option, so this record carries no `Supersedes` field and the supersession is recorded only in [DR-021](../spec/decision-records/DR-021-requalify-reference-evidence-under-open-pdks-f6eeac7.md)'s index; 45-corner × 5-variant table and per-axis degradation breakdowns in the record itself); fix disposition in [DR-011](../spec/decision-records/DR-011-startup-injector-psrr-fix-infeasible-by-resize.md) and **#315** |
| 4f | PSRR, schematic, **candidate screening for the injector fix** — does a non-resize change to row 4d's circuit clear DR-006 at 45/45 *before* the layout/DRC/LVS/post-layout cycle is paid for (#315) | not a spec row: a **screen** against DR-006's 60 dB DC–1 kHz band-min floor, read against row 4a's bare-core ceiling | Four bodies over the full 45-corner matrix (180 ngspice points), each **adding** devices to the same committed snapshot row 4e cuts from (`sim/psrr-dc-with-injector/netlist-snapshots/20260923-124813-af9ff1e.spice`), so every number is corner-for-corner comparable to rows 4a/4d/4e. **No existing device is resized in any variant** — DR-011 closed the resize path empirically. `base` (shipped): worst **24.78 dB**, 21/45, reproducing row 4d within 0.5 dB at every corner. `ref3` (**+`MPC3`**, the reference stack extended two-high → three-high, DR-011's candidate 1 and #315's item 1): worst **30.35 dB** at `sf, −40 °C, 3.63 V`, **27/45** — the hot-corner failure closes outright (24.78 → 67.50 dB at `ff, 125 °C, 3.63 V`) and a *cold-corner* residual appears, so it reproduces DR-011's hand-run FAIL 18/45 as a committed record. `ref3_ngclamp` (**+`MPC3` and +`MNG`**, `MNG` = a weak `W=1 L=20` NMOS from `NG` to `VSS` gated by `VSENSE`): **45/45, worst 65.64 dB** at `sf, 125 °C, 3.63 V`. The re-qualified record adds a fourth body the superseded one did not carry, `ngclamp` (**+`MNG` alone**, on the shipped two-high stack): worst **37.30 dB** at `fs, 125 °C, 3.63 V`, **37/45** — so neither added device clears the floor on its own, and it is the pair that does. **Mechanism measured, not inferred**: at `sf, −40 °C, 3.63 V` the shipped body reads `v(NG)` = `v(NE)` = **0.506 V** — `NG` pinned at `QS`'s VBE with `MNS` in deep triode, i.e. `MNI`'s gate parked within a few hundred mV of its threshold — and **0.000 V** with `MNG`, taking `psrr_band_min` 34.79 → 68.47 dB against a 68.30 dB ceiling. Cutting one branch at a time out of the best *stacking-only* candidate at that corner shows why stacking saturates ≈5 dB short: cutting **either** the stack (68.47 dB) **or** `MNI` (68.35 dB) recovers the whole ceiling, so the residual is the **series path `GDRV → stack → NG → MNI → VSS`**, not either device | **PSRR SCREEN PASS 45/45 FOR `ref3_ngclamp` — NOT A FIX, AND NOT LANDED.** That candidate stayed in simulation. Rows 4b/4d retained their six-device FAIL verdicts in that study. (a) **`+MPC3` breaks a different ratified floor**: an 11-point probe of `sim/startup-stability`'s own degenerate-region window (orientation, validated to within 1.5 % against that bench's committed record on the stock design) measures the tightest `itrav_min` corner `ss, 125 °C, 2.97 V` at **6.87 nA stock → 0.65 nA with `+MPC3`**, i.e. **below** the manifest's 1 nA floor, with `+MNG` alone costing 3 % — so the device that buys the hot corners is the one that breaks startup, and DR-011's candidate 1 is dead on margin rather than inconclusive. (b) The certifying 45-corner regression costs ≈17–33 h on an x86_64 Linux sweep host (DR-012 Part 1, filed as **#320**), and landing a change next to a regression that cannot be run to a conclusion is what DR-011 refused. The record's own verdict is `Overall: FAIL` on **2 of 363** checks — the ceiling-margin bar (2.0 dB) at `sf, 125 °C, 3.30/3.63 V`, where the candidate sits 2.018/3.062 dB under row 4a; those are the *same two corners, to within 0.01 dB*, where row 4e already measured 2.03/3.07 dB unrecovered when the stack is cut outright, i.e. the second-order contributor that row disclosed, 5.6 dB **above** DR-006's floor rather than below it. **No spec verdict is claimed or changed by this row** | `sim/psrr-injector-candidates/records/20261113-052755-9402fb82.md` (re-qualified under open_pdks `f6eeac7` by #370/[DR-021](../spec/decision-records/DR-021-requalify-reference-evidence-under-open-pdks-f6eeac7.md): same matrix, same cited snapshot, `psrr_band_min` identical at all 45 corners for the three variants the superseded record also carried, and the same two unmet ceiling checks. The runner has no `--supersedes` option, so this record carries no `Supersedes` field and the supersession is recorded only in [DR-021](../spec/decision-records/DR-021-requalify-reference-evidence-under-open-pdks-f6eeac7.md)'s index; 45-corner × 4-variant table, per-candidate summary and the binding-corner operating points in the record itself); the startup-window probe numbers and the full candidate table (including the ones this bench does not carry — bulk-to-`GDRV`, `MNI` cascoding, a four-high stack) are in [DR-012](../spec/decision-records/DR-012-startup-injector-psrr-ng-clamp-and-stack-height-margin.md) Parts 1b/3; the landing + layout cycle stays in **#315**, its compute blocker in **#320** |
| 5 | Supply — operability (3.3 V ±10 %) | operate 2.97–3.63 V | every corner-matrix bench in this table (rows 1a/1b/3a/3b/4a/4b/4d/4e/6a/6b/8a–8d) sweeps this full 2.97–3.63 V range without solver divergence | **PASS** | as cited per row |
| 5b | Supply — line-regulation shift (informational; no dedicated ratified line item yet, see `sim/line-regulation`'s own claim text) | shift must fit inside the ±2 % accuracy window (48 mV p-p) — necessary, not sufficient | Overall: PASS 45/45. `line_shift_mv` 0.014–0.035 mV against the 48 mV p-p window, `line_psrr_db` 85.56–93.17 dB | **PASS 45/45** | `sim/line-regulation/records/20261112-071544-f9871d93.md` (re-qualified under open_pdks `f6eeac7` by #370/[DR-021](../spec/decision-records/DR-021-requalify-reference-evidence-under-open-pdks-f6eeac7.md); `Supersedes` `20260817-021208-13476b7`, reproduced to the printed precision at all 45 corners) |
| 5c | Supply — line regulation, post-layout | same | **DR-022 eleven-device layout, 2026-12-16** (record `20261216-122107-ae4c8352`, layout `20261215-112700-c25182b6`, the parasitics snapshot row 4b extracted): `line_shift_mv` **0.026–0.231 mV** against the 48 mV p-p window, **15/15**, worst `sf, 125 °C, 3.30 V` at 208× inside the window; `line_psrr_db` 69.1–88.0 dB. Against the bare-core schematic record `20261112-071544-f9871d93` the shift agrees within 0.010 mV at the ten corners at or below 27 °C and is 1.5–16× larger at 125 °C, still under 0.5 % of the window. The record's overall verdict is **FAIL 11/15** because four 125 °C corners (`tt`, `ss`, `ff`, `fs`) read `vref_nom` 1.1362–1.1372 V, 2.8–3.9 mV under that guard's 1.14 V floor: the operating-point deficit row 4b describes, not a line-regulation failure. The superseded record read `line_shift_mv` 0.134–23.228 mV on a DUT at 0.920–1.055 V. **Six-device thin-oxide layout:** passed 15/15 with reduced margin after the injector was added (#285). `line_shift_mv` 0.065–**18.47** mV (was 0.015–0.038 mV) against the 48 mV p-p window, and `line_psrr_db` **31.06**–80.19 dB (was 84.90–93.13 dB). Worst corner `ff, 125 °C` — also the worst corner for six-device PSRR in row 4b. Still passes its own bound; recorded here because the shift is 480× and the cause is #300's. **Six-device thick-oxide layout, November 24:** both records passed 0/15. In `20261124-153508-39a20d81` a disconnected VDD route let the output follow the supply (`vref_nom` 2.908568–3.173757 V, 3.058468 V at TT/27 °C). After the route repair, `20261124-181351-d436ab4c` measured a low operating point (0.9200757–1.054806 V, 1.002976 V at TT/27 °C). | **DR-022 eleven-device layout: line regulation PASS 15/15; record FAIL 11/15 on the `vref_nom` sanity band.** Thin-oxide PASS 15/15 (margin eroded); November thick-oxide 0/15 in both runs. | `sim/line-regulation-post-layout/records/20261216-122107-ae4c8352.md` (eleven-device layout `20261215-112700-c25182b6`, batch backend, ngspice-47, open_pdks `f6eeac7`; supersedes `20261124-181351-d436ab4c`, FAIL 0/15). Thin-oxide: `sim/line-regulation-post-layout/records/20261113-110852-7efdcf3b.md` (re-qualified under open_pdks `f6eeac7` by #370/[DR-021](../spec/decision-records/DR-021-requalify-reference-evidence-under-open-pdks-f6eeac7.md); `Supersedes` `20260923-075227-dbd4dda`, reproduced to within 1.5e-4 dB on `line_psrr_db` and 3.0e-5 mV on `line_shift_mv`, with the `ff, 125 °C` worst corner bit-identical; that record supersedes `20260817-022402-13476b7`) |
| 5d | Supply stretch (1.8 V-core Banba variant) | — | not implemented; wave-1 scope explicitly defers it | **N/A / deferred** | [DR-001](../spec/decision-records/DR-001-supply-flavor-scope.md) |
| 6a | Iq (schematic) | < 50 µA | 20.08–32.82 µA | **PASS 45/45** | `sim/quiescent-current/records/20261112-074405-f9871d93.md` (re-qualified under open_pdks `f6eeac7` by #370/[DR-021](../spec/decision-records/DR-021-requalify-reference-evidence-under-open-pdks-f6eeac7.md); `Supersedes` the post-#193 re-run `20260909-232410-e8e2e46`, which supersedes `20260816-085818-69a8867`) |
| 6b | Iq, post-layout | same | 14.62–26.85 µA — the injector costs at most **+0.74 µA** (worst corner `ff, 125 °C, 3.63 V`: 26.85 µA against the pre-injector 26.11 µA), leaving 23 µA of headroom under the 50 µA line | **PASS 45/45** | `sim/quiescent-current-post-layout/records/20261112-172211-ffb50731.md` (re-qualified under open_pdks `f6eeac7` by #370/[DR-021](../spec/decision-records/DR-021-requalify-reference-evidence-under-open-pdks-f6eeac7.md); `Supersedes` the injector-inclusive #285 re-run `20260923-072514-dbd57a9`, every measurement bit-identical at all 45 corners) |
| 6c | Iq stretch (< 20 µA) | informational | not met at any corner (20.08 µA best case, schematic) | **FAIL (stretch, non-blocking)** | same two records |
| 7 | Area | < 0.08 mm² (80,000 µm², DR-007) | composed bbox **70,360 µm²** (≈12 % margin under budget). Grew 66,293 → 70,360 µm² (+4,067 µm², +6.1 %) when the startup injector's five blocks were drawn in (#285); they share the existing `amp_cc` row rather than opening a sixth one, which is what keeps the growth to one row's width instead of ~21,000 µm² of new cell height. **DR-007's 80,000 µm² budget is unchanged** — this row records a measured area inside the ratified budget, not a request to raise it, so the AREA-EFF efficiency-read precondition on *growing* an AREA row is not engaged | **PASS** | `layout/bandgap-core/reports/20260923-070209-dbd57a9/record.md` |
| 8a | Startup — self-starting (no other stable state), schematic, core+injector | exactly one DC operating point over 0…VDD on GDRV | **45/45 corner-point checks PASS** (plus 2 corner-sensitivity checks, also PASS), `ncross_su = 1` at every corner, on the level-flag injector #315 landed (DR-022 `mpc2_vs_flag`). `itrav_min` 1.871e-9 A … 9.709e-4 A (floor 1e-9 A; worst `ss, 125 °C, 2.97 V`, 1.87x margin). Under DR-024's ratified standing-current limits: `i_su_standing` 2.00–5.85 uA and `i_standing` 2.00–5.85 uA against 10 uA (was 72 nA / 14.66 mV `dvref` on the diode-connected stack — the flag's always-on load MFL is the budgeted cost); `dvref` on this circuit −0.33 … +0.92 mV; `isup_dut` 23.4–36.4 uA against the < 50 uA Iq budget. The 45 per-corner lines are identical to the temporary-candidate record `20261213-023115-8591e5b1`, which it supersedes: the committed schematic reproduces the candidate bit for bit | **PASS** | `sim/startup-stability/records/20261215-005818-7aa95ae9.md` (batch backend, ngspice-47, open_pdks `f6eeac7`, the #908 `XREF` deadband clamp in the testbench; `Supersedes` `20261213-023115-8591e5b1` → `20261213-022925-8591e5b1` → `20261213-022514-8591e5b1` → `20261111-234331-ebc9a64b`, the last shipped-design record on the diode-connected injector) |
| 8b | Startup — self-starting, post-layout, **composed cell** (core + drawn injector) | same | **8/8 corner-point checks PASS** (by-design worst-corner subset — see the record's own subset reason), plus both corner-sensitivity checks. **Re-run against the freshest, injector-inclusive layout record; the superseded-layout disclosure this row carried is retired (#299).** The bench no longer wraps `sim/startup-stability/`'s testbench and manifest. It carries its own `testbench/tb_startup_stability_pl.sch`, which instantiates `design/bandgap_core.sym` **alone** — the extracted body supplies the injector, and no `design/startup_injector.sym` appears anywhere in the deck — and its own `experiment.json`, which **drops the six bare-core-control measurements** (`imin_off_bare`, `i_off_bare`, `ncross_bare`, `dvref`, `i_standing`, `i_su_standing`) because a drawn monolithic cell cannot express a bare-core control at all. Those claims are relocated, not discarded: the bare-core statements are **row 8a's**, at schematic level, where the control is a real instance; the injector-attach *cost* (`dvref`, `i_standing`) is **not representable post-layout** and is not claimed here. What replaces the delta is a bound, which is stronger: `ncross_su = 1` at every corner, and `imin_off_su` 23.5 µA–1.00 mA / `i_off_su` 306 µA–1.25 mA — three to five orders of magnitude above the 10 nA / 1 µA floors an injector-less core collapses onto, i.e. the bare core's failure mode stated as a bound rather than as a difference. `sim/bin/post_layout_common.require_layout_draws_injector()` structurally refuses to run this bench against a layout record whose own LVS reference netlist does not state the injector's six device cards (`MMPC1`, `MMPC2`, `MMNS`, `MMNI`, `MMNC`, `QQS`) | **PASS 8/8** | `sim/startup-stability-post-layout/records/20261112-171240-ffb50731.md` (re-qualified under open_pdks `f6eeac7` by #370/[DR-021](../spec/decision-records/DR-021-requalify-reference-evidence-under-open-pdks-f6eeac7.md); `Supersedes` `20260924-041313-999407b` against the same layout record `20260923-070209-dbd57a9` and the same reused parasitics snapshot, with every measurement matching to at most 1.5e-8 A on `itrav_min` and exactly elsewhere). The prior `20260909-232410-e8e2e46` stays on disk as history; it measures a different DUT construction against a different layout record, so it is superseded **in role** rather than by a `Supersedes` field |
| 8c | Startup — time < 1 ms, schematic, core+injector | **Two things, graded separately since #284/DR-010.** (i) the ratified half: `t_start` < 1 ms; (ii) the bench's own additional cross-condition `vref` convergence-spread check, ≤ 1 mV — a bound **no ratified row states** | (i) **PASS 45/45** — worst `t_start` over all corners and all three ramp profiles is **590 µs** (`t_start_f`, fast ramp, `sf, −40 °C, 2.97 V`) against the 1 ms bound, leaving 41 % margin. The old matrix maximum was 147 µs on the slow ramp at `ss, 125 °C, 2.97 V`. At the new binding corner on the fast ramp, the old `t_start_f` was −0.246 µs relative to the supply crossing. (ii) **PASS 45/45 on the level-flag injector #315 landed (2026-12-15)**: `vref_spread` 0–8 µV at every corner (bound 1 mV), `vref_converge` −46 … +2 µV. This closes the exception DR-010 carried: on the diode-connected injector 13 of 45 corners failed the spread check at 1.15–13.66 mV (`ff`/`sf` plus `tt/−40 °C/3.63 V`, record `20261112-075045-f9871d93`), and DR-010 root-caused it as a fixed-sample-time view of the three copies converging on one point from opposite sides — the slow-ramp copy carrying a different share of the **injector's standing residual** than the degenerate-start copy. The level flag removes that residual (NG clamped to ~0 V, MNI off once the core runs), so the three copies settle on the same point to within 8 µV; `vref_spread` is now at most 0.8 % of the 1 mV bound and DR-010's bounded exception is no longer needed on this circuit. `ncross_su = 1` at all 45 corners (row 8a) independently excludes a second equilibrium | **PASS** — both halves 45/45 (was **MIXED**: ratified half PASS 45/45, consistency check FAIL 13/45 carried as DR-010's exception) | `sim/startup-ramp/records/20261215-031003-e2b3227c.md` (batch backend, ngspice-47, open_pdks `f6eeac7`, committed schematic at `e2b3227c`; `Supersedes` `20261112-075045-f9871d93`, the re-qualified FAIL record → `20260923-202758-81803b1`, the #303 full-matrix record, → `20260910-010233-e8e2e46`; all remain in `records/` as history). History: [DR-010](../spec/decision-records/DR-010-startup-ramp-vref-spread-settling-tail.md) keeps the 1 mV bound and the sample point unchanged and leaves the residual charged against issue #11's budget — that disposition still describes the earlier records; this row no longer needs it. The post-layout half of the same claim (row 8d) still measures the six-device injector |
| 8d | Startup — time, post-layout, **composed cell** (core + drawn injector) | same two things as 8c, graded separately. **Re-run against the freshest, injector-inclusive layout record; the superseded-layout disclosure this row carried is retired (#299).** Restructured the same way as row 8b: own `testbench/tb_startup_ramp_pl.sch` (`XSLOW`/`XFAST`/`XDEG`, each `design/bandgap_core.sym` **alone**, no `design/startup_injector.sym` in the deck) and own `experiment.json`, which **drops the two bare-core-control measurements** `vref_n` and `gn_n` — readings on the control copy `XDEGN` the drawn cell cannot express. Those claims relocate to **row 8c** (schematic level, control real) and **row 8e** (`sim/startup-time-post-layout/`'s `gdrv_final` measures `gn_n`'s post-layout counterpart on this same composed cell, 1.597–2.611 V, 45/45) | (i) **PASS 45/45** — worst `t_start` over all 45 corners and all three ramp profiles is **+169 µs** (`t_start_s` at `ss/125 °C/2.97 V`) against the 1 ms bound; `t_start_f` ≤ 27.1 µs, `t_start_g` ≤ 45.6 µs. `t_start_g` **resolving at all** is itself the injector working: it is the time to leave the degenerate state, and a cell with no working injector never produces the `v(VREFG) = 1.05 V` crossing the measurement is the difference of. (ii) **FAIL 13/45**, worst 18.46 mV at `sf/−40 °C/3.63 V`; `vref_converge` **PASS 45/45** (≤ 0 V everywhere — the spread is still contracting at the sample point at every corner). On the six-device injector, the post-layout and schematic records each failed the spread check at 13 corners, with 12 failures in common (`ff_27c_3.63v` fails at schematic and passes here; `tt_-40c_3.30v` the reverse), so extraction only nudges already-near-threshold corners across the 1 mV cliff, in both directions | **MIXED** — ratified `< 1 ms` half **PASS 45/45**; consistency check **FAIL 13/45**, DR-010 exception on the six-device layout | `sim/startup-ramp-post-layout/records/20261113-111230-7efdcf3b.md` (re-qualified under open_pdks `f6eeac7` by #370/[DR-021](../spec/decision-records/DR-021-requalify-reference-evidence-under-open-pdks-f6eeac7.md); `Supersedes` `20260924-041313-999407b` against the same layout record `20260923-070209-dbd57a9`, full 45-point matrix, largest difference 1.4e-5 V on `vref_spread_early` and no verdict flip anywhere). The prior `20260910-004925-e8e2e46` (FAIL 16/45) and the #284 2-point subset `20260923-093126-079a778` stay on disk as history; both measure the pre-#299 mixed-provenance DUT against the pre-#285 layout, so they are superseded **in role** rather than by a `Supersedes` field |
| 8e | Startup — core-as-composed | informational — and no longer a by-construction FAIL on the post-layout side. `design/startup_injector.sch` is now **drawn into the composed cell** (#285), so the two halves of this row deliberately measure different circuits: the schematic half is still `design/bandgap_core.sym` alone (the unprotected core), the post-layout half is the cell that would be fabricated | Schematic: 45/45 **FAIL**, unchanged and still expected — the bare core parks in the all-off degenerate state. Post-layout on the DR-022 eleven-device layout (record `20261216-122308-ae4c8352`, layout `20261215-112700-c25182b6`, the parasitics snapshot row 4b extracted): **FAIL 44/45**. `t_start` 0.075–1.4075 ms against the < 1 ms budget, `vref_final` 1.136–1.187 V and `gdrv_final` 1.588–2.605 V at all 45 corners, so the drawn cell reaches and holds its operating point everywhere (the degenerate state parks GDRV at VDD ≥ 2.97 V). The one miss is **`sf, −40 °C, 2.97 V` at 1.4075 ms**, a corner both six-device records passed. A single-corner probe of the record's own netlist attributes it to the `GDRV` net's 240 fF parasitic capacitance: 0.61 ms with no parasitic capacitors, 1.07 ms with `GDRV`'s alone, 1.39 ms with every capacitor and the 819 star arms ideally shorted. All fifteen 125 °C corners, fourteen of which never started on the six-device cell, start in 0.075–0.215 ms. Probe table: `sim/startup-time-post-layout/README.md`. **Thin-oxide six-device layout:** **45/45 PASS**, `t_start` 0.0678–0.1818 ms, `gdrv_final` 1.597–2.611 V at every corner. **Thick-oxide six-device layout:** FAIL 30/45 | **Schematic FAIL 45/45 (expected) · post-layout FAIL 44/45 on the DR-022 cell** (thin-oxide six-device: PASS 45/45, a verdict flip; thick-oxide six-device: FAIL 30/45) | `sim/startup-time/records/20261112-075916-f9871d93.md` (schematic; re-qualified under open_pdks `f6eeac7` by #370/[DR-021](../spec/decision-records/DR-021-requalify-reference-evidence-under-open-pdks-f6eeac7.md), `Supersedes` `20260909-232410-e8e2e46`, still FAIL 45/45), `sim/startup-time-post-layout/records/20261216-122308-ae4c8352.md` (DR-022 eleven-device layout `20261215-112700-c25182b6`, batch backend, ngspice-47, open_pdks `f6eeac7`; supersedes `20261124-181351-d436ab4c`, FAIL 30/45 on the thick-oxide six-device layout), `sim/startup-time-post-layout/records/20261113-111050-7efdcf3b.md` (thin-oxide post-layout; re-qualified by the same issue, `Supersedes` `20260923-070906-dbd57a9` with **every measurement at every one of the 45 corners bit-identical**, which supersedes `20260910-010233-e8e2e46`) |

### Reading the "Startup" row as one ratified claim

DR-005's single "Startup: self-starting, < 1 ms" line is verified by **three** distinct
benches, each disclosing exactly what it does and doesn't cover in its own `**Claim**`
text (not a report-writing simplification — the benches say this themselves):
`startup-stability` (the no-other-stable-state half, **passes**),
`startup-ramp` (the < 1 ms half — **the ratified `t_start` measurement passes at every
corner of every record this bench has ever produced**; the additional 1 mV `vref_spread` check passes all 45 corners
on the level-flag schematic and fails at 13 corners on the six-device layout), and `startup-time` (the core
exactly as composed today — which, since #285, **includes** the drawn injector on the
post-layout side and still excludes it on the schematic side, so that bench now
**passes 45/45 post-layout** and still **fails 45/45 at schematic level**, both
correctly). Reporting only `startup-stability`'s PASS (as the
top-level README currently does in its maturity-ladder summary line) would round the
Startup row toward the target — this report does not do that; the row is **mixed**, not
a clean PASS, and the post-layout `startup-ramp` spread failures plus the bare-core `startup-time`
FAIL are both disclosed here rather than omitted. This report does not modify the
README; see §5.

**What #285 changed about this subsection.** Before it, all three benches agreed that
the *composed* cell had no injector, and row 8e's FAIL was the honest statement of
that gap. Now the composed cell has one. That splits the three benches into two
groups rather than three: `startup-time` measures the composed cell directly and its
post-layout half flipped to PASS; `startup-stability` and `startup-ramp` still wired a
*separately netlisted* schematic injector onto the core and therefore could not be
re-run post-layout without double-counting it (#299).

**What #299 then changed (2026-09-24).** The two post-layout benches were given their
own testbenches and their own manifests instead of wrapping their schematic-level
siblings', so all three benches now measure the composed cell on the post-layout side
and the grouping collapses to one. The cost is stated rather than absorbed: the
**bare-core control instances are gone** from the post-layout side, because a drawn
monolithic cell cannot express one, and with them the eight control-dependent
measurements (`imin_off_bare`, `i_off_bare`, `ncross_bare`, `dvref`, `i_standing`,
`i_su_standing` on 8b; `vref_n`, `gn_n` on 8d). A schematic-netlisted bare core placed
*alongside* an extracted one was considered and rejected: every difference it produced
would mix "what the injector costs" with "what the extraction costs", which is the
mixed-provenance mistake being removed, not a repair of it. The bare-core claims
therefore stay where they are already carried and falsifiable — **rows 8a/8c** at
schematic level, where the control is a real instance, and **row 8e**, whose
post-layout half is the bare-vs-drawn comparison stated as two separately graded
halves of one row. What the post-layout rows keep in place of a delta is a *bound*
that an injector-less cell cannot clear (8b's `imin_off_su`/`i_off_su` floors, 8d's
`t_start_g` resolving at all) plus a structural precondition,
`require_layout_draws_injector()`, that refuses the run outright if the layout record
under test does not draw the injector.

**Update (2026-09-23, issue #284 / [DR-010](../spec/decision-records/DR-010-startup-ramp-vref-spread-settling-tail.md)):
rounding the other way is also a rounding.** Rows 8c/8d previously folded
`startup-ramp`'s `vref_spread` check into the same Target cell as `t_start`, so a
`vref_spread` FAIL read as the ratified `< 1 ms` line failing. It is not: `vref_spread`
is a consistency check this bench invented on top of the ratified halves, with a bound no
ratified row states, and #284 root-caused its failures as a **fixed-sample-time artifact**
— `sim/startup-stability/`'s free-running DC solve puts the true equilibrium strictly
inside the interval the three startup-condition copies span, at all 13 failing corners, so
they are converging on one point from opposite sides rather than settling anywhere
different. The response was deliberately *not* to loosen anything: the 1 mV bound, the
`at=2.45e-3` sample point and the 2.5 ms window are all unchanged, the rows stay **FAIL**
on that check, and the residual stays charged against issue #11's ±1 % budget. What
changed is that rows 8c/8d now grade the two claims in separate cells, the bench measures
its own convergence (`vref_converge`, a new bounded gate), and the residual is carried
under a numbered, bounded exception (DR-010) instead of a testbench comment. The Startup
row remains **mixed** — DR-010 makes the mixture legible, it does not dissolve it.

## 3. Items 3–7 verification rollup, with freshness

| Item | Verdict | Freshness | Artifact(s) |
|---|---|---|---|
| 3. DRC | **PASS, disclosed gaps** | 2026-09-23, `layout/bandgap-core/reports/20260923-070209-dbd57a9/` (the injector-inclusive cell, #285) | `drc.json` (`violation_count: 0`, deck `sky130` content-hash `sha256:aa7aca65…`) + `met2-drc.json` (supplementary met2-min-area checker, `violation_count: 0`). The `klt signoff` envelope-aggregation run quoted in §1 was made against the previous report dir; its four envelopes are the same four checks, still clean, on the new one |
| 4. LVS | **PASS, single-engine** | same report dir | `lvs.combined.json` (`mismatch_count: 0`, 14/14 nets, **22/22 devices** — 16 core + the 6 injector devices #285 drew in, up from 11/11 and 16/16 — engine `klayout` only). This is the item the whole of #285 turns on: LVS was previously clean across a gap **both sides shared**, because `reference.spice` transcribed `design/bandgap_core.sch` alone. Both sides now carry the injector |
| 5. Full PVT vs. ratified spec | **MIXED. Eleven-device DR-006 post-layout qualification PASS.** | 2026-11-11 → 2026-11-13: every schematic and post-layout bench in this item re-qualified under open_pdks `f6eeac7` (#370 / [DR-021](../spec/decision-records/DR-021-requalify-reference-evidence-under-open-pdks-f6eeac7.md)), against the **same** DUTs — layout record `20260923-070209-dbd57a9` and its reused parasitics snapshot for the post-layout half, the same committed netlist snapshot for rows 4e/4f. The #285 / #299 / #300 records those runs supersede remain on disk. Not re-qualified: the 11 non-`all` points of `monte-carlo-untrimmed` (item 6; its `all` points were re-qualified on 2026-12-19 and `error-amp-offset-mc` on 2026-11-13) | row 1a (output accuracy, schematic) **PASSES 45/45**; **current row 1b / 3b figures are in section 2 (record `20261227-191637-333be490`), which supersedes the 2026-11-14 row 1b / 3b figures and attribution that follow in this cell**; row 1b (post-layout) **FAILs 15/15** as of #540 (2026-11-14), and its long-standing attribution to klayout-tools#2359 is now **refuted by measurement**: #2359 closed `completed` 2026-09-23, its fix is in the ratified `klayout-tools==0.8.0` pin, and re-extracting the same routed GDS at that pin moved `vref_min` down ~14 mV at every corner (1.153502–1.168538 V), taking the one formerly-clearing corner with it. The residual tracks the extractor's default lumped-star `VSS` return allocation (klayout-tools#2458, opt-in fix), is still not confirmed as a design defect, and is #541's to settle with a distributed/in-path model. (Earlier history: issue #283 corrected the "fixed upstream, klayout-tools#800" citation — #800 was closed *not planned* — and #285 re-measured against the injector-inclusive cell.) **Row 3b moved with it**, since it shares the same bench, record and snapshot: `tc_ppm` 136.5–212.0 ppm/degC, still FAIL 15/15, every corner worse by +23.5…+46.7; rows 3a/3b (box-method TC) still **FAIL 45/45 and 15/15** — TC-floor disposition tracked in #179, out of scope here; **the historical six-device row 4b (PSRR, post-layout) flipped to FAIL 25/45** once the injector was drawn into the cell, tracked as an open spec violation in **#300** and corroborated by row 5c's eroded line-regulation margin. **The original six-device row 4d (#300) established the cause**. Its schematic measurement **failed at 24/45 with the same binding corner** (24.78 dB vs. 22.75 dB) — confirming a circuit loss on the six-device injector. The `MPC1`/`MPC2` fix was outside #300's scope. **#306 then localized it to a device by measurement (new row 4e, 2026-10-02)** — cutting `MPC1`/`MPC2` recovers PASS 45/45, cutting `MNC` recovers nothing, cutting `MNI` recovers only 43/45 — and **rejected three device-resize fixes for it (DR-011)**, so the violation is unchanged in verdict but no longer unlocalized. The #315 level-flag schematic now passes row 4d at 45/45. Its eleven-device layout passes row 4b at 45/45 on the revision-4 extraction (record `20261216-121758-ae4c8352`, worst 66.02 dB); the item-5 envelope for row 4b is re-minted from that record. On the same extraction row 5c measures line regulation within 0.23 mV at every corner (record FAIL 11/15 on its `vref_nom` sanity band) and row 8e starts in 1.41 ms at one corner (FAIL 44/45, the `GDRV` net's parasitic capacitance). As of 2026-12-16, on that revision-4 (lumped-star) extraction, the extracted output sat 2.5–4.2 % below its schematic, and rows 1b/3b/6b had not been re-measured on this layout. **2026-12-27, current for rows 1b/3b:** record [`20261227-191637-333be490`](../sim/output-voltage-tc-post-layout/records/20261227-191637-333be490.md) re-measured both on layout `20261215-112700-c25182b6` with the graph-based extraction at `klayout-tools==0.10.1`: `vref_27` 1.2268–1.2291 V, above the 1.224 V ceiling (row 1b **FAIL 15/15**, high side), and box TC 105.33–125.36 ppm/°C (row 3b **FAIL 15/15**) |
| 6. Monte Carlo | **Evidence present** (sufficiently sized since 2026-12-19); harness sanity floor PASS; DR-005 3σ spec **FAIL** (row 1c, remediation [#956](https://github.com/2AMLogic/sky130-bandgap/issues/956); diagnosed 2026-12-20 as a joint mean-excursion and spread failure with a conditional correction scenario — `sim/monte-carlo-untrimmed/records/20261219-163028-d45bfd82-dr005-diagnosis-r5.md`); both halves carry an open_pdks `f6eeac7` record — the offset-budget half in full, the untrimmed-yield half on its three `all` points only | 2026-12-19 for the `all` points of `monte-carlo-untrimmed` (#370 / [DR-021](../spec/decision-records/DR-021-requalify-reference-evidence-under-open-pdks-f6eeac7.md) slice H, on #435's campaign record `20261219-163028-d45bfd82`); 2026-11-13 for `error-amp-offset-mc` (slice F). The 2026-08-17 / commit `d7d85b6` record is still cited for the MC contributor breakdown, MC-off control and second-seed check — **the only evidence anywhere in this report still minted under the old pin** | `sim/monte-carlo-untrimmed/records/20260817-121131-d7d85b6.md` was re-run against the **current** chained-array design (`n_r2=51`, issue #193) and the ratified ±2 % window, a verdict flip from the pre-#193 0.00 % yield at 125 °C to 79.4–95.7 % across the three temperatures; its `all` points are now superseded by the `f6eeac7` campaign record named at the end of this cell. The contributor-breakdown half is now `sim/error-amp-offset-mc/records/20261113-140022-64c42cad.md` (#370 / [DR-021](../spec/decision-records/DR-021-requalify-reference-evidence-under-open-pdks-f6eeac7.md) slice F; `Supersedes` `20260817-130441-aa5324e`, the issue-#180/PR #196 record). **The two halves of this item now have different freshness, and the difference is stated rather than averaged.** `error-amp-offset-mc` **is** re-qualified: 1 230 samples on the fleet at the superseded record's own seeds and N, none excluded, **PASS** on all 6 cross-point checks with `budget_closure` holding at all three temperatures — the same verdict as the record it supersedes. It is also the one place in this re-qualification where the numbers are **not** reproduced to the printed precision, and that is a property of Monte Carlo rather than a result that moved: the MC-off control point is bit-identical, while the mismatch draws are not (`sigma(vos)` at 27 °C 0.6254 → 0.6399 mV, +2.3 %; the **largest** move is `sigma(dvbe1)` at −40 °C, 0.4310 → 0.3657 mV, −15.1 %, with seven sigma estimates moving by more than 8 %). The batch backend derives each sample's seed from klt's `monte_carlo` contract rather than replaying a `setseed` loop, so the draw stream differs **by construction, on any platform** — "same seed" does not mean "same samples"; platform portability of `setseed` is not measured anywhere in this re-qualification. At N=300 the standard error on a single sigma estimate is ± 4.1 % (± 5.8 % on a ratio of two independent estimates), so the +2.3 % move is inside sampling noise while the −15.1 % one is not — `dvbe1` is nonetheless graded by `anchor_sigma` against a published 0.480 mV (ratio 1.05 → 0.92 at 27 °C, band 0.7–1.4) and still passes. Because the pin, the platform **and** the seeding scheme changed together, this run **cannot** attribute the residual among them, and DR-021 says so — no verdict here depends on the attribution. `monte-carlo-untrimmed` is re-qualified on its three `all` points only (2026-12-19, #370 / DR-021 slice H). They are #435's sized campaign `sim/monte-carlo-untrimmed/records/20261219-163028-d45bfd82.md` — 13 000 draws at −40 °C and 5 000 each at 27 °C and 125 °C, of which 9 710 / 5 000 / 5 000 reached the operating solution, none dropped — reused, not re-run. Against the superseded record on the same points, σ moves by −1.6 % / −0.5 % / +0.6 %, the means by −0.37 / −0.72 / −0.73 mV (each within two standard errors of the N=300 side) and the yields by +1.6 / +1.5 / −1.4 percentage points; the DR-005 verdict is FAIL at all three temperatures in both records, the new one (`sim/monte-carlo-untrimmed/records/20261219-163028-d45bfd82-dr005-qualification.md`, which supersedes the 2026-08-17 qualification) with N≥300 converged at every temperature where the old had 238 at −40 °C. The pin, the platform (Darwin arm64 → the fleet's Linux x86_64) and the seeding scheme (`setseed` loop → klt's `monte_carlo` contract) changed together, so the comparison cannot attribute the residuals; no verdict depends on it. **Not re-qualified under `f6eeac7`:** the nine PNP / resistor / MOS isolation points, the MC-off control and the second-seed point, which the campaign did not draw — they still rest on the 2026-08-17 record, and re-running them needs an operator-authorized fleet submit that #370 does not carry. The N=20 smoke run `20261214-053054-83424b7a` (#444) is batch-route evidence, never a yield input, and is cited by no row. |
| 7. Post-layout | **Eleven-device PSRR passes post-layout (#315).** | 2026-12-16, layout `20261215-112700-c25182b6`, PSRR record `20261216-121758-ae4c8352` on the revision-4 extraction; layout `20261215-084825-6bf2f3db` and record `20261215-091421-17093ac6` on 2026-12-15. Six-device history, 2026-11-12 → 2026-11-13 (#370 / [DR-021](../spec/decision-records/DR-021-requalify-reference-evidence-under-open-pdks-f6eeac7.md)): all seven post-layout benches re-run under open_pdks `f6eeac7` against the **unchanged** layout record `20260923-070209-dbd57a9` and its reused parasitics snapshot, so the #285 / #299 construction below is what was measured, one pin later | **Current eleven-device result.** Row 4b passes 45/45 (66.02–80.13 dB) on layout `20261215-112700-c25182b6`, whose combined LVS report is `status: match` once the drawn resistors' `R` value is excluded from the compare in favour of their documented `L`/`W` (klayout-tools#1157 writes a bulk-bearing resistor as an `X` card; the coupling is filed as klayout-tools#9923). The first record on the eleven-device GDS, `20261215-091421-17093ac6`, failed 44/45 on a DUT at 0.97 V because the star placed each net's gate-poly resistance on its non-gate legs (klayout-tools#9918, closed by PR #9922). Rows 5c and 8e were measured the same day on the same snapshot. Item 7 still cites the separate six-device native PEX comparison. **Six-device history (#285, #299, #300).** Mechanism is unchanged: `klt extract --parasitics` → `sim/bin/post_layout_common.py`. Five of the seven post-layout benches were re-run against the injector-inclusive cell on 2026-09-23 (rows 1b, 3b, 4b, 5c, 6b, 8e); the remaining two — `startup-stability-post-layout` and `startup-ramp-post-layout`, rows 8b/8d — were **restructured and re-run on 2026-09-24 by #299**, closing the deferral this item previously carried. Those two no longer *re-run a schematic-level bench* at all: their mixed-provenance construction (extracted core + separately netlisted schematic injector + bare-core control instances) became unrunnable the moment the cell drew its own injector, so each was given its own testbench and its own manifest, instantiating `design/bandgap_core.sym` alone and dropping the eight measurements that were differences against a bare-core control the drawn cell cannot express. Neither row's verdict moved in kind (8b PASS 8/8; 8d MIXED — ratified half PASS 45/45, DR-010 consistency check FAIL 13/45, matching the six-device schematic's count). Outcomes: one verdict flip up (8e, FAIL 45/45 → PASS 45/45 — the injector demonstrably works in the drawn cell), one verdict flip down (4b, PASS 45/45 → FAIL 25/45, **#300**), one margin erosion inside its bound (5c), and no change of disposition on rows 1b [artifact] / 3b / 6b. **Attribution discipline within this item (#300, 2026-09-23)**: two of these rows now point in *opposite* directions about extraction, and that is a measured distinction rather than a stylistic one. Row 1b's FAIL is attributed to klayout-tools#2359 because a schematic-level control passes; row 4b's FAIL is attributed to the **design**, because the six-device schematic control (row 4d, `20261112-033711-4182dd56`) failed the same way at the same binding corner with no extraction step in the loop. **Updated 2026-11-14 (#540): row 1b's half of that sentence no longer holds.** #2359's fix is in the ratified `klt` 0.8.0 pin and row 1b fails *harder* with it (15/15), so "extraction artifact, cause klayout-tools#2359" is refuted; what survives is the weaker and still-true claim that a schematic-level control passes, so the row is not confirmed as a design defect either. The residual is now attributed to the extractor's **default lumped-star `VSS` return allocation** (klayout-tools#2458, opt-in fix) — an attribution that itself rests on a measured per-net comparison across the two `klt` versions, not on plausibility, and which #541 is scoped to settle against a distributed/in-path model. Row 4b's half is unchanged. The discipline this item states — an extraction-artifact attribution must rest on a control, not on plausibility — is what caught row 1b's, one bench later. Whenever a post-layout row in this item is attributed to an extraction artifact, that attribution should rest on a schematic-level control like row 4d's, not on plausibility — the historical six-device row 4b documents a circuit loss confirmed by its schematic control. `klt pex` (the machine-checkable parasitic-delta grader `docs/cli/signoff.md` names as the only accepted automated evidence for this item) **has landed upstream** — [klayout-tools Epic #709](https://github.com/2AMLogic/klayout-tools/issues/709) closed 2026-08-14 and `docs/cli/pex.md` documents the verb (corrected 2026-09-23, issue #292; this row previously said it was "still not implemented upstream"). **This repo produced its first `klt pex` report on 2026-11-06** (`sim/pex-native/records/20261106-pilot/` — see the 2026-11-06 revision below), and T1 item 7 now cites the PDK-bound six-device record `sim/pex-native/records/20261120-pdk-bound/pex-stdout.json`, graded `check_failed` because all 45 deltas exceed their limits. The extraction-based re-runs above remain what the rows in *this* table measure: `klt extract --parasitics` output is not the `delta[]`/`reference_netlist`/`corner_count` shape item 7 accepts, which is why it was never itself citable there. The gap is still this repo's, not the tool's — but it is now a measured, graded failure rather than an absence of evidence. **No bench remains draft-graded**: `sim/quiescent-current-post-layout/` and `sim/startup-time-post-layout/` (the two issue #279 named) now carry their first ratified-graded records; `sim/line-regulation-post-layout/` was already cleared by issue #193. |

## 4. Known blind spots (disclosed, not fixed here)

Carried forward from items 3/4/7's own citations, plus what this rollup itself
surfaced:

- **DRC deck coverage gap.** `drc.json`'s own `layers_in_stream_without_rules` lists 8
  layers the curated sky130 deck does not check (`64/20`, `65/44`, `66/13`, `68/5`,
  `82/44`, `83/20`, `86/20`, `94/20`).
- **met2 deck gap.** The curated sky130 **DRC** deck lacked met2 rules until
  [klayout-tools#513](https://github.com/2AMLogic/klayout-tools/issues/513) (merged via
  #515) added width/spacing/enclosure; the met2 **min-area** rule (`m2.6`) is still
  outside the deck's rule vocabulary and is covered by this repo's own supplementary
  checker (`met2-drc.json`, `layout/bin/met2_drc.py`), not upstream `klt drc` alone.
- **Single-engine LVS.** `lvs.combined.json`'s `mismatch_count: 0` is one toolchain
  (`klayout`) agreeing with itself — the independent-second-engine cross-check
  [klayout-tools#343](https://github.com/2AMLogic/klayout-tools/issues/343) describes
  has not landed.
- **No `klt pex` *run* in this repo** (corrected 2026-09-23, issue #292 — this bullet
  previously read "No `klt pex`", claiming the verb did not exist upstream). The
  machine-checkable parasitic-delta post-layout grader named by `docs/cli/signoff.md`
  **does** exist upstream now:
  [klayout-tools Epic #709](https://github.com/2AMLogic/klayout-tools/issues/709) closed
  2026-08-14 and `docs/cli/pex.md` documents it. This repo has simply never run it — its
  post-layout evidence is still extraction-based re-simulation (`klt extract
  --parasitics` translated and re-run through every schematic-level bench), which T1
  item 7 does not accept, so that item stays uncited in `signoff/block-manifest.json`.
  The blind spot is real; its cause is this repo's, not the tool's.
- **`klt signoff --manifest`/`--fleet` — resolved, no longer a blind spot** (corrected
  2026-09-23, issue #292; this bullet previously read "unusable from a packaged
  install"). [2AMLogic/klayout-tools#1050](https://github.com/2AMLogic/klayout-tools/issues/1050)
  closed upstream 2026-08-16, and tier-verdict mode is what
  [`signoff/`](../signoff/README.md) now grades this block with on every push/PR (§1
  above). The envelope-aggregation mode (no `--manifest`) also still works and is used
  in §1/§3.
- **A manifest pin does not prove the artifact behind it is unchanged** (issue #292).
  `klt signoff` compares each citation's `content_hash` against the hash the cited
  envelope *recorded*, never against the artifact itself
  (`citation.input_verified: null` on every row of `signoff/signoff-report.json`), so
  re-grading alone cannot detect an edit to this report or a rewrite of the routed GDS.
  That is covered separately, and only since #292, by `scripts/ci/check_signoff_pins.py`
  in CI's `checks` job — which is why editing this file requires re-running
  `./signoff/regenerate.sh` (it re-pins item 8's envelope from this file's bytes).
- **Trim-network evidence refreshed** (row 2, issue #327) — `sim/trim-lsb-chained/` was
  re-run at the current `n_r2=51` design and passes all of DR-002's criteria at every
  corner (engineering checks). Issue #333 grades the ratified DR-005 Trim row separately
  from the same measurements and it **FAILS** range (0 mV up, 3.2 % down vs ±5 %) and
  ≥5-bit coverage (17 codes = 4.09 bits); resolution (0.2025 % ≤ 0.25 %) passes. That run is schematic-level. The post-layout check (issue #1010,
  `sim/trim-lsb-extracted/records/20261229-225455-c140771d.md`) fails DR-002's LSB limit at 15/15 corners.
- **No post-layout bench remains draft-graded** (resolved by issue #279 — previously
  three benches, `sim/line-regulation-post-layout/` [cleared by #193],
  `sim/quiescent-current-post-layout/`, `sim/startup-time-post-layout/` [both cleared by
  #279], carried pre-ratification claim text on their newest record; none do now, per
  `sim/README.md`'s own "Draft-graded vs. ratified-graded records" grep). Kept as a
  bullet here, now marked resolved, so the history travels with the claim.
- **PSRR attribution on the historical six-device injector** (issues #300 and #306,
  2026-10-02). Row 4d now passes 45/45 on the level-flag schematic.
  Eleven-device row 4b passed 44/45 on the low-voltage extraction and awaits
  qualification at the intended operating point. The following findings
  describe the October six-device circuit. Its row 4d established that the composed circuit — core *plus* the startup
  injector the cell has drawn since #285 — misses DR-006's 60 dB band-min floor at 24
  of 45 corners **at schematic level**, so this is not a post-layout-only problem and
  cannot be cleared by any `klt` fix. Row 4e then closes the per-device question #300
  left open: cutting `MPC1`/`MPC2` recovers the bench to **PASS 45/45** (worst
  65.64 dB, +42.29 dB at the binding corner), cutting `MNC` recovers **nothing**
  (≤0.25 dB everywhere), and cutting `MNI` recovers only to **43/45** — so the
  `MPC1`/`MPC2` attribution is a measurement now, not a corner-signature inference.
  Three limits on what all of that buys: (i) the dominance is **not exclusive** — the
  attribution record's own verdict is `Overall: FAIL` on 4 of 429 assertions, because
  the two hot `sf, 125 °C` corners leave 2.03/3.07 dB unrecovered when only the stack
  is cut, and at two 125 °C corners cutting `MNI` recovers marginally more; `MNI`'s
  own GDRV conductance is a real residual, which is precisely why a resize-only fix
  did not close the matrix; (ii) at the time of this six-device study, DR-011 recorded three resize
  candidates tried and rejected (a 3-high `MPC1`/`MPC2`/`MPC3` stack, resizing `MNI`,
  and a re-verification of the 3-high stack whose `sim/startup-stability` run was
  *inconclusive* rather than failed, timing out under per-sweep-point `gmin` homotopy),
  so the six-device records in rows 4b/4d retained their FAIL verdicts; (iii)
  row 4a still passes 45/45 and is still the row DR-006 was written against, so the
  two schematic rows disagree about the same spec line for a legitimate reason
  (different DUT), and a reader who quotes only row 4a will overstate this design's
  supply rejection. Any `MPC1`/`MPC2` change still has to be re-verified against
  `sim/startup-stability` and `sim/startup-time-post-layout`, since starving that stack
  is what would stop the injector working. The remaining fix, that re-verification,
  and the layout/DRC/LVS/post-layout re-sim cycle it implies are tracked in **#315**;
  **#306** stays open until its own criteria can be checked against that work.
  **Updated 2026-10-02 (#315, DR-012)**: the cold-corner residual DR-011 could not
  resize away is now explained — it is the series path
  `GDRV → stack → NG → MNI → VSS`, with `NG` pinned at `QS`'s VBE (measured
  0.506 V at `sf, −40 °C, 3.63 V`) so `MNI` never fully turns off — and a body that
  clears DR-006 at **45/45** at schematic level exists (new row 4f: `+MPC3` plus
  `+MNG`, a weak `W=1 L=20` NMOS clamping `NG` to ~0 V once the core is running;
  worst corner 65.64 dB). **It is not a fix**: a targeted probe of
  `sim/startup-stability`'s degenerate-region window measures `+MPC3` taking the
  tightest `itrav_min` corner from 6.87 nA to **0.65 nA, below the 1 nA floor**
  (`+MNG` alone costs 3 %), so the half that buys the hot corners breaks a
  *different* ratified row, and DR-011's candidate 1 is dead on margin rather than
  inconclusive. The certifying 45-corner regression is separately unaffordable on
  the sweep hosts (≈1.8 h/corner, ≈17–33 h for the matrix, vs 285.8 s for the
  identical deck and corner on the Darwin host that minted its 45/45 record, and
  ~10× faster again under `ngspice-47`) — filed as **#320**. Rows 4b/4d therefore
  keep their FAIL verdicts and their records, unchanged, and the surviving device
  for the next attempt is `+MNG`, with the hot corner still needing a remedy that
  is not reference-stack height.
- **Area figure drift across docs, not fixed here.** The top-level `README.md`,
  `layout/README.md`, and DR-007/DR-008 all cite a composed-bbox figure of
  **73,989 µm²**, measured against an earlier layout report
  (`layout/bandgap-core/reports/20260811-221633-a0ee5e7/`). The freshest layout report
  (`20260923-070209-dbd57a9`, the injector-inclusive cell of #285) measures
  **70,360 µm²** — still smaller than the figure those docs cite, and still comfortably
  within the DR-007 80,000 µm² budget either way, so no verdict changes. The
  intermediate `20260817-020222-13476b7` (pre-injector) measured 66,293 µm². This
  report cites the freshest number (row 7) and flags the drift rather than editing
  those other files, which are outside this issue's scope.

## 5. What this report deliberately does not do

- **Does not modify** any spec row, decision record, `product/` file, or existing
  `sim/*/records/*` file (append-only, per `CLAUDE.md` and this issue's own
  constraints). Row values above are transcribed from records, never re-derived by
  hand. (The 2026-09-23 #285 revision *appended* new records — five post-layout benches
  re-run against the injector-inclusive layout — and transcribed those; it edited none.
  In particular it does **not** relax DR-006 to accommodate row 4b's new FAIL: that
  disposition is #300's, and a failing row is reported failing. The 2026-09-23 #300
  revision likewise only *appends*: one new bench directory and its first record, plus
  row 4d transcribed from it. It determines row 4b's **cause** — design, not extraction —
  and it does not change row 4b's verdict, its numbers, or DR-006's floor, and it does
  not attempt the circuit fix that cause implies. The 2026-10-02 #306 revision is
  append-only in the same way: one new bench directory (`sim/psrr-injector-attribution/`)
  and its first record, plus row 4e transcribed from it. It determines **which device**
  dominates row 4b/4d's collapse, and it does not change either row's verdict, numbers
  or binding corner, does not relax DR-006, and does not land a circuit fix — the three
  resize candidates it investigated were all rejected in DR-011 rather than
  half-landed, and `design/startup_injector.sch` is byte-unchanged by it.)
- **Does not fix** the currently-failing TC-floor row — its disposition is an open
  operator question tracked in #179, a separate issue by design (see #175's
  decomposition, #176), and this report's job is to state the current verdicts
  honestly, not improve them. Does not touch the TC row's verdict logic or any spec
  text, per #279's own scope.
- **Does not duplicate** device-level characterization. `design/device-characterization-summary.md`
  (654 lines: PNP/resistor/MOS local-matching, five experiment families, all PASS at the
  *device* level) stands as the device-level companion to this *block*-level report and
  is cited, not re-derived, here.
- **Does not record a tier grant.** `product/everyblock/grants.md` is the authoritative
  ledger and grants are the operator's call, per its own "How a grant gets recorded
  here" procedure — nothing here should be read as one.

## Revision 2026-11-06 (issue #335): native `klt pex` evidence for T1 item 7 — recorded and failing; cited as a graded `check_failed` on 2026-11-14 (issue #542)

A first-party `klt pex` run now exists for the output-voltage-TC bench (spec rows 1a/1b) on the
injector-inclusive composed cell: `sim/pex-native/records/20261106-pilot/` (pinned klt 0.8.0 via
`uvx`, `--measure-command` + `--reference-netlist`, 5 process x 3 supply = 15 corners run on the
batch fleet, layout record `20260923-070209-dbd57a9` as pointed to by `LATEST`). All 15 corners
returned on both sides; `delta[]` carries `vref_27`, `vref_min`, `vref_max`, `tc_ppm`,
`n_temp_points`.

Against the limits declared before the run (`sim/pex-native/delta-limits.json`: 5 mV on
`vref_27`, 10 mV on `vref_min`/`vref_max`), **45 of 45 graded deltas exceed their limit**:
`vref_27` extracted-minus-schematic is -27.2…-28.2 mV at every corner and `vref_min` reaches
-33.3 mV. The ratified absolute limits are unchanged and graded independently; this is not a
verdict against them. Nothing here relaxes a limit or changes the circuit.

**2026-11-14 (issue #542): this record is now the cited evidence for T1 item 7, and the
item grades `check_failed` rather than `no_evidence`.** `signoff/block-manifest.json`
cites `pex-stdout.json` and `signoff/pinned-inputs.json` pins it to the routed GDS its
`provenance.input.content_hash` names; the pinned klayout-tools 0.8.0 registry wheel
accepts the citation and grades it (exit 3), and `signoff/signoff-report.json` carries
item 7 as `status: "unmet"`, `reason: "check_failed"`, `graded_by_build: true`. The
T1 count is unchanged at 8 of 11 — the row was unmet before and is unmet now, with a
reason that says *what* failed instead of claiming nothing was measured. `check_failed`
is the 45-of-45 delta result above restated by the grader; it is not a pass and nothing
here should be read as one.

**Body-bias disclosure (T1 item 7's claimant-enforced note).** The deltas above were
measured on a **properly biased** extracted netlist: `pex-stdout.json`'s `body_bias`
block reports `status: "biased"` with `unbiased_device_count: 0` and empty
`unbiased_nets` / `unbiased_pmos_body_nets`. No device body was left on an anonymous,
deck-synthesized net, so the extracted leg is physically comparable to the schematic leg
it is diffed against, and the −27.2…−28.2 mV `vref_27` delta is a statement
about the extracted netlist's parasitics rather than about a missing DC bias path. This
is read directly off `pex-stdout.json` because the graded report exposes it nowhere: on a
non-`met` row `klt signoff` emits `citation: null` and no `detail` block, so
`citation.body_bias` is unreachable — filed generically under the friction protocol
as klayout-tools#5692.

## Revision 2026-12-15 (issue #315): the DR-006 PSRR fix landed at schematic level — row 4d PASS 45/45

`design/startup_injector.sch` now carries DR-022's `mpc2_vs_flag` (MPC2's gate
moved from NG to VSENSE per DR-020; MFL/MFI/MFP/MFN level flag; MNF clamp on
NG), with the committed netlist and lock regenerated. Re-derived from the
schematic records:

- row 4d: `sim/psrr-dc-with-injector/records/20261215-033954-f5ce18be.md`,
  **PASS 45/45**, `psrr_band_min` 65.64–75.25 dB, binding `sf, 125 °C, 3.63 V`
  (was FAIL 24/45, 24.78 dB at `ff, 125 °C, 3.63 V` on `20261112-033711-4182dd56`).
- row 4c: the schematic-with-injector `psrr_1m` column re-read from that record
  (15.40–16.53 dB); the stretch line is still not met, as before.
- row 8a: `sim/startup-stability/records/20261215-005818-7aa95ae9.md`, **PASS
  45/45** under DR-024's limits (`i_su_standing` 2.00–5.85 uA vs 10 uA), every
  corner line identical to the temporary-candidate record it supersedes.

At this schematic revision the post-layout rows and layout checks still
described the six-device cell. The later December 15 layout revision below
updates row 4b. The attribution and candidate records in rows 4d/4e/4f
retain the netlists each bench measured.

Also re-derived: row 8c (`sim/startup-ramp/records/20261215-031003-e2b3227c.md`,
**PASS 45/45** on both halves). On the diode-connected injector 13 corners
failed the bench's `vref_spread` check at 1.15–13.66 mV, the exception DR-010
carried; on the level-flag injector `vref_spread` is 0–8 µV everywhere, so
DR-010's bounded exception no longer applies to the schematic row. The
sign-off item-5 envelope for row 8c is re-minted from that record.

## Revision 2026-12-15 (issue #315, layout cycle) — eleven-device post-layout PSRR

`layout/bandgap-core/reports/LATEST` now names record `20261215-084825-6bf2f3db`:
the DR-022 eleven-device cell on the compacted floorplan, every layout gate
passed, composed area 77,027.028 µm² against DR-007's 80,000 µm², `klt lvs`
`mismatch_count` 5 as on every record since the 0.8.0 pin bump. Row 7's area
figure above predates it.

- row 4b: `sim/psrr-dc-post-layout/records/20261215-091421-17093ac6.md`, the
  first post-layout record on the `mpc2_vs_flag` injector, **FAIL 44/45**,
  `psrr_band_min` 59.89–75.41 dB (the miss is `ss, 27 °C, 3.30 V` at
  59.89 dB). At that corner the extracted DUT gives 0.965400 V. At TT, −40 °C,
  3.30 V it gives 1.023482 V. These are local operating-point probes.
- On this layout, replacing the 819 star arms by ideal terminal-to-hub
  connections gives the same SS/27 °C/3.30 V operating point as the schematic
  (1.210711 V). Row 5c distinguishes the earlier layout with a split VDD route
  from the later, routed layout with low output. On the eleven-device cell the
  extractor's per-net star distributes each net's
  gate-poly resistance (50–200 kΩ on `VB`, `D1`, `PN`) over every terminal, so
  R1's head carries 16.3 kΩ in series with a 14.0 kΩ resistor. Scaling the
  non-gate arms to their net's metal share gives 1.169512 V and
  `psrr_dc` 87.21 dB at the failing corner. Filed as klayout-tools#9918; the
  graph-based extraction is #613's.
- row 4d is unchanged (schematic, PASS 45/45) and stays the circuit's DR-006
  evidence. Row 5c has no record on this layout.

Not done in this revision, and why: `sim/line-regulation-post-layout` and
`sim/startup-time-post-layout` were not re-run. On this extraction they would
measure the collapsed operating point, so their pass counts would say nothing
about the circuit (the prior six-device records passed 0/15 and 30/45 respectively).
The sign-off inputs that cite these records are refreshed by
`./signoff/regenerate.sh`; the item-5 envelope for row 4b now cites the record
above and grades it as failing.

## Revision 2026-12-16 (issue #315): the post-layout benches on the revision-4 extraction

The release condition the December 15 park named was met: `klt extract
--parasitics` on the dispatch worker reports `parasitics.model_revision` 4
(host `klt 0.10.6.dev83+g7c53cedc8851`), the revision that keeps a net's
gate-poly resistance on its gate legs (klayout-tools#9918, closed by PR
#9922). The preflight ran before any snapshot was committed. On layout record
`20261215-112700-c25182b6` the revision-4 star has the same 819 R + 158 C and
the same net totals as the revision-3 snapshot of the same GDS; 135 of the 819
legs take a new value on 10 nets, R1's head on `VB` among them (16.28 →
1.42 kΩ). One snapshot (`52318dd5…`) was committed under
`sim/psrr-dc-post-layout/parasitics-snapshot/` and shared by three benches,
each on the batch backend with ngspice-47 and open_pdks `f6eeac7`:

- row 4b: `sim/psrr-dc-post-layout/records/20261216-121758-ae4c8352.md`,
  **PASS 45/45**, `psrr_band_min` 66.02–80.13 dB, binding `sf, 125 °C, 3.63 V`
  (was FAIL 44/45, not gradeable). Every corner is 0.38–5.60 dB above
  schematic row 4d.
- row 5c: `sim/line-regulation-post-layout/records/20261216-122107-ae4c8352.md`,
  `line_shift_mv` 0.026–0.231 mV, 15/15 against the 48 mV window; the record
  reads **FAIL 11/15** on its `vref_nom` sanity band at four 125 °C corners
  (was 0/15).
- row 8e: `sim/startup-time-post-layout/records/20261216-122308-ae4c8352.md`,
  **FAIL 44/45** (was 30/45). The miss is `sf, −40 °C, 2.97 V` at 1.4075 ms,
  a corner both six-device records passed; a single-corner probe of the
  record's own netlist attributes it to the `GDRV` net's 240 fF parasitic
  capacitance (0.61 ms with no parasitic capacitors, 1.07 ms with `GDRV`'s
  alone).

The extracted output regulates 2.5–4.2 % below the schematic at every corner
of the 15-point matrix (1.171 V against 1.210 V at tt, 27 °C, 3.30 V). That
deficit, not line regulation, is what keeps four `vref_nom` readings under row
5c's sanity floor. Rows 1b, 3b, 6b, 8b and 8d were not re-run on this layout
and still describe earlier ones. `sim/startup-time-post-layout`'s claim named
the injector's original six devices; it now names the eleven the composed cell
draws, read from the harness's one inventory.

The sign-off inputs that cite these records are refreshed by
`./signoff/regenerate.sh`; the item-5 envelopes for rows 4b and 5c are
re-minted from the records above. Row 4b's citation now grades `met` (45/45,
6.02 dB of margin at the binding corner; it was `check_failed` at −0.11 dB).
T1 stays 8/11: item 5 is still `check_failed` on rows 3a, 1b, 3b and 8d,
which this revision does not touch.

## Revision 2026-12-19 (issue #370, DR-021 slice H): the Monte Carlo `all` points on the `f6eeac7` campaign

The last pre-`f6eeac7` measurement behind a spec-row number was row 1c's.
#435 minted the sized yield campaign `20261219-163028-d45bfd82` on the batch
fleet under `f6eeac7`, and this revision re-derives row 1c and §3 item 6 from
it instead of re-running the bench. No simulation was run for this revision;
DR-021 slice H records the verification of that evidence (pin, deck, jobs,
counts, seeds, supersession) and the old/new comparison.

- row 1c: yield of the draws that reached the operating solution, inside the
  ratified window, **80.99 % [80.19 %, 81.76 %]** (7 864 of 9 710 at −40 °C),
  **97.20 % [96.70 %, 97.64 %]** (4 860 of 5 000 at 27 °C) and
  **91.92 % [91.13 %, 92.66 %]** (4 596 of 5 000 at 125 °C), against the
  superseded 79.41 / 95.67 / 93.33 % on 238 / 300 / 300 draws.
- row 1c's DR-005 verdict does not move: mean ± 3σ is outside the window at
  all three temperatures, on the same bound as before (upper at −40 °C by
  14.4 mV and at 27 °C by 7.8 mV, lower at 125 °C by 11.8 mV). What moved is
  the N disclosure: converged N is 9 710 / 5 000 / 5 000, so the −40 °C
  short-N clause (238 draws) no longer applies. The derived qualification is
  `sim/monte-carlo-untrimmed/records/20261219-163028-d45bfd82-dr005-qualification.md`,
  which supersedes the 2026-08-17 one and reads FAIL 3/3 against the same
  window.
- σ(VREF) reproduces the superseded record to within 1.7 % at every
  temperature (6.660 / 7.111 / 7.394 mV against 6.771 / 7.145 / 7.347 mV),
  and the means and yields are within sampling noise of an N = 300 reference
  (−0.37 / −0.72 / −0.73 mV; +1.6 / +1.5 / −1.4 percentage points). The pin,
  the platform and the seeding scheme changed together, so nothing is
  attributed; no verdict depends on it.
- **Not re-derived, and still measured under the old pin:** the PNP /
  resistor / MOS contributor breakdown, the MC-off control and the second-seed
  check. The campaign drew the `all` points and a 3x-mismatch negative control
  only; it has no isolation, MC-off or second-seed point. Row 1c therefore
  cites two records: the campaign for the `all`-family distribution, and
  `20260817-121131-d7d85b6` for the breakdown and its two checks. Closing that
  gap needs a fleet submit this revision does not carry.

Not done in this revision, and why:
`sim/trim-lsb-chained/run_trim_lsb_chained.py` still pins its 3σ freshness
constant to the superseded record's 125 °C σ (22.04 mV; the campaign reads
22.18 mV, +0.65 %). Re-pointing it would re-mint the trim records, and a
0.65 % larger required span cannot flip the trim row, which clears it by
5.2 mV and fails DR-005 on range regardless.

The sign-off inputs are refreshed by `./signoff/regenerate.sh`. T1 is
unchanged at 9/11: item 6 already cites the campaign's `klt yield` envelope
(#435), and item 5's failing rows (3a, 1b, 3b, 8d) are not touched here.

## Revision 2026-12-20 (issue #956) — Row 1c diagnosis and correction scenarios

The DR-005 3σ qualification of campaign `20261219-163028-d45bfd82` fails at
every temperature. The corrected diagnosis supersedes `20261219-163028-d45bfd82-dr005-diagnosis-r4` and is recorded in
`sim/monte-carlo-untrimmed/records/20261219-163028-d45bfd82-dr005-diagnosis-r5.md`,
minted by `sim/monte-carlo-untrimmed/diagnose_dr005.py` with no new simulation
from hash-pinned committed sources: the qualification, the campaign's
committed sample set, the offset-budget record `20261113-140022-64c42cad`,
the corner-matrix record `20261112-072452-f9871d93`, the three TC-candidate
records, the campaign and offset-budget records' linked netlist snapshots,
and DR-026's `unit-pair` replay. The solver nodesets and the campaign's
7,680 µm² of offset-contributing amplifier gate area come from those saved
decks, so later design edits cannot change those historical run settings.
It reproduces the qualification's three rows exactly. At the campaign
spread, the maximum absolute mean
difference is 6.688 mV between −40 and 27 °C, 5.837 mV between −40 and
125 °C, and 4.485 mV between 27 and 125 °C. A curve that peaks at 27 °C
can fit the window with a span greater than 5.837 mV.

- **Cause, joint.** The mean's cold-to-hot span (32.1 mV at `tt`) and the 3σ
  pair at the two extremes (42.2 mV) demand 74.2 mV of the 48 mV window:
  26.2 mV over, exactly the qualification's 14.4 mV cold-upper plus 11.8 mV
  hot-lower excess. Each term fits alone — the spread around a centred mean
  with +4.0 / +2.7 / +1.8 mV, the excursion with zero spread with
  +5.5 / +13.6 / +10.4 mV. The campaign means give a box TC of 160.5 ppm/°C
  across those three points. The offset budget in
  `design/error-amp-offset-budget.md` §10 is graded around a centred mean.
  The excursion is the primary correction target. Holding it fixed would
  require a common σ factor of 0.378, equivalent to an idealized area
  factor of 6.99 if every contributor scaled with inverse square-root area.
- **The cold set is censored.** 3 290 of 13 000 cold draws (25.3 %) did not
  reach the operating solution; the campaign deck seeds `v(gdrv)` at 2.2 V,
  where the offset-budget deck seeds 2.0 V and its header records why that
  is load-bearing under Monte Carlo. The cold converged set is non-normal
  (skew −0.37; IQR σ 6.10 mV against the sample 6.66 mV) and its mean sits
  1.57 mV (23 standard errors) above the stock sweep maximum used as the cold reference. The
  verdict does not rest on it: with the IQR or 2 %-trimmed σ the cold upper
  bound stays 12.8 / 11.7 mV outside, and the uncensored sibling deck (300
  draws, none excluded; σ 6.917 mV, mean 1.217152 V) leaves it 13.9 mV
  outside. Row 1c keeps the campaign's own sample convention.
- **Correction scenarios at `tt` / 3.30 V.** The frontier evaluates −40, 27
  and 125 °C. Using DR-026's endpoint voltages, `unit-pair` allows σ ×0.740.
  Its measured sweep spans 16.745 mV, compared with 15.793 mV across the three
  qualification temperatures. For `mixed-r1`, the scenario pairs the sweep
  maximum with −40 °C and its minimum with 125 °C. That pairing gives a fit
  at the three points with 2.2 % less total spread and a −7.7 mV nominal
  shift (rounded, zero margin), using the campaign sigmas before applying
  the common spread factor. The idealized area factor is 1.046406 across all
  contributors. Applying that factor only to the amplifier leaves demand
  0.133 mV over the window even at the best nominal shift. The pinned
  `mixed-r1` sweep stays on the operating point at 33 of 45 corners. Issue
  #958 tracks the unresolved corners and the xhigh-poly TC check.
- **Row 1c stays FAIL** and the issue stays open on the correction path: the
  corrected design needs an authorized qualification campaign and a new
  qualification record superseding the one diagnosed.

The sign-off inputs are refreshed by `./signoff/regenerate.sh`. The
characterization report and repository inventory pins reflect this revision.
T1 remains 9/11.

## Revision 2026-12-28 (issue #1002): rows 1b and 3b cite the newest post-layout record

Documentation only; no new simulation. Rows 1b and 3b and the introduction now
cite `sim/output-voltage-tc-post-layout/records/20261227-191637-333be490.md`.
The ~1.00 V `vref_27` mentioned in earlier revisions for the repaired layout was
an extraction artifact (scalar per-net resistance spread over terminals;
[#974](https://github.com/2AMLogic/sky130-bandgap/issues/974), #613 / PR #991). No verdict changes:
row 1b still fails 15/15 (now high), row 3b still fails 15/15, and T1 remains
9/11. Re-measurement with the extractor terminal-convention fix is tracked in
[#1003](https://github.com/2AMLogic/sky130-bandgap/issues/1003).

## Revision 2027-01-02 (issue #956): deterministic spread study of a low-gain variant

Documentation and new schematic-level evidence; no design-in and no Monte
Carlo. Row 1c now cites `sim/row1c-spread-study/records/20270102-085123-f4f4a662-projection.md`,
the offline projection of the issue's spread study. It reads a replayed
deterministic offset-gain probe (stock 9.864–9.953, `renull-divider`
10.225–10.315, a `low-gain` variant 7.331–7.371 V/V over −40 / 27 / 125 °C,
within 0.06 % of the provisional gains), the December campaign σ and the r5
variance shares, and deterministic sweeps as mean proxies. `renull-divider`
as archived projects 53.37 mV of window demand, 5.37 mV over the 48 mV
window with a −4.87 mV worst margin, so it does not fit. The `low-gain`
variant (a 24-unit Q2, a 12-unit R1 and a re-nulled R2 behind a 4 + 75
narrow-unit divider, lowering the offset gain to 0.74 of stock) projects
38.67 mV at one realizable setting, worst margin +4.39 mV: a projected fit
whose electrical, loading and area checks pass at schematic level, with the
claim restricted to the unloaded output. The variant's 45-corner TC bench,
`psrr-dc`, `startup-stability` and the `ll` / `hh` supply-current probes are
recorded beside it under `sim/tc-curvature-candidates/records/` and
`sim/row1c-spread-study/`. **Row 1c's measured verdict does not move: FAIL**
under DR-005; a qualification campaign needs its own authorization, and the
inventory pins are unchanged.
