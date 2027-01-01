# sim/ — the simulation harness and its evidence records

This directory holds the reproducible xschem + ngspice + sky130 harness and the
results it produces. Two rules from the root `CLAUDE.md` shape everything here:

- **Verification is the product.** No claim without a testbench. Every recorded
  result carries the PVT corner matrix (−40/27/125 °C, ±10 % supply, process
  corners) unless the record states why a subset was used — the runner
  *enforces* that by refusing to write a subset record without a
  `--subset-reason`.
- **`sim/` is append-only evidence.** Records are never edited or deleted. A
  re-run — even one that corrects a mistake — mints a new record id; a
  correction points at what it replaces via a `Supersedes` field. The runner
  refuses to start if the record id it would mint already exists on disk.

The directory layout, record-id scheme and summary-record fields follow the
house convention established in the sibling `gf180-bandgap` repo, so the two
ports read as one evidence trail. Extensions specific to this harness (PDK
version pin, tool versions, machine-readable `.json` twin of each record,
corner-sensitivity check) are documented below.

### Block-level roll-up

[`design/block-characterization-report.md`](../design/block-characterization-report.md)
rolls every ratified spec row up into one current artifact (target / measured /
binding corner / verdict / evidence citation), plus the DRC/LVS/PVT/Monte
Carlo/post-layout verification-status summary and known blind spots (T1
checklist item 8). It is a snapshot, not a live view: per its own regeneration
rule, it goes stale the moment a new record lands under any `sim/*/records/`
or `layout/**/reports/` directory it cites, or a spec/DR changes — re-derive
its rows from the newest record on disk before trusting it, don't assume it
tracks `main` automatically.

### Draft-graded vs. ratified-graded records — read the claim text, not the date

The target spec was ratified on **2026-08-11** by
[DR-005](../spec/decision-records/DR-005-ratify-target-spec.md) (output
accuracy re-cast to ±2 % untrimmed / ±0.5 % trimmed) and its PSRR row amended
by [DR-006](../spec/decision-records/DR-006-psrr-frequency-qualification.md).
The benches that grade the untrimmed accuracy rows were only re-pointed at the
ratified bounds on **2026-08-16** (issue #177) — five days later.

**A record's date therefore does not tell you which spec it was graded
against; its own claim text does.** A record is *draft-graded* iff its
`**Claim**` line contains `Target specification (DRAFT)` or `PROVISIONAL
against the draft spec`, and *ratified-graded* iff that line cites DR-005 (and
DR-006 for the PSRR row). Grep the record rather than inferring from the
record id:

```bash
# every draft-graded record on disk, whatever its date
git grep -l "Target specification (DRAFT)\|PROVISIONAL against the draft spec" \
  -- 'sim/*/records/*.md'
```

Consequences worth stating explicitly:

- Every record dated **before 2026-08-11** is draft-graded (pre-ratification).
- The **13 records dated 2026-08-11 → 2026-08-16** that the grep above still
  returns are post-ratification *by date* but draft-graded *in fact* — they
  were emitted in the gap between DR-005 and the bench re-pointing. Do not
  read them as ratified-spec evidence.
- **No bench remains unconverted as of issue #279 (2026-09-10).** As of the
  2026-08-16 re-pointing, the post-layout wrappers `sim/line-regulation-post-layout/`,
  `sim/quiescent-current-post-layout/` and `sim/startup-time-post-layout/` each
  inherited its wrapped bench's re-pointed manifest but still had a draft-graded
  newest record on disk. `sim/line-regulation-post-layout/` was cleared by issue
  #193's same-day re-run; `sim/quiescent-current-post-layout/` and
  `sim/startup-time-post-layout/` are cleared by issue #279's re-run — each now has
  a ratified-graded newest record (citing DR-005, DR-006 where applicable). The grep
  above returns only historical records that are no longer the newest in their
  directory. (`sim/trim-range-monotonicity/` grades the **trimmed** claim under
  DR-002 and is outside #177's untrimmed scope; its runner still carries the draft
  sentence — unaffected by #279.)

Per the append-only rule, no draft-graded record is ever edited or deleted;
read them as draft-spec evidence and let a newer record carry the ratified
verdict.

---

## Quick start (cold machine)

```bash
# 1. install the pinned PDK (~1 min; see sim/pdk.json for the pin)
pip install ciel==2.6.1
ciel enable --pdk-family sky130 -l sky130_fd_pr f6eeac7dad085ffcc829ccfd721f7b4ce39edcf7

# 2. sanity-check the toolchain and PDK resolution
python3 sim/bin/corner-run.py --print-env

# 3. run the harness smoke test over the full PVT matrix (45 points, ~1 min)
python3 sim/bin/corner-run.py sim/pdk-smoke
```

Prerequisites, all machine-level (not vendored here): `ngspice`, `xschem`,
`ciel` (2.6.1), `python3` (3.9+, standard library only). Provisioning them on a dev
box is issue #17's scope; this harness only *verifies* they are present and
records the versions it used.

### Driving the tools by hand

```bash
source sim/bin/pdk-env.sh      # exports PDK_ROOT, PDK, SKY130_MODEL_LIB, XSCHEM_RCFILE
xschem --rcfile "$XSCHEM_RCFILE" sim/pdk-smoke/testbench/tb_pdk_smoke.sch
cp sim/spiceinit ./.spiceinit  # ngspice needs these settings to read PDK libs
```

`sim/bin/pdk-env.sh` is a thin wrapper around `corner-run.py --print-env`, so
interactive sessions and the runner resolve the PDK identically.

---

## How the harness is wired

| Piece | File | Role |
|---|---|---|
| PDK pin | `sim/pdk.json` | open_pdks commit, variant, model-library path, the process-corner names that actually exist in the PDK library |
| ngspice settings | `sim/spiceinit` | `ngbehavior=hsa` etc. required to read the sky130 libs; copied into the scratch run dir as `.spiceinit` |
| xschem config | `sim/xschemrc` | project-local rc that sources the PDK's own xschemrc (so `sky130_fd_pr/*.sym` resolves) and keeps generated netlists out of the tracked tree |
| corner runner | `sim/bin/corner-run.py` | netlist → deck → ngspice → parse → record |
| env helper | `sim/bin/pdk-env.sh` | `source` it for interactive xschem/ngspice work |
| experiment | `sim/<slug>/experiment.json` | what is being claimed, which corners, which measurements and their limits |

**PDK resolution order**: `$PDK_ROOT` → `default_pdk_root` (`~/.ciel`) from
`sim/pdk.json`; variant from `$PDK` → `variant` in `sim/pdk.json`. The runner
reads the open_pdks revision from the resolved tree's `SOURCES` file (never
from the path, so a stray `~/.volare` tree cannot pass as the pin) and
**refuses to run against a version other than the pin** unless
`--allow-pdk-mismatch` is passed — in which case the record says so. That is
what makes a record re-runnable months later.

**What the runner injects** (so one testbench serves the whole matrix): the
`.lib <models> <corner>` include, `.temp`, `.param vsup=<supply>`, `.option`s
from the manifest, and the `.control` block that runs the analyses, evaluates
each measurement expression into a `meas_<name>` vector and prints it. The
testbench schematic therefore contains no corner, no temperature, no numeric
supply and no analysis block.

**Per-corner artifacts**: each corner's `.log` embeds the exact deck that was
fed to ngspice (prefixed with `|`) plus raw stdout/stderr, so a record is
auditable without regenerating anything. Scratch decks and xschem output live
in the gitignored `sim/build/`; only the netlist snapshot, the per-corner logs
and the record are committed.

---

## Directory / naming convention

```
sim/
  README.md                          # this file
  pdk.json                           # PDK version pin
  spiceinit                          # ngspice init settings
  xschemrc                           # project-local xschem config
  bin/
    corner-run.py                    # PVT corner runner
    pdk-env.sh                       # `source` for interactive use
  build/                             # gitignored scratch (decks, xschem netlists)
  tests/                             # unit coverage for the evidence-minting
                                     # harnesses (run by `npm run check:ci`)
  <experiment-slug>/                 # e.g. pdk-smoke, output-voltage-tc, psrr-dc
    experiment.json                  # manifest: claim, corners, measurements, limits
    testbench/                       # xschem schematic(s) for this experiment
    netlist-snapshots/
      <record-id>.spice              # frozen netlist used for this record
    corners/
      <record-id>/
        <corner-id>.log              # deck + raw ngspice output per PVT point
                                     # (git-ignored; bytes live in the artifact
                                     # store, manifest in manifests/artifacts/)
    records/
      <record-id>.md                 # append-only summary record (human)
      <record-id>.json               # same record, machine-readable
```

- **`<experiment-slug>`** — kebab-case name for the claim under test
  (`output-voltage-tc`, `psrr-dc`, `startup`, `mc-untrimmed`, …). One directory
  per distinct claim, not per run.
- **`<record-id>`** — `<YYYYMMDD>-<HHMMSS>-<short-git-sha>` in UTC, e.g.
  `20260730-032150-080179e`. The same id ties together the netlist snapshot,
  the per-corner logs and both record files for one run. Re-runs mint a new id.
- **`<corner-id>`** — `<process>_<temp>c_<supply>v`, e.g. `ss_-40c_2.97v`,
  `tt_27c_3.30v`, `ff_125c_3.63v`.
- **`testbench/`** is not versioned per record. If a testbench change could
  affect comparability across records, say so in the new record (the frozen
  netlist snapshot is what actually pins what ran).

## Summary record fields

Each run writes `records/<record-id>.md` (and a `.json` twin with every parsed
number, limit and verdict, for tooling):

| Field | Meaning |
|---|---|
| Record ID | matches the filename, the snapshot and the `corners/` subdirectory |
| Experiment | slug + title from the manifest |
| Claim | which spec parameter/line this substantiates (`spec/<file>.md#<anchor>` once specs are ratified — see issue #1) |
| Netlist provenance | `schematic` (`design/…`, `sim/…/testbench/…`) or `extracted` (post-layout, `layout/…`) — required so post-layout re-runs are distinguishable |
| PDK | variant + open_pdks commit actually used, whether it matches `sim/pdk.json`, and the model library path |
| Tools | ngspice / xschem / OS / python versions used |
| Jobs | how many corners ran concurrently (`--jobs`/`-j`; `1` = serial, today's default) |
| Repo state | short sha, branch, and whether the working tree was dirty at run time |
| Corner matrix run | the (process, temperature, supply) points actually executed; must be the full PVT matrix unless a subset reason is recorded |
| Statistical convention | N samples and sigma level for distribution claims (e.g. Monte Carlo mismatch); `N/A` for corner-matrix claims |
| Result | per-corner pass/fail with measured values, plus an overall verdict |
| Links | testbench, manifest, netlist snapshot, raw logs, json record |
| Timestamp / author | UTC timestamp and who (human or agent) ran it |
| Supersedes | prior `<record-id>` this corrects or re-runs (post-layout deltas included); `(none)` otherwise |

### Append-only rule

`records/*` files are never edited or deleted after creation — this applies
even to typo fixes, because the append-only guarantee is the whole point of an
evidence trail. Corrections mint a new record that references the prior one via
**Supersedes**. This mirrors the status/supersession language used for `spec/`
decision records, so both conventions read as one house style.

**Re-minting a derived envelope.** A record's *derived* artifacts — a `klt
yield` envelope emitted from the record's own corner logs, say — are records
too, and the rule is the same: when one has to be regenerated (a harness bug
baked something wrong into it), it is re-minted under a **new** record id
beside the original, never rewritten. `sim/monte-carlo-untrimmed/
emit_klt_yield.py --envelope-id <new-id>` is that mode: it reads the source
record's committed corner logs, writes `<new-id>-klt-yield{-input}.json` plus a
`<new-id>-klt-yield.md` note carrying the **Supersedes** line and the reason,
leaves the source record's own `.json`/`.md` untouched, and refuses outright if
any of the three target files already exists. The bare `emit_klt_yield.py
<record_id>` refuses the same way when `<record_id>-klt-yield{,-input}.json`
already exists (issue #713) — re-mint a committed record under a new id, and
delete the uncommitted envelope first to regrade one that is not yet
committed. Worked example:
`records/20260923-062524-1e38c62-klt-yield.md` (issue #288 — the superseded
envelope had leaked an absolute, machine-local `samples` path).

**Provenance hygiene applies to what a harness writes, not only to what a
human writes.** Repo-relative paths only; an external input is pinned by
identity (name/version/`content_hash`), never by its location on one machine.
The full rule is klayout-tools' `docs/design-evidence-tiers.md` → "Provenance hygiene in
evidence records"; `sim/tests/` holds the checks that keep committed records
honest about it.

---

## Writing a new experiment

1. `mkdir -p sim/<slug>/{testbench,netlist-snapshots,corners,records}`
2. Draw the testbench in xschem (`--rcfile sim/xschemrc`). Leave out the
   corner include, `.temp`, the numeric supply (use `'vsup'`) and any
   `.control` block — the runner owns those. Name the nets you intend to
   measure; connectivity by `lab_pin` label is fine.
3. Write `sim/<slug>/experiment.json`:

```json
{
  "slug": "output-voltage-tc",
  "title": "…",
  "claim": "spec/bandgap.md#output-voltage-tc — …",
  "provenance": "schematic",
  "provenance_source": "sim/output-voltage-tc/testbench/tb_vref_tc.sch",
  "schematic": "testbench/tb_vref_tc.sch",
  "statistical_convention": "N/A (corner-matrix claim)",
  "corners": {
    "process": ["tt", "ss", "ff", "sf", "fs"],
    "temperature_c": [-40, 27, 125],
    "supply_v": [2.97, 3.3, 3.63]
  },
  "quick_subset": [["tt", 27, 3.3]],
  "deck": { "options": ["wnflag=1"], "params": {}, "analyses": ["op"] },
  "measurements": [
    { "name": "vref", "expr": "v(vref)", "unit": "V", "min": 1.188, "max": 1.212 }
  ],
  "spread_checks": []
}
```

   - `analyses` is a list of ngspice `.control` commands (`op`, `dc …`,
     `tran …`) run before measurements are evaluated.
   - `measurements[].expr` is any ngspice expression valid after those
     analyses; `min`/`max` are the pass window (omit either for one-sided).
   - `spread_checks` assert that a measurement *moves* across the matrix — a
     cheap guard against a harness that silently stops applying corners.
   - Process-corner names must appear in `sim/pdk.json` `process_corners`
     (which lists what the PDK's ngspice library really defines: `tt`, `ss`,
     `ff`, `sf`, `fs`; resistor/cap skew, `*_mm` mismatch and `mc` sections
     also exist in the library and can be added there once used).
4. Run it: `python3 sim/bin/corner-run.py sim/<slug>`
5. Commit the produced record, netlist snapshot, and
   `manifests/artifacts/<slug>-<record-id>.{manifest.json,md}`. The per-corner
   logs are stored in the fleet artifact store by the harness and are not
   committed (`sim/*/corners/` is git-ignored; see
   `manifests/artifacts/README.md`). The run needs `$KLT_ARTIFACT_BROKER` and
   fails closed without it. Logs committed before this change stay tracked.

### Experiments that do not go through the corner runner

`corner-run.py` runs **one deterministic deck per PVT point**. A claim about a
*distribution* — local mismatch, circuit-level Monte Carlo — needs the same deck
resampled N times at a single process point, which is a different axis. Those
experiments ship a bespoke run script next to their testbench instead of an
`experiment.json`:

| Experiment | Script | Why not the corner runner |
|---|---|---|
| `sim/pnp-mismatch/` | `run_pnp_mismatch.py` | N = 300 Monte Carlo samples per point; the PDK's `MC_MM_SWITCH` mismatch terms are re-drawn on each ngspice `reset` |
| `sim/error-amp-offset-mc/` | `run_amp_offset_mc.py` | N = 300 Monte Carlo samples per point of the error amplifier's input-referred offset; same `MC_MM_SWITCH` resampling-per-`reset` need as `sim/pnp-mismatch/` |
| `sim/monte-carlo-untrimmed/` | `run_mc_untrimmed.py` | N = 300 Monte Carlo samples per point, wrapping `sim/output-voltage-tc`'s own bench unmodified to report the untrimmed ±2 % claim's σ/yield with a PNP/resistor/amp-mirror contributor breakdown (issue #12); isolates each family by zeroing the PDK's own `sw_mm_*` coefficients for the other two. `--yield-campaign` instead runs the `all` points only, sized per temperature and each beside a seeded negative control, for T1 item 6's `klt yield` envelope (issue #435) |
| `sim/trim-range-monotonicity/` | `run_trim_sweep.py` | Sweeps `design/bandgap_core.sch`'s own `n_r2_trim` trim-code parameter (issue #13); wraps `sim/output-voltage-tc`'s bench unmodified but needs a different value of a `.subckt`-internal `L=` parameter per run, which the corner runner's manifest-level `deck.params` cannot override (they land before the netlisted body; SPICE resolves that expression at `.subckt` definition time) — this script edits the netlisted body's own default line in place instead |
| `sim/res-array-resize/` | `run_res_array_resize.py` | Re-derives and PVT-verifies `n_r1`/`n_r2` against the routed layout's real *chained*-array R1/R2A/R2B topology (issue #99, DR-003 follow-up); a *body-substitution* claim, not a `deck.params` override — it replaces each single `res_high_po` device line with a chain of separately-instantiated unit devices at the layout's own decomposition, parameterized on arbitrary `n_r1`/`n_r2`/trim code, extending `sim/res-array-head-resistance`'s Phase B pattern |
| `sim/trim-lsb-extracted/` | `run_trim_lsb_post_layout.py` | `trim-lsb-chained`'s DR-002 checks on the extracted layout, all 17 codes, as one 255-deck fleet job; codes other than the drawn code 0 are constructed by moving the extracted `VA`/`VB` network to the tap (issue #1010). Re-run after a layout or extractor change. Per-code steps carry up to about ±0.6 mV of default-tolerance solver noise on record `20261229-225455-c140771d`; span and mean step are far coarser than that. `--attach` accepts only a job whose logs echo the digest of the inputs being recorded, so jobs submitted before that echo existed (including this record's) cannot be re-attached |
| `sim/trim-lsb-chained/` | `run_trim_lsb_chained.py` | Re-derives DR-002's monotonic/span/LSB trim criteria against the chained fine-trim topology at the adopted `n_r1=7`/`n_r2=50` sizing, and verifies a fine-unit-length (`r_lseg_trim`) fix (issue #106, DR-002 revision); extends `sim/res-array-resize`'s body-substitution pattern with one more axis (candidate fine-trim unit length) it did not sweep |
| `sim/divider-tap-trim/` | `run_divider_tap_trim.py` | A study of a magnitude-only trim at the output-divider tap of #1029's `renull-divider` candidate (issue #1031), not a design-in. The axis is the trim code, and one deck reads every code of a ladder state from the chain's own nodes, so the runner adds those per-code measurements to `sim/output-voltage-tc`'s pinned bench and replaces only the divider in the candidate's netlist. Batch only. `study.py` grades the committed records against DR-005's trim row and DR-002's engineering checks without simulating, and `stock_r2_trim_tc.py` tabulates the stock R2 trim's box TC per code from the archived `trim-lsb-chained` record. Details: [`divider-tap-trim/README.md`](divider-tap-trim/README.md). |
| `sim/output-voltage-tc-post-layout/` | `run_post_layout_vref_tc.py` | Post-layout (`provenance: extracted`) re-run of `sim/output-voltage-tc`'s claim (issue #16). The DUT body comes from `klt extract --parasitics` on the routed `layout/bandgap-core/` GDS, translated to simulatable sky130 vendor models (`sim/bin/post_layout_common.py` module docstring), which xschem-netlisting a schematic cannot produce. Wraps `sim/output-voltage-tc/testbench/tb_vref_tc.sch` unmodified, swapping the netlisted `.subckt bandgap_core`/`.subckt error_amp` blocks for the extracted layout. Details: [`output-voltage-tc-post-layout/README.md`](output-voltage-tc-post-layout/README.md). |
| `sim/quiescent-current-post-layout/` | `run_post_layout_iq.py` | Post-layout re-run of `sim/quiescent-current`'s Iq claim (issue #16): same extracted-layout DUT body as the row above, wrapping `sim/quiescent-current/testbench/tb_vref_iq.sch` unmodified, over the full 45-point matrix. Its `README.md` carries the divergence finding issue #16 requires. Details: [`quiescent-current-post-layout/README.md`](quiescent-current-post-layout/README.md). |
| `sim/psrr-dc-post-layout/` | `run_post_layout_psrr.py` | Post-layout re-run of `sim/psrr-dc`'s PSRR claim (issue #16): same extracted-layout DUT body, wrapping `sim/psrr-dc/testbench/tb_vref_psrr.sch` unmodified, over the full 45-point matrix (the AC sweep lives inside the deck). Its `README.md` carries the divergence finding issue #16 requires. Details: [`psrr-dc-post-layout/README.md`](psrr-dc-post-layout/README.md). |
| `sim/line-regulation-post-layout/` | `run_post_layout_linereg.py` | Post-layout re-run of `sim/line-regulation`'s large-signal DC claim (issue #16): same extracted-layout DUT body, wrapping `sim/line-regulation/testbench/tb_vref_linereg.sch` unmodified. Runs the same 15-point subset (process x temperature, supply collapsed) as the schematic-level bench, via the shared runner's `supply_override` (symmetric to `output-voltage-tc-post-layout`'s `temp_override`). Its `README.md` carries the divergence findings issue #16 requires and the same-sizing schematic baseline they are measured against. Details: [`line-regulation-post-layout/README.md`](line-regulation-post-layout/README.md). |
| `sim/startup-time-post-layout/` | `run_post_layout_startup_time.py` | Post-layout re-run of `sim/startup-time`'s supply-ramp startup-time claim (issue #16), same extracted-layout DUT body, wrapping `sim/startup-time/testbench/tb_vref_startup.sch` unmodified, over the full 45-point matrix. The composed cell draws `design/startup_injector.sch` (issue #285), so the post-layout DUT is core+injector while the schematic-level bench it wraps stays the bare core; the two halves measure different circuits on purpose. Verdict and the history of earlier record shapes are in its `README.md`. Details: [`startup-time-post-layout/README.md`](startup-time-post-layout/README.md). |
| `sim/startup-stability-post-layout/` | `run_post_layout_startup_stability.py` | Restructured by issue #299: does not wrap its schematic-level sibling. It carries its own `testbench/tb_startup_stability_pl.sch` and `experiment.json`; the DUT is the composed cell alone (`design/bandgap_core.sym` instances only), because the extracted body supplies the injector itself. Measurements that need a bare-core control instance are not expressible on a drawn monolithic cell and stay at schematic level; a bound plus a precondition replaces them, and `post_layout_common.require_layout_draws_injector()` refuses the run against a layout record whose LVS reference netlist does not state the injector's six device cards (`MMPC1`, `MMPC2`, `MMNS`, `MMNI`, `MMNC`, `QQS`). Newest evidence is the latest entry under `sim/startup-stability-post-layout/records/`; the pre-#299 shape and its findings are in the bench `README.md`. Details: [`startup-stability-post-layout/README.md`](startup-stability-post-layout/README.md). |
| `sim/startup-ramp-post-layout/` | `run_post_layout_startup_ramp.py` | Restructured by issue #299, same shape and same `require_layout_draws_injector()` precondition as the row above: own `testbench/tb_startup_ramp_pl.sch` (each `design/bandgap_core.sym` alone, no separate injector instance) and own `experiment.json`, which drops the bare-core-control-copy measurements. Those claims stay at schematic level. The numerical stand-in for the control is `t_start_g`: a cell with no working injector never produces its `v(VREFG)` crossing, so the corner fails outright. Newest evidence is the latest entry under `sim/startup-ramp-post-layout/records/`; verdicts and the pre-#299 shape are in the bench `README.md`. Details: [`startup-ramp-post-layout/README.md`](startup-ramp-post-layout/README.md). |
| `sim/psrr-injector-attribution/` | `run_psrr_injector_attribution.py` | Device-branch attribution, not a spec claim (issue #306, follow-up to #300): answers which device inside `design/startup_injector.sch` dominates the PSRR collapse `sim/psrr-dc-with-injector` records. It needs its own script because the axis is body variant x corner (five bodies, each cutting one GDRV-touching branch, over the full 45-point matrix), and because the circuit under test is the committed netlist snapshot `sim/psrr-dc-with-injector/netlist-snapshots/20260923-124813-af9ff1e.spice`, not a fresh netlist of `design/`, so a later design fix cannot silently re-point the attribution. Measurement expressions, limits and solver options are byte-identical to `sim/psrr-dc-with-injector/experiment.json`'s. Its checks are attribution assertions, not spec verdicts. Newest evidence is the latest entry under `sim/psrr-injector-attribution/records/`; the findings are in its `README.md`. Details: [`psrr-injector-attribution/README.md`](psrr-injector-attribution/README.md). |

`startup-stability-post-layout` and `startup-ramp-post-layout` instantiate `design/bandgap_core.sym` alone; `build_extracted_body()` and its `.subckt`-scoped `strip_schematic_subckts()` (only the NAMED blocks are removed) are shared by every post-layout bench. The history of how those two benches' DUT shape changed (issue #285/#299) is in [`startup-stability-post-layout/README.md`](startup-stability-post-layout/README.md).

### Issue #16's `sim/monte-carlo-untrimmed` (#12) conditional: judgment call

Issue #16's Acceptance Criteria make `sim/monte-carlo-untrimmed`'s (#12)
post-layout re-run **conditional**: only if extraction "meaningfully shifts
the operating point or the trim range," and the AC explicitly requires that
judgment to be documented, not skipped silently. `sim/monte-carlo-untrimmed`
wraps `sim/output-voltage-tc`'s bench unchanged and reports the untrimmed
±2 % `vref` claim's mismatch-driven σ/yield, so the question this conditional
actually asks is: does the *extraction* (not any other change already
committed to `design/bandgap_core.sch`) move `vref`'s nominal operating point
or the resistor ratio the trim ladder walks enough to change that
distribution's story?

**Judgment: no — the extraction-specific contribution is not meaningful, and
`sim/monte-carlo-untrimmed` does not need a post-layout re-run for issue
#16.** The evidence, all already measured and committed by the five
completed post-layout benches above:

- `sim/line-regulation-post-layout/README.md`'s nodal-analysis attribution is
  the most directly on-point data available: separating the extracted
  netlist's 143 resistor devices from its 813 `klt extract --parasitics`
  star-R elements shows `K = R2/R1` — the ratio that sets `vref`'s nominal
  operating point and that the trim ladder walks — moves by **−0.2 %** from
  parasitics alone (7.6301 drawn-only → 7.6148 extracted). A −0.2 % shift on
  the quantity a mismatch-driven yield/sigma claim is most sensitive to is
  far below anything that would change which corners pass or fail a ±2 %
  window.
- The much larger shifts the other benches document (`sim/quiescent-current-post-layout/`'s
  −35.8 % Iq [re-measured 2026-11-15 by issue #560 at the klt-0.8.0 pin: −10.5 % mean,
  verdict unchanged 45/45 PASS — see that bench's `README.md`],
  `sim/psrr-dc-post-layout/`'s −4.05 dB PSRR,
  `sim/line-regulation-post-layout/`'s +29.6 mV `vref_nom`) are, per those
  same README's own attributions, either (a) the **drawn chained-array
  topology** — a `design/bandgap_core.sch` change from the DR-003 resize
  (issue #99) that already exists at schematic level, independent of
  extraction — or (b) an **AC small-signal** effect (`psrr_dc`/`psrr_1k`)
  that a DC mismatch/yield claim does not probe. Neither is the extraction
  effect this conditional is asking about.
- `startup-ramp-post-layout` and `startup-stability-post-layout` (this
  increment) both diverge from their schematic baselines by margins
  (a handful of near-threshold `vref_spread` corners, dvref +15.5 mV vs
  +8.70 mV) that are consistent in kind and scale with the resistance-network
  effects the other benches already attribute to the same extraction — no
  new mechanism, and nothing that touches `vref`'s nominal value or the trim
  ladder directly. (**Restated 2026-09-24, issue #299**: both benches were
  restructured onto the all-extracted composed cell, so `dvref` is no longer
  measured post-layout at all and the `vref_spread` comparison is no longer a
  clean extraction delta — the DUT construction and the layout record moved
  together. The conclusion this bullet draws is unaffected: neither bench's
  post-layout record touches `vref`'s nominal value or the trim ladder. See
  each bench's own `README.md` addendum.)

**What this judgment call did not close, at the time it was written.**
`sim/monte-carlo-untrimmed`'s newest record at the time
(`20260803-142259-544cc5e`) predated the DR-003 resize (`n_r2` 54→50, later
51) the same way the pre-this-increment
`sim/startup-ramp`/`sim/startup-stability`/`sim/line-regulation` schematic
records did — a schematic-level re-run at the current chained-array sizing
was an open, pre-existing gap, orthogonal to issue #16's scope (a
resize-currency gap, not a layout/extraction verification gap) and not
created or worsened by that increment. **Closed by issue #180**:
`sim/monte-carlo-untrimmed/records/20260817-121131-d7d85b6` re-runs this
same bench against the current chained-array design (`n_r2=51`, issue #178)
and the ratified ±2 % window (DR-005), superseding `20260816-091855-69a8867`
(issue #177's re-point, itself still `n_r2=50`) in turn. This paragraph is
kept for the historical record of the judgment call's own scope statement,
not because the gap it named is still open.

For any future post-layout bench whose DUT is fully covered by the existing
all-extracted (or, per the two rows above, mixed-provenance) path, the whole
run — extraction, device translation, body substitution, record minting,
corner loop, record schema — is
`sim/bin/post_layout_runner.run_post_layout_experiment()` (the per-bench runner,
split out of `sim/bin/post_layout_common.py` by issue #803); a new bench is a
~40-line file declaring its slug, the schematic-level experiment it wraps,
and its claim sentence (see
`sim/quiescent-current-post-layout/run_post_layout_iq.py`, the shortest
example). The testbench is not declared separately: the runner netlists the
`schematic` the selected `experiment.json` names, for a wrapped manifest and
for a bench's own alike (issue #942), so the record's `links.testbench` and
provenance sentence always name the testbench the manifest's measurements
were written for. Only pass `temp_override`/`supply_override`/`subset_reason`
if the bench's own deck sweeps that axis internally. Pass
`requires_drawn_injector=True` only for a bench whose DUT must be the composed
cell (the two startup benches): the runner then runs
`post_layout_common.require_layout_draws_injector()` itself, right after its
single parse of the arguments, and extracts from the record that check passed
(#869, #884) — a bench never parses `argv` or runs that guard on its own.

That runner sits on two `sim/bin` modules, each importing only the layer
below it: `post_layout_common.py` (layout-record resolution, `klt extract
--parasitics`, the cross-bench parasitics-snapshot lookup,
`build_extracted_body()`) and, under it since issue #816, the leaf
`post_layout_spice.py` -- the pure SPICE-text layer
(`translate_extracted_netlist()`, the MOS-flavour wrapper gate, the
`.subckt` slicing/wrapping helpers), which imports nothing but the stdlib
and `scripts/ci/mos_flavour.py`:

```
post_layout_spice  <-  post_layout_common  <-  post_layout_runner
```

`sim/pex-native/measure_command.py` imports `sim_common` and
`post_layout_spice` directly for the same reason (a `klt pex
--measure-command` hook needs the translator, not the layout-record and
snapshot machinery), and `sim/tests/test_post_layout_batch.py`'s
`ModuleBoundaryTest` pins the boundary with a fresh-interpreter import.

Such a script still has to behave like the harness:

- reuse `sim/bin/corner-run.py`'s PDK resolution and **pin enforcement**
  (import it; don't re-implement it), so a record is reproducible the same way;
- mint the same `<record-id>`, refuse to overwrite anything under
  `sim/<slug>/`, and write **both** the `.md` and the `.json` twin;
- commit the netlist snapshot and one raw log per ngspice invocation, with the
  exact deck embedded in the log;
- state the process/temperature/supply subset justification **in the record
  body**. Since issue #284 the shared runner *does* accept
  `--process` / `--temp` / `--supply` / `--subset-reason` on this path too, and
  enforces the reason exactly as `corner-run.py` does — but only for an axis the
  bench's own script leaves open. An axis the script pins deliberately (because
  the deck sweeps it internally, or because the bench's acceptance criteria scope
  it to worst corners) is refused from the command line with an error naming the
  pin, so a per-invocation override can never quietly undo a pin whose reason
  lives in the script. Anything the flags do not cover is still a prose
  obligation;
- carry a **control point that must fail if the mechanism under test is not
  actually active** (e.g. `sim/pnp-mismatch/` re-runs its deck on the plain
  `tt` section, where every σ must come back exactly 0). A Monte Carlo harness
  that silently sampled nothing would otherwise produce a plausible record.

### Runner options

| Flag | Effect |
|---|---|
| `--print-env` | print PDK env exports and exit |
| `--process tt,ss` / `--temp 27` / `--supply 3.3` | override a matrix axis (marks the run a subset). A **negative** temperature needs the `=` form, `--temp=-40,125` — a bare `--temp -40` is read by argparse as a missing argument followed by an unknown option |
| `--quick` | run the manifest's `quick_subset` only |
| `--subset-reason "…"` | **required** for any subset; recorded verbatim |
| `--supersedes <record-id>` | record which prior record this replaces |
| `--author`, `--timeout` | record author (default `git config user.email`), per-corner ngspice timeout (default 300 s locally, 10800 s with `--backend batch`) |
| `--backend local\|batch` | where corners run (default `local`). `batch` sends the matrix to the Spot batch fleet through `klt sim --backend batch`; enabled for every pre-layout bench except `error-amp-loop` (`batch_sim.BATCH_ENABLED_SLUGS`; post-layout runners: see "Post-layout benches on the batch backend"). See "Batch backend" below. A failed submission is an error, never a local fallback |
| `--batch-capacity-wait-s N`, `--batch-runner-version-check enforce\|warn` | batch only: how long to wait out a Spot capacity refusal per submission (default 3600), and klt's runner/client version-skew policy (default `enforce`; leave it) |
| `-j N`, `--jobs N` | run up to `N` corners concurrently (default: `1`, serial -- today's unchanged behavior). Each corner is an independent `ngspice` process with its own scratch deck and its own `--timeout`, enforced per-process regardless of `N`; corner results are always written into the record in matrix order, never completion order. Recorded in the written record's `jobs` field |
| `--allow-pdk-mismatch` | run against a non-pinned PDK; the record flags it |
| `--dry-run` | netlist, print the corner list and one deck, write nothing under `sim/<slug>/` |

Exit status: `0` all checks passed, `2` a record was written but something
failed, `1` harness/setup error (no record written).

### Post-layout benches on the batch backend (issue #396)

The `sim/*-post-layout/run_post_layout_*.py` runners share
`sim/bin/post_layout_runner.py`'s `run_post_layout_experiment()`, which now
accepts `--backend local|batch` (default `local`), `--batch-capacity-wait-s`
and `--batch-runner-version-check` with the same meaning as `corner-run.py`'s,
and `--timeout` defaults to 600 s with `--backend batch`
(`batch_sim.POST_LAYOUT_BATCH_TIMEOUT_S`). The extracted-netlist body is
written into each request's netlist file, so nothing but the klt client runs
on the dispatch host; `--dry-run` prints the per-supply requests and submits
nothing; a failed submission is an error, never a local run.

That 600 s is this path's own budget, not `corner-run.py`'s 10 800 s
(`batch_sim.DEFAULT_BATCH_TIMEOUT_S`, sized in issue #320 from a ~6.4 ks
homotopy-stepped DC corner). The fleet caps a **whole job** at
`max_job_seconds` = 3 600 s and klt bounds a job conservatively at
`timeout_s x units-per-shard + 120 s`, so a 10 800 s per-corner budget cannot
fit at any `remote.hosts` value: klt only warns, then the job is killed at the
ceiling with every unit reported `batch_job_timeout`, i.e. the declared budget
was unenforceable and each shard carried a single corner. The slowest corner
across all seven post-layout benches' newest records is 96.7 s
(`startup-ramp-post-layout`, record `20260924-041313-999407b`), so 600 s is
~6x the measured worst case and `batch_sim.shard_hosts()` packs 5 corners per
job (bound 3 120 s for the 15-corners-per-supply groups these benches build).
On this path an over-ceiling `--timeout` is now a **loud error** rather than a
warning: `batch_sim.require_job_bound_fits()` refuses anything above 3 480 s
before submission, and for `--dry-run` too, so a request that could not run is
never printed as if it were valid (issue #510). The pre-layout path keeps its
own 10 800 s default and is deliberately not ceiling-enforced -- that budget is
#320's measurement and changing it is a separate decision.

**`--timeout` means different things on the two Monte Carlo backends.** For
`sim/monte-carlo-untrimmed` and `sim/error-amp-offset-mc`, a local run bounds
one **point** -- all N samples run in a single ngspice `.control` loop -- so
their local defaults stay 3 600 s and 7 200 s. On the fleet the same number
becomes the request's `options.timeout_s`, which bounds **one sample**: an MC
request's units are its `monte_carlo.n` draws. Passing a per-point budget
through unchanged therefore declared a bound `n` times larger than klt
enforces, and at 3 600 s even a single sample is over the whole-job ceiling, so
no `remote.hosts` split fit and every request asked for **one Spot host per
sample** -- the three committed `monte-carlo-untrimmed` batch attempts asked
for 280 hosts each and lost 174 / 177 / 170 shards, for samples that finish in
14-39 s (issue #528). With `--backend batch` and no `--timeout`, both runners
now default to 90 s (`mc_batch.MC_BATCH_TIMEOUT_S`), ~2.3x the slowest sample
measured across both benches' batch records (38.8 s,
`monte-carlo-untrimmed/records/20261105-061037-ef9df345`; the error-amp bench's
worst is 3.9 s). A job runs 8 samples at once (`MC_JOB_WORKERS`), and
`mc_batch.mc_shard_hosts()` sizes for that: 300 samples are one job with a
3 540 s worst-case bound, sent as `batch.job_timeout_s`. Sizing them as if they ran
one at a time asked for 22 Spot hosts per point, ~300 for the 14-point campaign. As on the post-layout path, an over-ceiling
`--timeout` is a **loud error** before anything is written or submitted, on
`--dry-run` too, and it names a budget that fits. Pass `--timeout` explicitly
to override on either backend.

| Runner | `--backend batch` | Why |
|---|---|---|
| `psrr-dc-post-layout` | yes | `ac` analysis, scalar expressions |
| `quiescent-current-post-layout` | yes | `op` analysis, scalar expressions |
| `startup-stability-post-layout` | yes | `dc` + `let` intermediates (inlined, as for `startup-stability`) |
| `startup-ramp-post-layout` | yes (issue #510) | translated; `tran` deck measured with `meas tran ... WHEN/FIND AT` cards, sent as one `analysis_steps[]` step |
| `startup-time-post-layout` | yes (issue #510) | translated; `tran` deck measured with `meas tran FIND ... AT` cards, sent as one `analysis_steps[]` step |
| `line-regulation-post-layout` | yes (issue #510) | translated; in-deck `dc v1` sweep plus a `meas dc FIND ... AT` card, sent as one `analysis_steps[]` step |
| `output-voltage-tc-post-layout` | yes (issue #510) | translated; in-deck `dc temp` sweep plus a `meas dc FIND ... AT` card, sent as one `analysis_steps[]` step |
| `error-amp-offset-mc` | yes (issue #514) | one `klt sim` `monte_carlo` request per point (`{n, seed, vary: mismatch}`, `.op`, section as the process); see below |
| `monte-carlo-untrimmed` | yes (`--dry-run` previews the requests) | One `klt sim` `monte_carlo` request per point. The default run has 14 points (3 temperatures × 4 configs, the MC-off control, and the second-seed point). `--yield-campaign` has 6 (one `all` point and one negative control per temperature). The netlist uses `.param <coeff>=0` overrides for contributor isolation. |
| `psrr-injector-attribution` | yes (`--dry-run` prints the requests) | variant set, not Monte Carlo: per variant x supply, one `ac` and one `op` request over the 5 x 3 process x temperature cross product, each variant's netlist from `variant_body()` (30 requests for the full run); same shape as `psrr-injector-candidates` |

The four `meas` benches (issue #398) are **translated, and enabled since
2026-11-13** (issue #510): `batch_sim.split_analyses()` turns each `meas` card
into a `klt sim` `spice` measurement, the manifest's expressions read them by
name, and the deck is sent as one `analysis_steps[]` step (klt only lets an
expression read a `meas` result inside a step's own plot). klt reports those
entries as `main.<name>`; `batch_sim.plain_name()` strips the qualifier. They
were held back on 2026-10-21 because the fleet runner's klt (0.7.0) rejected
`analysis_steps` before simulating (`batch_runner_feature_unsupported`, live
single-corner submission of `startup-time-post-layout`, klayout-tools#3516,
closed 2026-11-07). Re-checked on the fleet at enablement time rather than
trusting that date stamp: every probe below reports
`remote.runner_klt_version` **0.9.0** with
`remote.runner_request_features = {required: [analysis_steps,
options.ngspice_init], missing: [], status: supported}`, so the 0.7.0 claim is
stale and the shape runs.

`batch_sim.POST_LAYOUT_BATCH_REFUSALS` is kept as the mechanism (a refused
slug is named with its reason and still admitted by `--dry-run`) but is now
**empty**: add a slug there, and leave it out of
`POST_LAYOUT_BATCH_ENABLED_SLUGS`, when the runner rejects a request shape we
can already build; move it back once the runner accepts the shape AND a live
single-corner run matches that bench's newest local record.

Enabled after one `tt / 27 degC / 3.30 V` corner of each ran on the fleet
through its own runner (`--backend batch`, capacity wait 600 s; ngspice **47**
and open_pdks `f6eeac7`, against local records minted under ngspice 46) and was
compared to the newest local record for that corner:

| bench | fleet probe record | compared with | fleet job | result |
|---|---|---|---|---|
| `startup-time-post-layout` | `20261113-095509-bcacdb6` | `20260923-070906-dbd57a9` | `klt-sim-3481989a0aca` | all 5 measurements equal |
| `startup-ramp-post-layout` | `20261113-094533-bcacdb6` | `20260924-041313-999407b` | `klt-sim-58fceda8faf6` | all 11 measurements equal |
| `line-regulation-post-layout` | `20261113-094825-bcacdb6` | `20260923-075227-dbd4dda` | `klt-sim-e1852616cb6a` | 4 of 7 equal; 3 differ in the 6th-7th significant digit |
| `output-voltage-tc-post-layout` | `20261113-095223-bcacdb6` | `20260923-074724-dbd4dda` | `klt-sim-e55381372ffe` | all 5 measurements equal |

`line-regulation-post-layout`'s three differences are last-printed-digit
rounding, not a model delta: `line_shift_mv` 0.3215409 vs 0.321543
(6.5e-6 relative), `line_reg_pct_per_v` 0.04081122 vs 0.04081149 (6.6e-6),
`line_psrr_db` 66.24616 vs 66.2461 (9.1e-7); `vref_nom`, both sweep
endpoints and `n_supply_points` are identical. The same class of difference
appeared on `startup-ramp` in the pre-layout twin (#493).

Two things these probes deliberately do **not** show. First, each probe record's
own verdict is **FAIL because it is a one-corner subset**
(`--subset-reason "issue #510 single-corner fleet comparison"`), not because the
fleet disagreed -- they are enablement evidence, not reference records, and
re-qualifying these four benches full-matrix is #370 slice C'. Second,
`output-voltage-tc-post-layout`'s corner itself fails (`tc_ppm` 178.6325 above
its limit, `vref_min` 1.167687 below its floor) -- the local record
`20260923-074724-dbd4dda` carries the *same* two failures with byte-identical
values, so that is the bench's standing result, not a tool delta.

One submission was refused with `batch_no_capacity` before these landed (the
fleet was at `BATCH_MAX_VCPU=224`, shared with `ci-spot`; a 600 s capacity-wait
budget was exhausted after 6 launch attempts). It was re-submitted with a
1 800 s capacity wait and passed; nothing was run locally in between, per this
repo's "a failed batch submission is an error, never a local run" rule.

`error-amp-offset-mc --backend batch --dry-run` (issue #398) prints one request
per `MismatchPoint` (3 temperatures, the MC-off control, the second-seed point;
`mc_batch.build_mc_group()`): the point's `.lib` section is the request's
process (`tt_mm` mismatch on, plain `tt` the sigma = 0 control), `monte_carlo`
carries `n` and `seed`, and the runner's `let` vectors are the request's
`measurements[]` (one table, `VECTOR_EXPRS`, feeds both paths). klt runs one
ngspice per sample with an `.options seed=` derived from `monte_carlo.seed`,
which is **not** the stream `setseed N` + `reset` produces, so a batch run
matches the local record in distribution, not sample for sample. A real
`--backend batch` run (issue #514) submits the requests concurrently
(`batch_sim.collect()`), folds each report's `corners[]` (one per draw, ordered
by `monte_carlo.sample_index`) into the same per-sample `VECTORS` list
`parse_samples()` returns locally, and then shares the local path's `rratio`
derivation, `mc_solve_yield` window, `evaluate()` and `render_record()`. A draw
klt returned without every vector is dropped and counted
(`execution.jobs[].samples_dropped`). Each point leaves
`corners/<record_id>/<corner_id>.samples.json` and `.request.json` in place of
the ngspice `.log`. The record gains an `execution` block (job ids, fleet engine
version), and its `tools.ngspice` line names the fleet's ngspice rather than the
dispatch host's. A submit/collect failure, a report whose draw count differs
from the request, a model-library sha256 differing from the pinned one, or
runner skew is an error with no record, no local fallback and nothing written
under `sim/error-amp-offset-mc/`. The report-parsing half
(`mc_batch.samples_from_report()`, `mc_batch.shard_loss()`) is shared with
`monte-carlo-untrimmed`, so a collector defect shows up in one place for both
benches. **No real fleet report for this bench is committed anywhere in this
repo**: the collector's unit tests parse hand-built reports whose shape is taken
from klt's own Monte Carlo report contract, not captured from a live run, so the
shape is unverified against the fleet. The re-qualification run itself (issue
#370) is where that first gets exercised, and it should be a small-N one for
that reason. The request shape *was* checked on the fleet (2026-10-21, runner
klt accepts the shape; `tt_mm` / 27 C, N = 60 of the 300, `klt sim --backend
batch`, 3 shard jobs, 60/60 corners passed, none outside the operating window):
sigma(vos) / sigma(vout) / sigma(dvbe8) / sigma(dvbe1) are 1.03 / 0.99 / 0.92 /
0.91 of record `20260817-130441-aa5324e`, inside the +-9 % standard error of a
60-sample sigma; means agree to within 1-2 standard errors (vout 1.2122 vs
1.2107 V). The MC-off control and second-seed points were not run on the fleet.

`monte-carlo-untrimmed --backend batch --dry-run` (issue #398) is built the same
way (`mc_batch.build_mc_group()`, one table `VECTOR_EXPRS` feeding the local
`let` lines and the request's `measurements[]`). Differences from the offset
runner: the `config` axis (which device family's `sw_mm_*` coefficients are
zeroed) is written into each request's netlist after the circuit body, which is
where it lands in the local deck too because klt emits `.lib <section>` before
`.include <netlist>`; and the testbench's `.save i(v1)` is dropped from the
netlist (the local loop re-issues `save all` after every `reset` for the same
reason). A real `--backend batch` run (issue #437) submits the 14 requests
concurrently (`batch_sim.collect()`), folds each report's `corners[]` (one per
draw, ordered by `monte_carlo.sample_index`) into the same `{vout, vgdrv}` sample
list `parse_samples()` returns locally, and then shares the local path's
`mc_solve_yield` window and `evaluate()`. A draw klt returned without both
values is dropped and counted (`execution.jobs[].samples_dropped`). Each point
leaves `corners/<record_id>/<corner_id>.samples.json` and `.request.json` in
place of the ngspice `.log`; `emit_klt_yield.py` reads the samples file when the
log is absent. The record gains an `execution` block (job ids, fleet engine
version). A submit/collect failure, a report whose draw count differs from the
request, a model-library sha256 differing from the pinned one, or runner skew is
an error with no record and no local fallback.
Checked with `klt sim --backend local` on the generated `tt_mm_all_27c_3.30v`
request cut to N = 20 (2026-10-21, 20/20 passed, none outside the operating
window): mean(vout) 1.2123 V, sigma(vout) 8.28 mV against record
`20260817-121131-d7d85b6`'s 1.2112 V and 7.14 mV (N = 300), i.e. a sigma ratio of
1.16 against a +-16 % standard error at N = 20. klt's per-sample seeds depend
only on `(monte_carlo.seed, sample index)`: the first 20 of a 300-sample
`--dry-run` equal the 20-sample run's, so the runner's first-K-of-N convergence
series still holds. A fleet run was attempted 2026-11-04 (N = 20 smoke, record
`20261104-192509-4193f7c5`, NOT a pass and NOT a yield-campaign input): the
runner version matched (klt 0.8.0), but 174 of 280 shards were lost to fleet
capacity / vCPU-quota errors, so every point returned 4-10 of 20 draws and the
AC (20 draws per point; mean/sigma comparison) is unverified. A rerun on
2026-11-05 (record `20261105-052441-84832cb5`, runner klt 0.9.0 / client `match`,
again NOT a pass and NOT a yield-campaign input) launched 103 of 280 shards;
177 were never launched (`unlaunched_shards`, `resumable: true`), so points
returned fewer than 20 draws and the mean/sigma comparison is again unverified.
The 103 launched jobs all finished `done` with `runner_compatibility: match`.
A third run on 2026-11-05 added `--batch-max-concurrent-jobs 20` (request field
`batch.max_concurrent_jobs`; record `20261105-061037-ef9df345`, again NOT a pass and NOT
a yield-campaign input): 170 of 280 shards were still lost (`lost_shard`,
`unlaunched_shards` 170, `resumable: true`), so points returned 6-10 of 20 draws and the
mean/sigma comparison is still unverified. The throttle did not fix the loss; the
cause is unconfirmed.
`run_mc_untrimmed.py --batch-resume` (batch only) now passes `klt sim --resume`, so a
point reuses `sim/build/monte-carlo-untrimmed/batch/<point>/klt-out/checkpoint.json`
and runs only the shards an earlier attempt left unfinished. That build directory is
gitignored and per worktree. The checkpoints of the three attempts above were not
kept. Resuming needs the same worktree as the interrupted attempt. Without a
checkpoint, `--resume` is a full submit.

The fourth N = 20 smoke run launched at 05:14 UTC on 2026-12-14 with
`--batch-max-concurrent-jobs 1` and returned all 280 draws. The attended session
reported zero lost shards and matching klt 0.10.0 client and runner versions at
all 14 points. The 05:30 UTC `--batch-resume` saved the draws as
`20261214-053054-83424b7a` after artifact writes became available.
[Attended launch report on #444](https://github.com/2AMLogic/sky130-bandgap/issues/444#issuecomment-7688479512)

The saved record has empty job-ID fields at all 14 points and an empty
`execution.worker_environments` table, and stays that way: the 05:30
`--batch-resume` restored every unit from klt's checkpoint, so its reports
carry a `run` block and no `fleet[]` entries, and the record is append-only.
The original launch job IDs were recovered on 2026-12-15 from the fleet's own
launch ledger, read-only. Every launch writes
`_records/<job-id>/start-<stamp>.json` beside the job's `jobs/<job-id>/` prefix
(`BATCH_RECORDS_PREFIX` and `BATCH_JOBS_PREFIX` in 2am's
`infra/aws/batch-fleet.env`), and those objects expire 30 days after the run.
The ledger holds exactly 28 `klt-sim-*` launches that day before the record's
own timestamp, 05:14:33 to 05:16:58 UTC: two 10-sample shard jobs per point, as
the requests' `remote.hosts: 2` asks, staged by the client from 05:14:22 UTC.

| point | shard, samples 0-9 | shard, samples 10-19 |
|---|---|---|
| `tt_mm_all_-40c_3.30v` | `klt-sim-411be6033816` | `klt-sim-f4782bba06fe` |
| `tt_mm_pnp_-40c_3.30v` | `klt-sim-269e133daae4` | `klt-sim-68a33d318cba` |
| `tt_mm_resistor_-40c_3.30v` | `klt-sim-cbc98f09577e` | `klt-sim-1072fb468c95` |
| `tt_mm_mos_-40c_3.30v` | `klt-sim-51819f170f7a` | `klt-sim-1649fcbbb8ce` |
| `tt_mm_all_27c_3.30v` | `klt-sim-74c696e82e6c` | `klt-sim-4f027b8c2d39` |
| `tt_mm_pnp_27c_3.30v` | `klt-sim-462c0e4ffc7e` | `klt-sim-cf3ed03c0fd4` |
| `tt_mm_resistor_27c_3.30v` | `klt-sim-4fbff1a2aed0` | `klt-sim-c542f2183092` |
| `tt_mm_mos_27c_3.30v` | `klt-sim-6f7060609ee2` | `klt-sim-1bf4a18d4796` |
| `tt_mm_all_125c_3.30v` | `klt-sim-2196f5b124b0` | `klt-sim-6cdaec70e6ff` |
| `tt_mm_pnp_125c_3.30v` | `klt-sim-c4e74ccd54ff` | `klt-sim-641ef25f8e7d` |
| `tt_mm_resistor_125c_3.30v` | `klt-sim-93a995723f25` | `klt-sim-93e6edc043f4` |
| `tt_mm_mos_125c_3.30v` | `klt-sim-8a450fc0293d` | `klt-sim-7a7d519ea23b` |
| `tt_27c_3.30v_mm-off` | `klt-sim-c07d9b1d40ec` | `klt-sim-3cde945cff37` |
| `tt_mm_all_27c_3.30v_seed-b` | `klt-sim-c81b8ee50f26` | `klt-sim-3ca8b5f5e389` |

All 28 ended `done` with exit 0 after one launch each, each on its own Spot
`c7i.4xlarge` (05:14:52 to 05:17:37 UTC), and every job's `runner_identity.json`
reads klt 0.10.0 for runner and client alike: the version match the attended
report described. Each job is tied to its point by what the fleet kept. Its
staged `netlist.cir` hashes to the record's `netlist_sha256` for that point.
The `vout` and `vgdrv` of its 10 draws, read from its `report.json` by
`sample_index`, equal the record's stored samples draw for draw (280 of 280).
Its draws' runtimes sum to the record's `corner_runtime_*`. The fleet's copies
expire, so the launch ledger records, status, runner identity, worker
environment, report, request and netlist of all 28 jobs are stored verbatim in
the artifact store under
`manifests/artifacts/monte-carlo-untrimmed-20261214-053054-83424b7a-launch-ledger.manifest.json`.
The launch reports and shard maps on the attended checkout were not readable
from a fleet worker; the ledger made them unnecessary.

At `tt_mm` / all / 27C / 3.30 V, the mean is 1.212271 V and sigma is 8.2768 mV.
The local N = 300 record `20260817-121131-d7d85b6` gives 1.211172 V and
7.1449 mV, a 1.099 mV mean difference and a sigma ratio of 1.158 within the
±16 % standard-error band. The N = 20 figures match the local 2026-10-21 check
above.

The record is graded FAIL and stays FAIL: at -40C only 11 of 20 `mos` draws
reach the operating solution, and 5 of those 11 land in the window (45.5 %),
below the 50 % sanity floor. The `all` point at -40C reaches the operating
solution in 12 of 20 draws, 7 of them in the window. The
[local convergence check](https://github.com/2AMLogic/sky130-bandgap/issues/444#issuecomment-7689453027)
supplies the context: run locally at N = 300, the same -40C `tt_mm` / all
point reaches the operating solution in 226 to 238 draws in three local runs, a
rate at which 12 or fewer of 20 happens about 7 % of the time, and `mos` shares
the seed and most of its failing draws, so the two points are one observation.
That check did not reproduce the fleet's draws (15 of its first 20 converged),
and the platform and ngspice differences (ngspice-46 on a Mac against the
fleet's ngspice-47) are not separated. The count is therefore neither evidence
of a fleet fault nor a cold-start yield figure; it is an open question that only
a larger fleet run answers. This record is smoke-test evidence for the batch
route, never a yield-campaign input, and it changes no ratified limit. The
N >= 300 campaign (#435) should report -40C as two counts, draws reaching the
operating solution and draws landing in the window, and judge its result from
its own record.

`run_mc_untrimmed.py --yield-campaign` (issue #435) runs what a `klt yield`
envelope needs and nothing else: the `all` point at each temperature -- none of
the `pnp` / `resistor` / `mos` isolation points, the MC-off control or the
second-seed point, which would otherwise be drawn at the campaign's full N for a
breakdown the records above already report -- with `--samples-at TEMP=N` sizing
each temperature separately (`--samples` is the default for the rest), and a
**negative control** beside each `all` point (`--negative-control-samples`,
default 300). The control is the same deck, section, supply and seed with one
trailing `.param mismatch_factor=3`: in the pinned PDK every local-mismatch term
of the three families this circuit uses -- PNP, `res_high_po` and its contact
head, the `g5v0d10v5` FETs -- reads
`<sw_mm_*> * mismatch_factor * MC_MM_SWITCH * AGAUSS(...)`, so that one line is
a known-bad variant whose every-device spread is 3x the PDK's (the spread of
devices at 1/9 their area), and no PDK coefficient is copied into this repo.
The control points are ordinary points of the record (`role: negative-control`,
each carrying its `mismatch_factor`), held to the `sample_count`,
`mc_solve_yield` and `sigma_nonzero` checks but not to the 50 % yield floor --
a low yield is what they are for -- and compared with their nominal point by
one `negative_control_degraded[vout,T]` cross-point check each. The record
declares the campaign in `experiment.yield_campaign`; `emit_klt_yield.py`
reads that block back (`klt_yield_common.negative_control_points()`) and emits
each control as its measurement's `negative_control`, refusing a record that
declares a campaign without the control points to match. Whether the drop is
statistically real is `klt yield`'s verdict (`detected` needs the control's
yield lower with an exact confidence interval clear of the nominal's), not the
record's check. The same emission declares each measurement's non-converged
draws as `censored`. Of the `n + censored` draws represented in a measurement,
`n` reached the operating solution. Empirical yield is the fraction of those
`n` draws that landed in the voltage window.

The T1 item 6 campaign is record `20261219-163028-d45bfd82` (2026-12-19, 16:30-17:25 UTC; `--samples 5000
--samples-at=-40=13000 --negative-control-samples 300 --batch-max-concurrent-jobs 3
--batch-capacity-wait-s 1800`, at runner commit `d45bfd82` with a clean tree). Its sizing follows
the superseded envelope's own `required_n` -- 6 281 / 1 593 / 2 391 converged draws at -40 / 27 /
125 C at the pass rates it observed -- with margin for the cold corner's solve rate (about 77 % in
the local records) and for `required_n` growing if the pass rate came out lower. 80 shard jobs
(43 / 17 / 17 for the `all` points at -40 / 27 / 125 C, one per control), every one `done` with
`runner_compatibility: match` (runner klt 0.10.0, client 0.10.7), each on its own `m6i.4xlarge`,
ngspice-47; 0 draws dropped; 23 900 draws totalling 21.1 CPU-hours, the slowest sample
5.5 s. Job ids are in the record's `execution.jobs[].job_ids`; the raw outputs are in the
artifact store under
`manifests/artifacts/monte-carlo-untrimmed-20261219-163028-d45bfd82.manifest.json`.

| T | drawn | reached the operating solution | in the window | yield of those (95 % CI) | 1 σ | `required_n` | `sample_size` |
|---|---|---|---|---|---|---|---|
| -40 | 13 000 | 9 710 (74.7%) | 7 864 | 80.99% [80.19%, 81.76%] | 6.660 mV | 5 915 | sufficient |
| 27 | 5 000 | 5 000 (100.0%) | 4 860 | 97.20% [96.70%, 97.64%] | 7.111 mV | 1 046 | sufficient |
| 125 | 5 000 | 5 000 (100.0%) | 4 596 | 91.92% [91.13%, 92.66%] | 7.394 mV | 2 854 | sufficient |

The negative control landed at 49.00% of 251 at -40 C; 63.67% of 300 at 27 C; 65.67% of 300 at 125 C converged draws (σ 3.33 / 2.94 / 2.93 times the nominal σ at
-40 / 27 / 125 C), `detected` at every temperature: each control's interval ([42.66%, 55.37%]; [57.94%, 69.12%]; [59.99%, 71.03%]) is clear of
its nominal's. The control was not adjusted after seeing a result; this is the first and only
scale it was run at. Read -40 C as two counts, as #444's handoff asked: 9 710 of
13 000 draws reached the operating solution and 7 864 landed in the window. The
other 3 290 are declared `censored` in the envelope and are a startup observation (issue #10:
the core has no startup circuit and the testbench `.nodeset` is a solver hint), not a mismatch one;
at 27 C and 125 C every draw reached the operating solution. The cold control reached the
operating solution in 251 of 300 draws, a higher rate than the nominal point's 74.7% although the
two decks differ only in mismatch scale. That is reported, not interpreted: which branch the
solver settles on is evidently not independent of the device draws, and neither rate is a
startup-yield prediction for silicon. `klt yield` also reports the -40 C set as not consistent
with a normal distribution
(Anderson-Darling), so its parametric yield and Cpk there are indicative only and the empirical
estimate is the figure to read; the envelope carries that warning verbatim. With this envelope T1
item 6 re-grades `met` (`signoff/README.md`), which says the Monte Carlo evidence is sufficiently
sized and detects a degraded design. It is not an accuracy-conformance verdict: the DR-005
qualification is a separate record
(`records/20261219-163028-d45bfd82-dr005-qualification.json`, mean ± 3σ against the
window, minted from this campaign's converged draws by #370 / DR-021 slice H; it
supersedes `records/20260817-121131-d7d85b6-dr005-qualification.json` and reads FAIL
at all three temperatures, with at least 300 converged draws at each), and no ratified
limit moved. The derived diagnosis in
`records/20261219-163028-d45bfd82-dr005-diagnosis-r5.md` (issue #956) finds that the mean's
temperature excursion and the mismatch spread jointly exceed the window.
It records the allowed mean difference for each temperature pair and checks
the installed PDK of every comparison record. The diagnosis reads both
solver nodesets and the campaign amplifier geometry from the saved netlist
snapshots linked by the measured records. Their SHA-256 digests pin those
decks, and the JSON preserves the text of DR-026.

Revision r5 supersedes r4 and records the saved-deck generator commit in
`git_sha` and the input commit in `source_revision`. To replay r5, run this
from the repository root. The detached worktree gives the generator a clean
checkout at the recorded commit and a free output ID.

```sh
replay_dir=$(mktemp -d)
git worktree add --detach "$replay_dir/checkout" b793071912b5e07b785b90cb2726a1f6eda9b0ad
(
  cd "$replay_dir/checkout" &&
  python3 sim/monte-carlo-untrimmed/diagnose_dr005.py 20261219-163028-d45bfd82 \
    --source-revision e3965eac1a1c1da0c0e937f8764351b9f8c464ba \
    --diagnosis-id 20261219-163028-d45bfd82-dr005-diagnosis-r5 \
    --supersedes 20261219-163028-d45bfd82-dr005-diagnosis-r4 \
    --author 'loom-doctor (PR #961)'
)
```

Compare the new JSON's `source`, `analysis`, `determination`, and
`conventions` with the committed r5 record. The replay records a fresh
timestamp.

Use a distinct `--diagnosis-id` and the prior record ID in `--supersedes` for each revision.
The qualification and its FAIL verdict remain in force.

`psrr-injector-attribution --backend batch` (issue #398) is a variant set, not a
Monte Carlo point, so it takes the `psrr-injector-candidates` route
(`batch_sim.build_adhoc_group()`): for each of the 5 variants (`base`,
`core_only`, `ref_open`, `inj_open`, `clamp_open`) and each supply, one `ac`
request (`AC_MEAS`, `dec 10 0.1 1meg`) and one `op` request (the variant's
`OP_ALWAYS` + `op_extra` readouts) over the 5-process x 3-temperature cross
product, with the variant's body from `variant_body()` as the request netlist.
`--dry-run` prints the 30 requests; a real `--backend batch` run is wired to
the same collection and record path as the candidates screen but was **not**
performed on the fleet. Checked with `klt sim --backend local` on the generated
`ff / 125 C / 3.63 V` requests of `base` and `ref_open` (2026-10-21): every one
of the 14 and 13 values matches record `20261002-070506-29da08e` exactly
(`base` `psrr_band_min=24.77854` dB, `v_ng=0.2560454` V; `ref_open`
`psrr_band_min=67.0678` dB, `v_ng=0`).

Single-corner batch results (tt / 27 C / 3.30 V) match
the newest local records exactly: quiescent-current `iq=1.963682e-05`,
`vref=1.193748`, `vgdrv=2.089822`; psrr-dc `psrr_dc=66.81663`,
`psrr_1k=58.74709` (the same below-min FAIL the local record shows),
`psrr_1m=14.0922` (records `20261020-222736-938e35b1` and `20261020-222904-938e35b1`;
both are `FAIL` overall only because a one-point subset cannot satisfy the
corner-sensitivity check). The `startup-stability-post-layout` batch path was
dry-run only: one corner is ~1.8 h of fleet time.

### Batch backend (`--backend batch`, issue #320)

`startup-stability`'s 45-corner matrix is dominated by a 251-point `.dc valpha`
sweep with `gmin` homotopy stepping: measured at roughly 114 s fixed + 25 s per
sweep point on the AWS sweep hosts, i.e. ~1.8 h for one corner and a 17-33 h
serial matrix (issue #320). That must not run on a shared dispatch host, so
the runner can hand the matrix to the Spot batch fleet:

```bash
# on a dispatch host: only the klt client runs locally (xschem netlisting + S3 put/get + polling)
sim/bin/corner-run.py sim/startup-stability --backend batch --supersedes <newest-stock-record-id>
sim/bin/corner-run.py sim/startup-stability --backend batch --dry-run   # print the requests, submit nothing
```

What it does, and what it deliberately does not change:

- **Unchanged**: the xschem netlist, the pinned model library (`sim/pdk.json`),
  the `.param vsup` / `.option wnflag=1` preamble, `sim/spiceinit` (sent as
  `options.ngspice_init`), the exact `dc valpha 0 1 0.004` sweep (251 points,
  never partitioned or shortened), every measurement expression and limit, and
  the spread checks. Verdicts are graded by the same `evaluate_measurements()`
  the local runner uses, not by klt's own pass/fail.
- **Request shape**: one `klt sim` request per supply voltage (3 jobs x 15
  process/temperature corners, submitted concurrently). `klt sim` applies
  `corners.supply_v` with ngspice `alter`, which cannot change the `.param vsup`
  this bench's B-sources multiply into the swept forcing voltage (klayout-tools#2725), so
  `vsup` is pinned in each request's netlist instead. The `let ifsu = ...` /
  `let ssu = ...` intermediates of the local deck are inlined into each
  measurement (klt accepts one analysis plus scalar `expr` measurements); a unit
  test runs both forms through ngspice and requires identical output, and
  another compares klt's own generated deck against `build_deck()` (allowed
  differences: `.lib` quoting, `.temp -40` vs `-40.0`, measurement `let`
  naming/inlining).
- **Records** (`records/`, `corners/`, `netlist-snapshots/`, append-only as
  always) additionally carry an `Execution` block: fleet job ids, klt client
  version, remote ngspice version, instance type/AMI, per-corner remote engine
  time, per-job fleet time, submit-to-collect wall time, and the queue/
  provisioning/transfer overhead (submit-to-collect wall minus the fleet's own
  job time). `corners/<record-id>/` holds each corner's retained deck+log and,
  per supply, the exact `request.json`, `netlist.cir` and `klt-report.json`.
  Per-corner `elapsed_s` is the remote engine wall clock; it is never a
  dispatch-call duration.
- **Worker attestation lives in a table, not on every fleet entry** (issue
  #549). klt attaches a full `worker_environment` block -- the worker's
  ngspice `version_banner`, PDK stamp, engine-build comparison and CPU model,
  about 1.4 kB -- to *every* fleet job of a request, so a sharded request used
  to re-serialize a byte-identical block once per shard (1.4 MB of the records
  then on disk, at 1-2 distinct values per record). Records written from #549
  on keep each distinct block exactly once in
  `execution.worker_environments`, keyed by the sha256 of its canonical JSON,
  with every fleet entry carrying a `worker_environment_ref` to **its own**
  block -- so a shard that genuinely ran a different environment is as visible
  as it ever was, and only identical repeats stop being written. Records
  committed before it keep the inline shape, because `sim/` is append-only;
  **read either shape through
  `batch_sim.fleet_worker_environment(entry, table)`** (one entry) or
  **`batch_sim.execution_worker_environments(execution)`** (a record's distinct
  blocks) rather than reaching for `entry["worker_environment"]`, which is
  present only on the older records. A `*_ref` with no table entry raises
  rather than reading as "no attestation": that would hide lost evidence. The
  `klt-report.json` copies under `corners/<record-id>/` are the fleet's own
  artifacts and always keep klt's inline shape.
- **Failure semantics**: a corner is PASS only if klt reports no error
  diagnostic, no timeout, and every measurement is present and in limits.
  The `timeout` diagnostic (per-corner budget) and the fleet job's own
  timeout are recorded as TIMEOUT; other simulator errors keep their klt
  diagnostic text. **`klt sim` does not return the engine's exit code or a
  killing signal** (klayout-tools#2848), so those fields are `null` for batch
  corners and an external kill reads as a missing measurement, not as
  "SIGKILL". Missing, duplicate or unexpected corners, a remote model library
  whose sha256 differs from the pinned local one, and runner/client klt skew
  all land in the record's `overall_blockers` and force `Overall: FAIL`.
- **No local fallback**: if submission or collection fails, or a fleet job dies
  before simulating anything (e.g. the runner-image klt is older than the
  client), the runner exits 1 with the job ids and writes no record. It never
  runs a corner locally.
- **Prerequisites**: klt with the `batch` backend; the `batch-runner-submit`
  AWS profile; `KLT_BATCH_PROVISION_SCRIPT` pointing at 2am's
  `infra/aws/batch-fleet-provision.sh` (the bucket comes from the fleet config
  beside it). The model library is resolved **on the fleet image**
  (`models.pdk: sky130A`), not shipped with the job, so the runner compares klt's
  reported `models_lib_sha256` against the sha256 of the pinned local
  `libs.tech/combined/sky130.lib.spice` and blocks PASS on any difference.
  The image's klt must be at least the client's (klt enforces exact equality) and
  must support `measurements[].expr`, `options.ngspice_init` and the generated `save all`
  (klayout-tools#2533, #2520, #2521).

**PSRR injector screen (issue #361).** `psrr-dc-with-injector` is enabled for the
same path: its `ac dec 10 0.1 1meg` analysis and AC vector-slice measurements
(`-db(v(vref)[0])`, `minimum(-db(v(vref)[0,40]))`, `real(frequency[40])`,
`length(v(vref))`) are klt `expr` measurements as they stand (no `let` chain to
inline), and `sim/tests/test_psrr_batch.py` compares klt's deck and results to
the local runner on `tt / 27 degC / 3.3 V`. The candidates harness has its own
batch mode, `sim/psrr-injector-candidates/run_psrr_injector_candidates.py
--backend batch` (use it, not the local `--jobs` grid, on a dispatch host):
per variant and supply voltage one `ac` request and one `op` request (klt runs
one analysis per request; the `op` carries the `v_ng`/`i_vdd` readouts the
local deck takes after its AC sweep). The same trust rules apply: a remote
model library that is not the pinned one, runner skew, or a missing/duplicate
corner becomes a failing `batch_integrity[...]` check in the record, and nothing
falls back to a local ngspice. `--jobs` stays the local-mode (single-corner
probe) knob; `--batch-max-jobs` bounds in-flight requests.

**Pre-layout benches (issue #395).** Six more `corner-run.py` benches were
translated and are now all enabled (`batch_sim.BATCH_ENABLED_SLUGS`).

- **`psrr-dc` (`ac dec ...`) and `quiescent-current` (`op`).** Scalar-analysis
  requests exactly like `psrr-dc-with-injector`: one request per supply voltage
  (3 jobs x 15 corners), manifest expressions and limits unchanged. One corner
  (`tt / 27 degC / 3.3 V`) of each was run on the fleet (ngspice 46, jobs
  `klt-sim-df4730742934` and `klt-sim-b49f7ccbde60`, 2026-10-20) and every
  measurement equals the newest local record's value for that corner
  (`20260909-232410-e8e2e46`) exactly.
- **`line-regulation`, `output-voltage-tc`, `startup-ramp`, `startup-time`
  (`batch_sim.STEP_REQUEST_SLUGS`).** Their decks carry `meas dc|tran <name> ...`
  commands that later measurement expressions read by name (`vrefnom`, `vref27`,
  `t_ref_s`, ...). `klt sim` keeps a file-scope `.meas` result out of the `expr`
  namespace of a scalar-`analysis` request (`vector vrefnom is not available`), so
  the adapter sends them as **one `analysis_steps[]` step** (`main`): the `meas`
  commands become limitless `spice` cards, the manifest's measurements stay
  `expr`s (with `let` chains inlined, `vsup` pinned in the netlist), and inside a
  step an `expr` reads the card's result by name. klt reports those entries as
  `main.<name>`; `batch_sim.plain_name()` strips the qualifier, and the deck's own
  `meas` results are kept in `klt-report.json` only. They were held back on
  2026-10-20 because the fleet runner's klt (0.7.0) rejected `analysis_steps`
  (`batch_runner_feature_unsupported`, klayout-tools#3516, closed 2026-11-07, runner
  klt 0.9.0). Enabled 2026-11-11 after one `tt / 27 degC / 3.3 V` corner of each
  ran on the fleet (`--wait-for-capacity` 600 s) and matched the newest local
  record for that corner:

  | bench | fleet record | compared with | fleet job |
  |---|---|---|---|
  | `line-regulation` | `20261111-185145-a0a2ea9b` | `20260817-021208-13476b7` | `klt-sim-6ca6bdbdafad` |
  | `output-voltage-tc` | `20261111-185325-a0a2ea9b` | `20260817-015751-13476b7` | `klt-sim-d03660e4d67d` |
  | `startup-ramp` | `20261111-185459-a0a2ea9b` | `20260923-202758-81803b1` | `klt-sim-8151ef4085b2` |
  | `startup-time` | `20261111-185632-a0a2ea9b` | `20260909-232410-e8e2e46` | `klt-sim-5618defacd3a` |

  Every measurement is equal to the local record's value; the only difference is
  `startup-ramp`'s last printed digit on three values (`t_start_s`, `t_start_f`,
  `t_abs_s`, at most 1e-9 s), i.e. float formatting/rounding. The local records
  were minted under open_pdks `c6d73a3` and the fleet probes ran against `f6eeac7`;
  the values are identical, so this corner shows no model delta. Two of these
  probes carry a FAIL verdict that the local record carries too, so it is not a
  tool delta: `output-voltage-tc` `tc_ppm` 152.95 is outside its limit, and
  `startup-time` settles in the zero state (`vref_final` 0.33 V, `t_start_ms`
  1000). Each probe record's overall verdict is FAIL because it is a one-corner
  subset. A local 45-corner grid is not an alternative on a dispatch host.
- **Not enabled: `error-amp-loop`.** It chains `op`, `ac` and `ac` with `alter`
  commands between them (`BATCH_UNSUPPORTED_REASONS`); no reference record cites
  it, so no multi-step translation was written.

Equivalence is pinned by `sim/tests/test_batch_benches.py`: its `KltVsLocal`
case runs `tt / 27 degC / 3.3 V` of all six benches through
`klt sim --backend local` (the deck writer and measurement harvesting the fleet
runs) and through the local runner's deck, and requires every measurement to be
identical.

**Netlist note.** The dispatch hosts' xschem is 3.4.4, which (unlike the
fleet's pinned 3.4.7) leaves the sky130 symbols' `ad=expr('...@W...')` instance
parameters unevaluated; ngspice then fails every corner with `Undefined
parameter [expr]` (record `20261015-021355-ff69193`, kept as the evidence of
that failed first live run). `corner-run.py` therefore evaluates those
expressions while reading the netlist (`resolve_xschem_expr()`); applied to the
3.4.4 netlist of the current design it reproduces the xschem 3.4.7 netlist of
record `20260909-232410-e8e2e46` exactly (unit-tested), and it is a no-op on a
netlist that is already evaluated.

**Status (2026-10-15): the live 45-corner run is complete.** Record
`20261015-022916-ff69193` (`--backend batch`, ngspice 46 on c7i/m7i.4xlarge
Spot, three jobs `klt-sim-e7b8053c59ba` / `-48ff020e9587` / `-69de630cdc7b`):

- `Overall: PASS`, 45/45, no missing/duplicate/timed-out corners, remote model
  library sha256 equal to the pinned one, both spread checks pass.
- **Cost**: per-corner remote engine time min 126.9 s, median 375.5 s, max
  2907.5 s (the 2.97 V jobs at -40 and 27 degC dominate); sum 34 992 s of
  compute (9.7 core-hours of one worker, versus the projected 17-33 h on a
  shared dispatch host). **End-to-end wall 3032 s (50.5 min)**, set by the
  slowest of the three concurrent jobs (2.97 V: 2994 s job time); queue/
  provisioning/transfer overhead was 38-60 s per job. The dispatch host only ran
  the klt client (xschem netlisting, S3 put/get, polling).
- **Versus `20260909-232410-e8e2e46`** (Darwin arm64, ngspice 46, 5409 s serial,
  median 96 s/corner): same 45/45 PASS. Measurements agree to better than
  1e-3 relative for ten of the twelve measurements (e.g. `vref_dut` 8e-7,
  `isup_dut` 1e-6, `i_off_su` 9e-5). The two exceptions are small absolute
  differences of near-cancelling quantities at one corner, `sf/-40 degC/2.97 V`:
  `dvref` 1.321 mV vs 1.101 mV (limit +/-20 mV) and `i_standing` 73.0 nA vs
  62.6 nA (limit +/-1 uA), i.e. solver-tolerance-level differences between
  platforms (`i_standing` is documented as resolution-limited), far inside the
  limits. Not a transport effect: the deck, netlist and model library are
  identical. Per-corner cost on the fleet is on average ~6x the Darwin host's,
  so this path buys off-loading the shared host, not a simulator speed-up.

---

## `pdk-smoke` — the harness's own testbench

`sim/pdk-smoke/` is not a spec claim. A 1 MΩ resistor biases a diode-connected
sky130 `nfet_g5v0d10v5` (the 5 V I/O device family the 3.3 V supply implies)
and the runner measures `vgs` and the supply current. Both quantities are
strongly process- and temperature-dependent, so this experiment proves four
things at once: the PDK models load, xschem netlists headlessly, ngspice parses
the deck, and the corner/temperature/supply knobs actually reach the
simulator (asserted by the `vgs` spread check, not just eyeballed).

Keep it green: it is the first thing to run when a testbench misbehaves, to
tell "my circuit is wrong" apart from "my harness is broken".
