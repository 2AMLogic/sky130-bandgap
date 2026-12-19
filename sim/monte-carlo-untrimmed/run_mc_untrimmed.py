#!/usr/bin/env python3
"""Monte Carlo mismatch analysis for the untrimmed +/-2% output-accuracy claim (issue #12).

Why this is a bespoke script and not another `experiment.json` +
`sim/bin/corner-run.py` experiment: the corner runner drives exactly one
deterministic deck per PVT point. A yield/sigma claim needs the same deck
resampled N times at a single process point, which is a different axis than
the PVT matrix. `sim/pnp-mismatch/run_pnp_mismatch.py` established that split
in this repo and `sim/error-amp-offset-mc/run_amp_offset_mc.py` followed it;
this script follows both, reusing `sim/bin/corner-run.py`'s PDK resolution,
pin enforcement, xschem netlisting, tool-version and git-provenance helpers by
import rather than re-implementing them.

What makes this experiment different from its two MC siblings: it does NOT
probe internal nodes. It wraps issue #11's own output-voltage measurement
bench (`sim/output-voltage-tc/testbench/tb_vref_tc.sch`) UNCHANGED -- the only
thing measured is `v(vref)`, exactly what #11 measures deterministically per
PVT corner. The contributor breakdown (PNP vs. resistor vs. amp/mirror
mismatch) does not come from probing amplifier-internal nodes (that is
`sim/error-amp-offset-mc`'s job, for issue #9's offset budget); it comes from
running the *same* wrapped bench four times per temperature with different
subsets of the PDK's own per-instance mismatch coefficients zeroed out via a
`.param` override -- see "Isolation mechanism" below.

Usage
-----
    sim/monte-carlo-untrimmed/run_mc_untrimmed.py                 # the full run
    sim/monte-carlo-untrimmed/run_mc_untrimmed.py --samples 20    # quick smoke
    sim/monte-carlo-untrimmed/run_mc_untrimmed.py --dry-run       # print the plan

    # T1 item 6's yield campaign (issue #435): the `all` points only, sized
    # per temperature, each with a seeded negative control
    sim/monte-carlo-untrimmed/run_mc_untrimmed.py --yield-campaign \
        --samples 4000 --samples-at=-40=11000 --samples-at=125=5000

`--yield-campaign` runs what a `klt yield` envelope needs and nothing else:
the spec-relevant `all` point at each temperature, drawn as many times as
`--samples` / `--samples-at TEMP=N` ask, plus a negative-control point per
temperature (`--negative-control-samples`, default 300). The `pnp` /
`resistor` / `mos` isolation points, the MC-off control and the second-seed
point stay with the default run: a campaign sized for `klt yield`'s +/-0.01
confidence half-width would run them at full N for a breakdown they already
record. The control is the same deck with `.param mismatch_factor=3` -- every
device family's mismatch at 3x the PDK sigma -- at the same seed, so
`emit_klt_yield.py` can show the statistics detect a degraded design.

Exit status: 0 every check passed, 2 a record was written but a check failed,
1 harness/setup error (no record written) -- same convention as corner-run.py.
"""

from __future__ import annotations

import argparse
import math
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
SIM_DIR = HERE.parent
REPO_ROOT = SIM_DIR.parent
# Wrapped, NOT copied: issue #11's own testbench, reference-only for this
# issue (see the issue body's "Affected Files"). Never modify this file from
# this script or its record.
SCHEMATIC = SIM_DIR / "output-voltage-tc" / "testbench" / "tb_vref_tc.sch"
BUILD_DIR = SIM_DIR / "build" / "monte-carlo-untrimmed"

sys.path.insert(0, str(SIM_DIR / "bin"))
sys.path.insert(0, str(HERE))
import batch_sim  # noqa: E402
import mc_batch  # noqa: E402
import mc_common  # noqa: E402
import klt_yield_common  # noqa: E402
from klt_yield_common import (  # noqa: E402
    MM_SECTION,
    NEGATIVE_CONTROL_MISMATCH_FACTOR,
    NEGATIVE_CONTROL_ROLE,
    OPERATING_VOUT_V,
    SUPPLY_V,
    TEMPS_C,
    corner_id_for,
    negative_control_corner_id_for,
    negative_control_description,
)
from mc_common import (  # noqa: E402
    MismatchPoint,
    mc_control_block,
    mean,
    mv,
    render_mc_controls,
    seed_stability_checks,
    stdev,
)
from sim_common import (  # noqa: E402
    RATIFIED_VREF_WINDOW_V,
    check_pdk_and_ngspice,
    deck_sections,
    load_corner_run,
    new_record_id,
    pdk_record_fields,
    render_pdk_tools_repo_state,
    render_record_id_experiment,
    setup_record_paths,
    write_corner_log,
)

cr = load_corner_run()

# --------------------------------------------------------------------------
# experiment definition
# --------------------------------------------------------------------------

SLUG = "monte-carlo-untrimmed"
TITLE = (
    "Monte Carlo mismatch sigma and yield against the untrimmed +/-2% output-accuracy "
    "window, with a PNP / resistor / amp-mirror contributor breakdown"
)

# The spec-relevant `all`-config constants (`MM_SECTION`, `TEMPS_C`,
# `SUPPLY_V`, `OPERATING_VOUT_V`) are imported above from `klt_yield_common`,
# which the offline readers (`emit_klt_yield.py`, `qualify_dr005.py`) share
# (issue #811); the control section and the per-family knobs stay here.
OFF_SECTION = "tt"  # nominal process + MC_MM_SWITCH=0 (control: sigma must be 0)
N_SAMPLES = 300  # matches sim/pnp-mismatch and sim/error-amp-offset-mc
N_CONTROL = 30  # the control point is deterministic; N only has to be > 1
SEED_A = 20260803
SEED_B = 20260804  # second seed, for the seed-stability check

#: `--timeout` default for `--backend local`, where one timeout bounds a whole
#: point: the `.control` loop runs all N samples in one ngspice process. The
#: batch default is `mc_batch.MC_BATCH_TIMEOUT_S`, which bounds one sample.
LOCAL_TIMEOUT_S = 3600

# --------------------------------------------------------------------------
# Isolation mechanism: zero out a device family's PDK mismatch coefficient
# --------------------------------------------------------------------------
#
# sky130's MC_MM_SWITCH (see sim/pnp-mismatch/testbench/tb_pnp_mismatch.spice
# for the full mechanism writeup) is a SINGLE global gate: every device family
# that has a mismatch term shares it, set by the `.lib` section name
# (0 in tt/ss/ff/sf/fs, 1 only in `*_mm`). There is no per-family switch, so a
# per-family contributor breakdown needs a different lever: the sigma
# COEFFICIENTS themselves (`sw_mm_*`, declared as `.param` inside
# continuous/models_global.spice, textually pulled in wherever the chosen
# `.lib` section `.include`s that file).
#
# Empirically verified against the pinned PDK (not assumed): a `.param
# sw_mm_<name>=0` line placed AFTER the `.lib ... tt_mm` include in this
# script's own deck DOES override the PDK's declared value for that name --
# ngspice's last-definition-wins for `.param` redefinition within one deck.
# (A same-named override placed BEFORE the `.lib` include, or overriding
# `mismatch_factor` -- the universal per-instance scale used by every
# family -- also works and was used as the validation control: overriding
# `mismatch_factor=0` alone zeroes every family's spread in one shot, exactly
# like the `tt` control section does.) Confirmed per family, on the actual
# `bandgap_core` + `error_amp` hierarchy this script drives (not just a
# two-device toy netlist):
#
#   PNP     (sky130_fd_pr__pnp_05v5_W0p68L0p68 / _W3p40L3p40, XQ1/XQ2):
#           sw_mm_sky130_fd_pr__pnp_05v5_W0p68L0p68_is
#           sw_mm_sky130_fd_pr__pnp_05v5_W0p68L0p68_bf
#           The W3p40L3p40 (PTAT) subcircuit reuses these SAME two names,
#           scaled internally by fixed literals 0.13/0.45 -- confirmed in
#           libs.tech/combined/continuous/models_bjt.spice -- so zeroing the
#           two names above disables mismatch on BOTH PNP devices in the core.
#   Resistor (sky130_fd_pr__res_high_po, XR1/XR2A/XR2B):
#           sw_mm_sky130_fd_pr__res_high_po        (body resistance, dominant)
#           sw_mm_sky130_fd_pr__res_generic_po_head (contact-head resistance)
#           BOTH are needed: res_high_po is a series rhead+rbody model pair,
#           each with its own independent AGAUSS() term (models_resistors.spice).
#           Zeroing only the body term leaves a small nonzero residual from
#           the head term alone -- verified empirically before adopting this
#           two-name list.
#   MOS (amp/mirror) (sky130_fd_pr__nfet_g5v0d10v5 / __pfet_g5v0d10v5 --
#           the error amplifier's input pair, its NMOS/PMOS current mirrors,
#           its Miller device, AND the core's own two PMOS current mirrors
#           XMPOUT/XMPAMP -- every MOS device in this circuit is one of these
#           two families):
#           sw_mm_vth0_sky130_fd_pr__nfet_g5v0d10v5
#           sw_mm_vth0_sky130_fd_pr__pfet_g5v0d10v5
#           (Vth mismatch only -- these two device flavors carry no other
#           `sw_mm_*` term in models_fet.spice, unlike the higher-voltage
#           flavors that also mismatch tox; verified by grep against the
#           pinned PDK, not assumed.)
#
# "all" (no override) is the combined claim: every family's mismatch active
# at once, on independent per-instance draws, which is what the untrimmed
# +/-2% spec line is actually exposed to in silicon.

PNP_COEFFS = (
    "sw_mm_sky130_fd_pr__pnp_05v5_W0p68L0p68_is",
    "sw_mm_sky130_fd_pr__pnp_05v5_W0p68L0p68_bf",
)
RESISTOR_COEFFS = (
    "sw_mm_sky130_fd_pr__res_high_po",
    "sw_mm_sky130_fd_pr__res_generic_po_head",
)
MOS_COEFFS = (
    "sw_mm_vth0_sky130_fd_pr__nfet_g5v0d10v5",
    "sw_mm_vth0_sky130_fd_pr__pfet_g5v0d10v5",
)

CONFIGS: dict[str, tuple[str, ...]] = {
    "all": (),  # nothing zeroed -- every family's mismatch active (the spec claim)
    "pnp": RESISTOR_COEFFS + MOS_COEFFS,  # zero resistor + MOS -> isolates PNP
    "resistor": PNP_COEFFS + MOS_COEFFS,  # zero PNP + MOS -> isolates the resistor network
    "mos": PNP_COEFFS + RESISTOR_COEFFS,  # zero PNP + resistor -> isolates amp/mirror MOS
}
CONFIG_LABELS = {
    "all": "all families (the spec claim)",
    "pnp": "PNP array only (Q1 CTAT + Q2 PTAT)",
    "resistor": "PTAT/output resistor network only (R1, R2A, R2B)",
    "mos": "amp/mirror MOS only (error_amp diff pair + mirrors + XMPOUT/XMPAMP)",
}

# The ratified spec's untrimmed output-accuracy window (README.md "Target
# specification (ratified -- see DR-005, issue #1)"; same +/-2% window
# sim/output-voltage-tc uses) is imported above as RATIFIED_VREF_WINDOW_V --
# see the CLAIM string below.
VOUT_NOMINAL_V = 1.20

# The operating window that decides which draws count (`OPERATING_VOUT_V`,
# its rationale included) is `klt_yield_common`'s; this is the floor on the
# converged fraction a point must clear.
MIN_SOLVE_YIELD = 0.5

# --- check tolerances ---
DECOMPOSITION_BAND = (0.75, 1.35)  # sigma(all) / RSS(pnp, resistor, mos)
ISOLATION_SLACK = 1.15  # an isolated-family sigma must not exceed sigma(all) * this
SEED_SIGMA_TOL = 0.25
CONVERGENCE_CHECKPOINTS = (5, 10, 15, 20)
CONVERGENCE_TOL = 0.20  # max relative change between the last two checkpoints

# Per-sample vectors and the ngspice expression each is. One table feeds both the
# local `.control` loop (`let name = expr`) and the batch request's
# `measurements[]`, so the two paths cannot measure different things.
VECTOR_EXPRS = (
    ("vout", "v(vref)"),
    ("vgdrv", "v(gdrv)"),
)
VECTORS = tuple(name for name, _ in VECTOR_EXPRS)


@dataclass(frozen=True)
class Point(MismatchPoint):
    """`MismatchPoint` (issue #194) plus the `config` sweep axis
    (`"all"|"pnp"|"resistor"|"mos"`) unique to this experiment -- the other
    two mismatch-Monte-Carlo scripts don't have this axis, so it's kept as a
    local subclass field rather than added to the shared base."""

    config: str = ""
    #: The PDK's own per-instance mismatch scale (`mismatch_factor`, declared
    #: 1 by every `.lib` section). 1.0 leaves the deck as the PDK declares it;
    #: a yield campaign's negative-control points carry the known-bad scale.
    mismatch_factor: float = 1.0


def build_points(samples: int) -> list[Point]:
    control_n = min(N_CONTROL, samples)
    points: list[Point] = []
    for t in TEMPS_C:
        for config in ("all", "pnp", "resistor", "mos"):
            points.append(
                Point(
                    corner_id=f"{MM_SECTION}_{config}_{t:g}c_{SUPPLY_V:.2f}v",
                    section=MM_SECTION,
                    config=config,
                    temp_c=t,
                    seed=SEED_A,
                    samples=samples,
                    role="mismatch",
                    purpose=(
                        f"local-mismatch distribution, {CONFIG_LABELS[config]}, at the "
                        "nominal process point"
                    ),
                )
            )
    points.append(
        Point(
            corner_id=f"{OFF_SECTION}_27c_{SUPPLY_V:.2f}v_mm-off",
            section=OFF_SECTION,
            config="all",
            temp_c=27.0,
            seed=SEED_A,
            samples=control_n,
            role="control",
            purpose=(
                "control: identical deck on the plain `tt` section (MC_MM_SWITCH=0), no "
                "coefficient overrides; every sigma must come back exactly 0, which is what "
                "proves the spread above is the mismatch switch and not solver noise or a "
                "re-randomised bias point"
            ),
        )
    )
    points.append(
        Point(
            corner_id=f"{MM_SECTION}_all_27c_{SUPPLY_V:.2f}v_seed-b",
            section=MM_SECTION,
            config="all",
            temp_c=27.0,
            seed=SEED_B,
            samples=samples,
            role="seed-check",
            purpose=(
                "seed-stability: same point (all families), different setseed -- the "
                "samples must change while sigma must not, i.e. the reported spread is a "
                "property of the model, not of one lucky draw"
            ),
        )
    )
    return points


def build_campaign_points(samples_by_temp: dict[float, int], control_samples: int) -> list[Point]:
    """The `--yield-campaign` point list (issue #435): the spec-relevant `all`
    point at each temperature, then a negative-control point beside each.

    Same corner ids, section, supply and seed as `build_points()`'s `all`
    points, so every reader of this bench (`emit_klt_yield.py`,
    `qualify_dr005.py`) resolves a campaign record's nominal draws exactly as
    it resolves a default record's. `samples_by_temp` maps each temperature of
    `TEMPS_C` to that point's draw count; the control points all draw
    `control_samples`."""
    points: list[Point] = []
    for t in TEMPS_C:
        points.append(
            Point(
                corner_id=corner_id_for(t),
                section=MM_SECTION,
                config="all",
                temp_c=t,
                seed=SEED_A,
                samples=samples_by_temp[t],
                role="mismatch",
                purpose=(
                    "local-mismatch distribution, all families (the spec claim), at the "
                    "nominal process point"
                ),
                mismatch_factor=1.0,
            )
        )
    for t in TEMPS_C:
        points.append(
            Point(
                corner_id=negative_control_corner_id_for(t),
                section=MM_SECTION,
                config="all",
                temp_c=t,
                seed=SEED_A,
                samples=control_samples,
                role=NEGATIVE_CONTROL_ROLE,
                purpose=(
                    "negative control for the `klt yield` envelope: "
                    + negative_control_description()
                    + ". Its yield must fall below the nominal point's, or the statistics "
                    "cannot tell a degraded design from this one"
                ),
                mismatch_factor=NEGATIVE_CONTROL_MISMATCH_FACTOR,
            )
        )
    return points


# --------------------------------------------------------------------------
# deck generation and ngspice
# --------------------------------------------------------------------------


def control_block(point: Point) -> str:
    prints = " ".join(VECTORS)
    loop_body = [
        "  reset",
        # tb_vref_tc.sch carries `.save i(v1)`, which restricts the
        # saved-vector list; `reset` reloads the circuit from that
        # netlist text, so the restriction comes back on every
        # iteration. `save all` must therefore be re-issued INSIDE the
        # loop, after `reset` and before `op` -- issuing it once before
        # the loop is not enough (empirically verified: without this,
        # every `op` after the first `reset` reports `v(vref)` as an
        # unavailable vector).
        "  save all",
        "  op",
    ] + [f"  let {name} = {expr}" for name, expr in VECTOR_EXPRS]
    return mc_control_block(point, loop_body, prints)


def deck_param_overrides(point: Point) -> list[str]:
    """The `.param` lines that must land AFTER the PDK's own declarations for
    `point`: its `config`'s zeroed mismatch coefficients, then the negative
    control's mismatch scale. Both decks place them last, where ngspice's
    last-definition-wins makes each an override of the `.lib` section's value."""
    lines = [f".param {name}=0" for name in CONFIGS[point.config]]
    if point.mismatch_factor != 1.0:
        lines.append(f".param mismatch_factor={point.mismatch_factor:g}")
    return lines


def build_deck(pdk, point: Point, body: list[str]) -> str:
    head = [
        f"* {SLUG} Monte Carlo deck (config={point.config}) -- generated by "
        f"sim/{SLUG}/run_mc_untrimmed.py, do not edit",
        f"* point: {point.corner_id}",
        ".option wnflag=1",
        f".temp {point.temp_c:g}",
        f".param vsup={SUPPLY_V}",
        f'.lib "{pdk.lib_file}" {point.section}',
    ]
    return "\n".join(head + deck_param_overrides(point) + body) + "\n" + control_block(point)


# --------------------------------------------------------------------------
# batch requests (issue #398)
# --------------------------------------------------------------------------


def batch_netlist(point: Point, body: list[str]) -> str:
    """The circuit-body file one request `.include`s: the preamble `build_deck()`
    puts before `.lib` (minus `.temp`, which klt writes per corner), the xschem
    body, and the point's coefficient overrides. klt writes `.lib <section>`
    before the `.include`, so the `.param <coeff>=0` lines land after the PDK's
    own declarations exactly as in the local deck.

    `.save` cards are dropped: the testbench's `.save i(v1)` would restrict the
    saved vectors so `v(vref)` is unavailable to the measurement, which is what
    the local loop's `save all` after each `reset` works around."""
    head = [
        f"* {SLUG} batch netlist (config={point.config}) -- generated by "
        f"sim/{SLUG}/run_mc_untrimmed.py, do not edit",
        ".option wnflag=1",
        f".param vsup={SUPPLY_V}",
    ]
    kept = [ln for ln in body if not ln.lstrip().lower().startswith(".save")]
    return "\n".join(head + kept + deck_param_overrides(point) + [""])


def build_batch_groups(pin, body, points, spiceinit_text, out_dir, args) -> list:
    """One `klt sim` request per `Point`; the shared contract (request layout,
    seed handling, the #528 timeout refusal) is
    `mc_batch.build_mc_batch_groups`. The `config` axis rides in the netlist
    as `.param` overrides, so the netlist is built per point."""
    try:
        return mc_batch.build_mc_batch_groups(
            pin, SUPPLY_V, points, spiceinit_text, out_dir, args,
            netlist_for=lambda p: batch_netlist(p, body),
            measurements=[{"name": n, "expr": e} for n, e in VECTOR_EXPRS],
        )
    except batch_sim.BatchError as exc:
        raise cr.HarnessError(str(exc)) from exc


def write_log(corners_dir, point, pdk, record_id, stamp, deck, raw, rc, timed_out) -> Path:
    header = [
        f"# point: {point.corner_id}",
        f"# record: {record_id}",
        f"# role: {point.role} -- {point.purpose}",
        f"# config={point.config} section={point.section} temp={point.temp_c:g}C "
        f"supply={SUPPLY_V:.2f}V seed={point.seed} samples={point.samples} "
        f"mismatch_factor={point.mismatch_factor:g}",
    ]
    return write_corner_log(
        corners_dir, point.corner_id, header, deck_sections(deck), pdk, rc, timed_out, stamp, raw
    )


def convergence_sequence_note(execution: dict | None) -> str:
    """Why the running-sigma rows are a convergence trend, not re-simulations.

    Locally one `setseed` stream is drawn sequentially, so the first K of N
    draws *are* a standalone K-sample run. On the batch path klt runs one
    ngspice per sample with its own derived seed; `mc_batch.samples_from_report()`
    restores the draw order from `monte_carlo.sample_index`, so the rows are
    still prefixes of one fixed sequence -- but this repo has not established
    that a standalone K-sample request reproduces the first K draws of an
    N-sample one, so the batch wording claims only the part that is verified
    (issue #523)."""
    if mc_batch.is_batch(execution):
        return (
            "klt runs one ngspice per sample with its own derived seed and "
            "`monte_carlo.sample_index` fixes the draw order, so each row is a prefix of "
            "the one draw sequence this run returned — a real convergence trend over "
            "that sequence, not a re-simulation at each row; unlike a local run, a "
            "standalone K-sample request is not known to reproduce these same first K draws"
        )
    return (
        "ngspice draws sequentially per `setseed`, so the first K samples of the full run "
        "are identical to what a standalone K-sample run would produce — this is a real "
        "convergence trend, not a re-simulation at each row"
    )


def check_batch_only_flags(args) -> None:
    """`--batch-resume` means nothing to a local run: refuse rather than ignore it."""
    if getattr(args, "batch_resume", False) and args.backend != "batch":
        raise cr.HarnessError("--batch-resume requires --backend batch")


def collect_batch(pin, pdk, body, points, args, corners_dir) -> tuple[dict[str, list], dict]:
    """Submit one request per point and fold the reports into
    `{corner_id: parsed samples}` plus the record's `execution` block.

    The collection itself is `mc_batch.collect_mc_batch()`, shared with
    `sim/error-amp-offset-mc` so one defect in reading a klt Monte Carlo report
    -- or in deciding a batch is untrustworthy -- cannot behave differently
    between the two benches (issues #514, #522). This bench's extra per-point
    sidecar field is `config`, the mismatch-coefficient axis. Any submit/collect
    failure, wrong sample count, model-library mismatch or runner skew is a
    `HarnessError`: no record, and never a local fallback."""
    groups = build_batch_groups(
        pin, body, points, (SIM_DIR / "spiceinit").read_text(), BUILD_DIR / "batch", args
    )
    try:
        return mc_batch.collect_mc_batch(
            groups, points, batch_sim.sha256_file(pdk.lib_file), VECTORS, corners_dir,
            extra_fields=lambda p: {"config": p.config, "mismatch_factor": p.mismatch_factor},
        )
    except batch_sim.BatchError as exc:
        raise cr.HarnessError(str(exc)) from exc


# --------------------------------------------------------------------------
# per-point evaluation
# --------------------------------------------------------------------------


def spec_yield(values: list[float]) -> float:
    lo, hi = RATIFIED_VREF_WINDOW_V
    return sum(1 for v in values if lo <= v <= hi) / len(values)


def convergence_series(values: list[float]) -> list[dict]:
    """Running sigma at increasing sample-count checkpoints, same seed stream.

    ngspice draws sequentially from one PRNG stream per `setseed`; the first
    K samples of an N-sample run (K < N) are identical to a standalone K-run
    with the same seed, so this is a real converging estimate, not a
    re-simulation at each checkpoint.

    On the batch path `values` is the same fixed sequence, ordered by klt's
    `monte_carlo.sample_index`, so the rows are still prefixes of one run --
    but each sample has its own klt-derived seed, so the standalone-K-run
    equivalence above is a local-only property. `convergence_sequence_note()`
    is what the record says about each case (issue #523).
    """
    out = []
    for k in CONVERGENCE_CHECKPOINTS:
        if k > len(values):
            continue
        prefix = values[:k]
        out.append({"n": k, "sigma": stdev(prefix), "mean": mean(prefix)})
    return out


def evaluate(point: Point, samples: list[dict[str, float]], excluded: list[dict[str, float]]) -> dict:
    total = len(samples) + len(excluded)
    vout_vals = [s["vout"] for s in samples]
    stats = {
        "vout": {
            "n": len(vout_vals),
            "mean": mean(vout_vals),
            "sigma": stdev(vout_vals),
            "min": min(vout_vals),
            "max": max(vout_vals),
        }
    }
    checks: list[dict] = []

    def add(name: str, ok: bool, detail: str) -> None:
        checks.append({"name": name, "pass": bool(ok), "detail": detail})

    add("sample_count", total == point.samples, f"parsed {total} samples, expected {point.samples}")

    yield_frac = len(samples) / total if total else 0.0
    add(
        "mc_solve_yield",
        yield_frac >= MIN_SOLVE_YIELD,
        f"{len(samples)}/{total} draws converged to the operating solution (VOUT in "
        f"{OPERATING_VOUT_V[0]}..{OPERATING_VOUT_V[1]} V); {len(excluded)} landed on the "
        f"core's other stable branch and are excluded from sigma/yield below. This is a "
        f"STARTUP observation (issue #10 -- the core has no startup circuit), not a "
        f"mismatch one, and is also sensitive to the testbench `.nodeset`; not a "
        f"startup-yield prediction for silicon."
        + (
            ""
            if not excluded
            else " Excluded VOUT values: "
            + ", ".join(f"{s['vout']:.4f} V" for s in excluded[:8])
            + (" ..." if len(excluded) > 8 else "")
        ),
    )

    if point.role == "control":
        add(
            "sigma_zero[vout]",
            stats["vout"]["sigma"] == 0.0,
            f"sigma = {stats['vout']['sigma']:.6g} V with MC_MM_SWITCH=0 and no coefficient "
            f"overrides (must be exactly 0)",
        )
        spec_y = spec_yield(vout_vals) if vout_vals else float("nan")
        return _wrap(point, samples, excluded, stats, checks, spec_y, total)

    add(
        "sigma_nonzero[vout]",
        stats["vout"]["sigma"] > 0.0,
        f"sigma = {stats['vout']['sigma'] * 1e3:.4f} mV (a zero here means the mismatch "
        f"switch, or this config's coefficient set, never reached the models)",
    )

    spec_y = spec_yield(vout_vals)
    if point.role == NEGATIVE_CONTROL_ROLE:
        # No `yield_ge_50pct` floor on a control: a low yield is what it is
        # for. Whether it is low enough to be told apart from the nominal
        # point is `negative_control_degraded[...]` below, and `klt yield`'s
        # own `negative_control.verdict` in the envelope.
        return _wrap(point, samples, excluded, stats, checks, spec_y, total)

    add(
        "yield_ge_50pct",
        spec_y >= 0.5,
        f"{spec_y:.1%} of converged draws land inside the +/-2% window "
        f"[{RATIFIED_VREF_WINDOW_V[0]}, {RATIFIED_VREF_WINDOW_V[1]}] V (sanity floor only -- the yield number "
        f"itself is the deliverable, not a pass/fail spec claim; see the Result section)",
    )

    result = _wrap(point, samples, excluded, stats, checks, spec_y, total)
    if point.config == "all" and abs(point.temp_c - 27.0) < 1e-9 and point.role == "mismatch":
        result["convergence"] = convergence_series(vout_vals)
    return result


def _wrap(point, samples, excluded, stats, checks, spec_y, total) -> dict:
    return {
        "corner_id": point.corner_id,
        "role": point.role,
        "config": point.config,
        "mismatch_factor": point.mismatch_factor,
        "purpose": point.purpose,
        "section": point.section,
        "temperature_c": point.temp_c,
        "supply_v": SUPPLY_V,
        "seed": point.seed,
        "requested_samples": point.samples,
        "parsed_samples": total,
        "converged_samples": len(samples),
        "excluded_samples": len(excluded),
        "excluded_vout_v": [s["vout"] for s in excluded],
        "stats": stats,
        "spec_yield": spec_y,
        "checks": checks,
        "pass": all(c["pass"] for c in checks),
    }


def decomposition_checks(results: dict[str, dict]) -> list[dict]:
    out = []
    for t in TEMPS_C:
        by_config = {
            cfg: results.get(f"{MM_SECTION}_{cfg}_{t:g}c_{SUPPLY_V:.2f}v") for cfg in CONFIGS
        }
        if any(v is None for v in by_config.values()):
            continue
        total_sigma = by_config["all"]["stats"]["vout"]["sigma"]
        parts = {cfg: by_config[cfg]["stats"]["vout"]["sigma"] for cfg in ("pnp", "resistor", "mos")}
        rss = math.sqrt(sum(v * v for v in parts.values()))
        ratio = total_sigma / rss if rss else float("inf")
        out.append(
            {
                "name": f"decomposition_closure[{t:g}C]",
                "pass": DECOMPOSITION_BAND[0] <= ratio <= DECOMPOSITION_BAND[1],
                "detail": (
                    f"sigma(all)={total_sigma * 1e3:.4f} mV vs RSS(pnp={parts['pnp'] * 1e3:.4f}, "
                    f"resistor={parts['resistor'] * 1e3:.4f}, mos={parts['mos'] * 1e3:.4f})="
                    f"{rss * 1e3:.4f} mV (ratio {ratio:.3f}, band {DECOMPOSITION_BAND[0]}-"
                    f"{DECOMPOSITION_BAND[1]}); the three families' mismatch draws are "
                    f"statistically independent (different device parameters, different "
                    f"AGAUSS() terms), so the total is expected to reproduce the "
                    f"root-sum-square of the isolated parts"
                ),
            }
        )
        for cfg in ("pnp", "resistor", "mos"):
            iso = parts[cfg]
            out.append(
                {
                    "name": f"isolation_bounded[{cfg},{t:g}C]",
                    "pass": iso <= total_sigma * ISOLATION_SLACK,
                    "detail": (
                        f"sigma({cfg})={iso * 1e3:.4f} mV must not exceed "
                        f"sigma(all)={total_sigma * 1e3:.4f} mV by more than "
                        f"{ISOLATION_SLACK:.0%} -- catches a coefficient-override that "
                        f"silently failed to isolate anything (i.e. still reads the full "
                        f"combined spread)"
                    ),
                }
            )
    return out


def seed_stability(results: dict[str, dict]) -> list[dict]:
    a = results.get(f"{MM_SECTION}_all_27c_{SUPPLY_V:.2f}v")
    b = results.get(f"{MM_SECTION}_all_27c_{SUPPLY_V:.2f}v_seed-b")
    if not a or not b:
        return []
    return seed_stability_checks(
        a,
        b,
        "vout",
        SEED_A,
        SEED_B,
        SEED_SIGMA_TOL,
        sample_field="max",
        sample_label="VOUT",
        sample_unit="V",
        sample_scale=1.0,
        sample_precision=6,
    )


def negative_control_checks(results: dict[str, dict]) -> list[dict]:
    """One `negative_control_degraded[vout,T]` check per temperature a yield
    campaign's control shares with a nominal `all` point (issue #435).

    The control is the nominal deck with its mismatch scaled by
    `NEGATIVE_CONTROL_MISMATCH_FACTOR`, at the same seed, so its spread should
    scale with it and its in-window yield should fall. The pass condition is
    the yield ordering only -- a control that is not even lower is a defect
    that did not reach the models; whether the drop is statistically
    distinguishable from sampling noise is left to `klt yield`, whose exact
    interval test is the graded verdict. The spread ratio is reported beside
    it as evidence that the scale took, not graded: at a few hundred draws
    sigma's own standard error is several percent."""
    out = []
    for t in TEMPS_C:
        nominal = results.get(corner_id_for(t))
        control = results.get(negative_control_corner_id_for(t))
        if not nominal or not control:
            continue
        nominal_yield, control_yield = nominal["spec_yield"], control["spec_yield"]
        nominal_sigma = nominal["stats"]["vout"]["sigma"]
        control_sigma = control["stats"]["vout"]["sigma"]
        ratio = control_sigma / nominal_sigma if nominal_sigma else float("nan")
        out.append(
            {
                "name": f"negative_control_degraded[vout,{t:g}C]",
                "pass": control_yield < nominal_yield,
                "detail": (
                    f"with every device family's mismatch at "
                    f"{NEGATIVE_CONTROL_MISMATCH_FACTOR:g}x the PDK sigma "
                    f"(`.param mismatch_factor={NEGATIVE_CONTROL_MISMATCH_FACTOR:g}`, same seed), "
                    f"{control_yield:.2%} of {control['converged_samples']} converged draws land "
                    f"in the window against the nominal point's {nominal_yield:.2%} of "
                    f"{nominal['converged_samples']}; the control must fall below the nominal. "
                    f"sigma {control_sigma * 1e3:.4f} mV vs {nominal_sigma * 1e3:.4f} mV "
                    f"(ratio {ratio:.3f}; the scale took if it reads near "
                    f"{NEGATIVE_CONTROL_MISMATCH_FACTOR:g}). Whether the drop is "
                    "distinguishable from sampling noise is `klt yield`'s "
                    "`negative_control.verdict` on the envelope, not this check."
                ),
            }
        )
    return out


def convergence_sequence_clause(execution: dict | None, n: int, k: int) -> str:
    """The parenthetical inside the `sample_count_sufficient` check detail.

    Same split as `convergence_sequence_note()`: "the first K draws are a
    standalone K-sample run" is a local `setseed`-stream property, so a batch
    record must not assert it (issue #523)."""
    if mc_batch.is_batch(execution):
        return ("one klt monte_carlo draw sequence, ordered by sample_index; the "
                f"N={k} row is a prefix of the same N={n} sequence, not a re-run")
    return (f"same seed stream, the {n}-sample run's first {k} draws are identical "
            f"to a standalone {k}-sample run")


def convergence_change_clause(prev: dict, rel: float) -> str:
    """Describe the running-sigma change between two checkpoints.

    A zero reference sigma makes the relative change undefined (`rel` is `inf`),
    so the comparison fails without asserting a measured percentage change."""
    if not prev["sigma"]:
        return ("relative change undefined (the reference checkpoint's sigma is "
                "zero, so a percentage comparison is not possible)")
    return f"relative change {rel:.1%}"


def convergence_check(all_point_27c: dict | None, execution: dict | None = None) -> list[dict]:
    if not all_point_27c or "convergence" not in all_point_27c:
        return []
    series = all_point_27c["convergence"]
    if len(series) < 2:
        return []
    last, prev = series[-1], series[-2]
    rel = abs(last["sigma"] / prev["sigma"] - 1.0) if prev["sigma"] else float("inf")
    return [
        {
            "name": "sample_count_sufficient",
            "pass": rel <= CONVERGENCE_TOL,
            "detail": (
                f"running sigma(VOUT) at N={prev['n']} vs N={last['n']} "
                f"({convergence_sequence_clause(execution, last['n'], prev['n'])}): "
                f"{prev['sigma'] * 1e3:.4f} mV -> "
                f"{last['sigma'] * 1e3:.4f} mV, {convergence_change_clause(prev, rel)} "
                f"(tolerance {CONVERGENCE_TOL:.0%}). Full checkpoint series: "
                + ", ".join(f"N={p['n']}: {p['sigma'] * 1e3:.4f} mV" for p in series)
            ),
        }
    ]


# --------------------------------------------------------------------------
# record rendering
# --------------------------------------------------------------------------

CLAIM = (
    "README.md 'Target specification (ratified -- see DR-005, issue #1)' row 'Output "
    "reference' (1.20 V +/-2% untrimmed, 3sigma mismatch MC N>=300 + process corners, "
    "-40...125 degC) -- but read as a MISMATCH claim, not the corner-matrix claim issue #11 "
    "already substantiates. Process-corner sims move every device the same direction "
    "together; the untrimmed spread that actually determines whether a real part lands "
    "inside +/-2% is set by how far a real PNP, resistor, or MOS device drifts from its "
    "neighbor, i.e. LOCAL MISMATCH, which only Monte Carlo over sky130's mismatch models "
    "can quantify. Wraps issue #11's own output-voltage bench "
    "(sim/output-voltage-tc/testbench/tb_vref_tc.sch, unmodified) rather than re-deriving "
    "the v(vref) extraction. Feeds issue #13 (does the design need a trim network, and what "
    "range) and issue #15 (layout matching priority, from the contributor breakdown)."
)


def klt_yield_links(record_id: str) -> list[tuple[str, str]]:
    """Extra `- **Links**:` rows for this record's `klt yield` envelope, bound
    to the runner's own `HERE` / `REPO_ROOT` (see `klt_yield_common.klt_yield_links`)."""
    return klt_yield_common.klt_yield_links(HERE / "records", record_id, REPO_ROOT)


def render_klt_yield_section(record_id: str) -> list[str]:
    """`## klt yield envelope` section for this record's `records/`, bound to
    the runner's own `HERE` (see `klt_yield_common.render_klt_yield_section`)."""
    return klt_yield_common.render_klt_yield_section(HERE / "records", record_id)


def campaign_of(r: dict) -> dict | None:
    """A yield-campaign record's own `experiment.yield_campaign` block, or
    `None` for a default (contributor-breakdown) record. Every campaign-only
    branch of `render_record()` keys off this, so a record written before the
    mode existed re-renders exactly as it was written."""
    return (r.get("experiment") or {}).get("yield_campaign") or None


def render_contributor_section(mm_points: list[dict], by_temp: dict[float, dict[str, dict]]) -> list[str]:
    """The `## Contributor breakdown` section of a default record: the three
    isolated-family sigmas against their root-sum-square and σ(`all`)."""
    L: list[str] = []
    add = L.append
    add("## Contributor breakdown (PNP vs. resistor vs. amp/mirror mismatch)")
    add("")
    add("| T (°C) | PNP array 1 σ (mV) | resistor network 1 σ (mV) | amp/mirror MOS 1 σ (mV) | RSS of the three (mV) | measured σ(all) (mV) | closure ratio |")
    add("|---|---|---|---|---|---|---|")
    for t in TEMPS_C:
        cfgs = by_temp.get(t, {})
        if not all(c in cfgs for c in ("all", "pnp", "resistor", "mos")):
            continue
        s_pnp = cfgs["pnp"]["stats"]["vout"]["sigma"]
        s_res = cfgs["resistor"]["stats"]["vout"]["sigma"]
        s_mos = cfgs["mos"]["stats"]["vout"]["sigma"]
        s_all = cfgs["all"]["stats"]["vout"]["sigma"]
        rss = math.sqrt(s_pnp**2 + s_res**2 + s_mos**2)
        add(
            f"| {t:g} | {mv(s_pnp)} | {mv(s_res)} | {mv(s_mos)} | {mv(rss)} | {mv(s_all)} | "
            f"{s_all / rss if rss else float('nan'):.3f} |"
        )
    add("")
    dominant_note = ""
    all27 = by_temp.get(27.0, {})
    if all(c in all27 for c in ("all", "pnp", "resistor", "mos")):
        sigmas = {
            "PNP array": all27["pnp"]["stats"]["vout"]["sigma"],
            "resistor network": all27["resistor"]["stats"]["vout"]["sigma"],
            "amp/mirror MOS": all27["mos"]["stats"]["vout"]["sigma"],
        }
        total_sigma_27c = all27["all"]["stats"]["vout"]["sigma"]
        dominant = max(sigmas, key=lambda k: sigmas[k])
        dominant_note = (
            f"At 27 °C the dominant term is **{dominant}** "
            f"({mv(sigmas[dominant])} mV of {mv(total_sigma_27c)} mV measured σ(all)) — "
            f"this is the term issue #15's layout matching priority and issue #13's "
            f"trim-range scoping should target first."
        )
    add(dominant_note)
    add("")
    return L


def render_negative_control_section(
    campaign: dict, ctl_points: list[dict], by_temp: dict[float, dict[str, dict]]
) -> list[str]:
    """A yield campaign's counterpart of the contributor section: what the
    negative control did at each temperature, from this record's own points.

    `klt yield`'s verdict on the control is not this section's to state: it
    is computed from the envelope, so it is rendered by
    `render_klt_yield_section()` once `emit_klt_yield.py` has minted one."""
    control = campaign["negative_control"]
    scale = control["mismatch_factor"]
    L: list[str] = []
    add = L.append
    add("## Negative control (the seeded known-bad variant `klt yield` grades)")
    add("")
    add(
        "A yield statistic that has never been shown to detect a bad design is not "
        "evidence. Each `all` point therefore has a control drawn by this same run: "
        + control["description"]
        + f", at N = {control['samples']}. `emit_klt_yield.py` declares those draws beside "
        "the nominal samples of the same temperature, and `klt yield` reads `detected` "
        "only when the control's yield is lower *and* its exact confidence interval is "
        "clear of the nominal's (its verdict is in the `klt yield envelope` section below)."
    )
    add("")
    add(
        f"| T (°C) | nominal 1 σ (mV) | control 1 σ (mV) | σ ratio (scale: {scale:g}) "
        "| nominal yield | control yield | control converged/total |"
    )
    add("|---|---|---|---|---|---|---|")
    for p in ctl_points:
        nominal = by_temp.get(p["temperature_c"], {}).get("all")
        if nominal is None:
            continue
        s_nominal = nominal["stats"]["vout"]["sigma"]
        s_control = p["stats"]["vout"]["sigma"]
        add(
            f"| {p['temperature_c']:g} | {mv(s_nominal)} | {mv(s_control)} | "
            f"{s_control / s_nominal if s_nominal else float('nan'):.3f} | "
            f"{nominal['spec_yield']:.2%} | {p['spec_yield']:.2%} | "
            f"{p['converged_samples']}/{p['parsed_samples']} |"
        )
    add("")
    add(
        "The σ ratio is evidence that the scale reached the models (it reads near the "
        "scale if it did), not a graded figure: at a few hundred draws σ's own standard "
        "error is several percent. The graded outcomes are the `negative_control_degraded` "
        "checks below and `klt yield`'s verdict on the envelope."
    )
    add("")
    return L


def render_negative_control_bullets(
    ctl_points: list[dict], by_temp: dict[float, dict[str, dict]], cross_checks: list[dict]
) -> list[str]:
    """The `## Controls` bullets of a yield-campaign record: one per
    negative-control point, its outcome clause read off the recorded
    `negative_control_degraded[...]` check -- so a control that did not
    degrade never renders as a confirmation above a failing `## Checks` row."""
    L: list[str] = []
    for p in ctl_points:
        t = p["temperature_c"]
        nominal = by_temp.get(t, {}).get("all")
        name = f"negative_control_degraded[vout,{t:g}C]"
        check = next((c for c in cross_checks if c["name"] == name), None)
        if nominal is None or check is None:
            outcome = (
                "not evaluated here (no nominal `all` point or no "
                "`negative_control_degraded` check was recorded; see `## Checks` below)."
            )
        elif check["pass"]:
            outcome = (
                f"its yield, {p['spec_yield']:.2%}, is below the nominal point's "
                f"{nominal['spec_yield']:.2%}, so the defect shows."
            )
        else:
            outcome = (
                f"**FAIL**: its yield, {p['spec_yield']:.2%}, is not below the nominal "
                f"point's {nominal['spec_yield']:.2%} (see `## Checks` below)."
            )
        sig = f"σ(vout) = {mv(p['stats']['vout']['sigma'])} mV"
        if nominal is not None:
            sig += f" against the nominal {mv(nominal['stats']['vout']['sigma'])} mV"
        L.append(
            f"- **Negative control** (`{p['corner_id']}`, "
            f"`.param mismatch_factor={p['mismatch_factor']:g}`, N = {p['parsed_samples']}): "
            f"{sig} — {outcome} Whether the drop is statistically distinguishable is "
            "`klt yield`'s `negative_control.verdict` in the envelope section."
        )
    return L


def render_record(r: dict) -> str:
    L: list[str] = []
    add = L.append
    mm_points = [p for p in r["points"] if p["role"] == "mismatch"]
    campaign = campaign_of(r)
    ctl_points = [p for p in r["points"] if p["role"] == NEGATIVE_CONTROL_ROLE]
    n = r["statistics"]["n_samples"]
    if campaign:
        # A campaign draws a different N per temperature; `n` is the 27 °C
        # `all` point's, the one the sample-count section below describes.
        n = next(p["requested_samples"] for p in mm_points if abs(p["temperature_c"] - 27.0) < 1e-9)

    add(f"# Record {r['record_id']}")
    add("")
    L.extend(
        render_record_id_experiment(
            r["record_id"], r["experiment"]["slug"], r["experiment"]["title"]
        )
    )
    add(f"- **Claim**: {r['experiment']['claim']}")
    add(
        f"- **Netlist provenance**: {r['experiment']['provenance']} "
        f"(`{r['experiment']['provenance_source']}` — issue #11's testbench, wrapped "
        f"unmodified; not copied or re-derived)"
    )
    L.extend(render_pdk_tools_repo_state(r))
    add("- **Corner matrix run**:")
    add(
        f"  - Process: `{MM_SECTION}` only — the nominal process point with the PDK's "
        f"local-mismatch switch on. In `libs.tech/combined/sky130.lib.spice` every plain "
        f"corner section sets `.param MC_MM_SWITCH=0` and only the `*_mm` sections set it "
        f"to 1, so **the section name is the mismatch switch**; `MC_PR_SWITCH` (global "
        f"process Monte Carlo) stays 0. Local mismatch is intra-die variation, independent "
        f"of (and not double-counting) the global process shift `sim/output-voltage-tc`'s "
        f"15-point corner matrix already records for this same core."
    )
    add(
        "  - Temperature: "
        + ", ".join(f"{t:g} °C" for t in TEMPS_C)
        + " (full CLAUDE.md temperature axis, per the issue's explicit scope: nominal + "
        "both extremes, not a full corner-matrix MC run)"
    )
    add(
        f"  - Supply: **{SUPPLY_V:.2f} V only**. This deck has a supply rail, so the subset "
        f"needs a reason: supply is a *deterministic* axis for this circuit, already swept "
        f"by `sim/output-voltage-tc` (±10 % at every process/temperature point), while every "
        f"mismatch coefficient this record samples (`sw_mm_*`) is a device parameter with no "
        f"supply dependence. This runner does not go through `sim/bin/corner-run.py`, so "
        f"that justification is stated here rather than via `--subset-reason` (see "
        f"`sim/README.md`)."
    )
    if campaign:
        control = campaign["negative_control"]
        add(
            "  - Points: the `all` config only — the spec-relevant row `klt yield` grades — "
            "with none of the `pnp` / `resistor` / `mos` isolation points, the MC-off control "
            "or the second-seed point: those belong to the contributor-breakdown records and "
            "would otherwise be drawn at this campaign's full N for a breakdown they already "
            "report. Beside each `all` point stands a **negative control**, "
            + control["description"]
            + ", so the envelope can show its statistics detect a degraded design."
        )
        draws = ", ".join(
            f"N = {p['requested_samples']} at {p['temperature_c']:g} °C" for p in mm_points
        )
        add(
            f"  - {len(r['points'])} Monte Carlo points executed: {len(mm_points)} `all` "
            f"points ({draws}) and {len(ctl_points)} negative-control points "
            f"(N = {control['samples']} each)."
        )
    else:
        add(
            f"  - Contributor isolation: 4 configs per temperature — {CONFIG_LABELS['all']}, "
            f"{CONFIG_LABELS['pnp']}, {CONFIG_LABELS['resistor']}, {CONFIG_LABELS['mos']} — by "
            f"zeroing the PDK's own `sw_mm_*` coefficients for the two families NOT under test "
            f"(see the runner script header for the exact mechanism and the coefficient names)."
        )
        add(
            f"  - {len(r['points'])} ngspice points executed: {len(mm_points)} Monte Carlo "
            f"points (N = {n} each, 3 temperatures x 4 configs), one MC-off control point, one "
            f"second-seed point."
        )
    comparable_clause = (
        " N matches `sim/pnp-mismatch` and `sim/error-amp-offset-mc`, so σ figures are "
        "directly comparable across all three."
        if n == N_SAMPLES and not campaign
        else ""
    )
    per_point = (
        "as listed per point above"
        if campaign
        else f"**N = {n}** Monte Carlo samples per point"
    )
    sigma_se = (
        f"at 27 °C / `all` (N = {n}), σ's own relative standard error is ≈ "
        if campaign
        else "σ's own relative standard error is ≈ "
    )
    seed_a = mm_points[0]["seed"]
    seed_b = next((p["seed"] for p in r["points"] if p["role"] == "seed-check"), None)
    add(
        f"- **Statistical convention**: {per_point}, local "
        f"mismatch only (section `{MM_SECTION}`: `MC_MM_SWITCH=1`, `MC_PR_SWITCH=0`). Spread "
        f"is the sample standard deviation (N−1) reported as **1 σ**, with 3 σ alongside; "
        f"{sigma_se}"
        f"{100 / math.sqrt(2 * (n - 1)):.1f} %. "
        f"Reproducible: {mc_batch.seed_mechanism(r.get('execution'), seed_a, seed_b)}."
        f"{comparable_clause} See 'Sample-count justification' below for the "
        f"empirical convergence check."
    )
    add(f"- **Result**: {'PASS' if r['overall_pass'] else 'FAIL'} — see the tables below.")
    add("")

    add("## Output-voltage distribution and yield against the +/-2 % window")
    add("")
    yield_definition = (
        "**Yield** is the fraction of converged draws whose output voltage landed inside that window."
        if campaign
        else "**Yield** below is the fraction of MC draws that (a) converged to the core's real "
        "operating solution (excludes the issue #10 startup artifact — see "
        "'mc_solve_yield' in the Checks section) and (b) landed inside that window."
    )
    add(
        f"Window: [{RATIFIED_VREF_WINDOW_V[0]}, {RATIFIED_VREF_WINDOW_V[1]}] V around the ratified spec's "
        f"{VOUT_NOMINAL_V:.2f} V nominal (README.md 'Target specification (ratified -- see "
        f"DR-005, issue #1)'). {yield_definition}"
    )
    add("")
    add("| T (°C) | config | mean VOUT (V) | 1 σ (mV) | 3 σ (% of 1.20 V) | converged/total | yield (of converged) |")
    add("|---|---|---|---|---|---|---|")
    for p in mm_points + ctl_points:
        st = p["stats"]["vout"]
        config = p["config"]
        if p["role"] == NEGATIVE_CONTROL_ROLE:
            config = f"{config} (negative control, mismatch x{p['mismatch_factor']:g})"
        add(
            f"| {p['temperature_c']:g} | {config} | {st['mean']:.6f} | {mv(st['sigma'])} | "
            f"{3 * st['sigma'] / VOUT_NOMINAL_V:.3%} | {p['converged_samples']}/"
            f"{p['parsed_samples']} | {p['spec_yield']:.2%} |"
        )
    add("")
    if campaign:
        scale = campaign["negative_control"]["mismatch_factor"]
        add(
            "The `all` row at each temperature is the spec-relevant number. The "
            f"`all (negative control, mismatch x{scale:g})` rows are the seeded known-bad "
            "variant's own draws, shown for comparison and never a yield claim; see "
            "'Negative control' below."
        )
    else:
        add(
            "The `all` row at each temperature is the spec-relevant number; the `pnp` / "
            "`resistor` / `mos` rows are the isolated single-family runs used for the "
            "contributor breakdown directly below, not independent yield claims of their own."
        )
    add("")

    by_temp: dict[float, dict[str, dict]] = {}
    for p in mm_points:
        by_temp.setdefault(p["temperature_c"], {})[p["config"]] = p
    if campaign:
        L.extend(render_negative_control_section(campaign, ctl_points, by_temp))
    else:
        L.extend(render_contributor_section(mm_points, by_temp))

    add("## Sample-count justification (empirical convergence check)")
    add("")
    conv = next((p.get("convergence") for p in mm_points if "convergence" in p), None)
    if conv is not None and len(conv) == 0:
        add(
            "Fewer than two convergence checkpoints had converged draws at 27 °C / `all` "
            "config (0 checkpoints reached), so running-σ drift could not be evaluated "
            "(`sample_count_sufficient` was not emitted) and sample-count sufficiency is "
            "not established by this run."
        )
    elif conv:
        add(
            "Running σ(VOUT) at increasing sample counts, computed from the SAME "
            f"N={n}, seed={seed_a} draw sequence at 27 °C / `all` config "
            f"({convergence_sequence_note(r.get('execution'))}):"
        )
        add("")
        add("| N | running σ(VOUT) (mV) | running mean (V) |")
        add("|---|---|---|")
        for row in conv:
            add(f"| {row['n']} | {mv(row['sigma'])} | {row['mean']:.6f} |")
        add("")
        if len(conv) < 2:
            add(
                f"Fewer than two convergence checkpoints had converged draws "
                f"(only `N={conv[0]['n']}` reached), so running-σ drift could not be "
                "evaluated (`sample_count_sufficient` was not emitted) and sample-count "
                "sufficiency is not established by this run."
            )
        else:
            last, prev = conv[-1], conv[-2]
            rel = abs(last["sigma"] / prev["sigma"] - 1.0) if prev["sigma"] else float("inf")
            suff_check = next(
                (
                    c
                    for c in r.get("cross_point_checks", [])
                    if c["name"] == "sample_count_sufficient"
                ),
                None,
            )
            converged = rel <= CONVERGENCE_TOL and (
                suff_check is None or suff_check["pass"]
            )
            sibling_note = (
                " (matching the two sibling MC experiments in this repo)"
                if n == N_SAMPLES
                else ""
            )
            if converged:
                add(
                    f"N={prev['n']} -> N={last['n']}: σ changed by {rel:.1%} (see the "
                    "`sample_count_sufficient` check below for the pass/fail threshold). "
                    "Combined with the analytic standard error of a sample std-dev estimate, "
                    f"≈ {100 / math.sqrt(2 * (n - 1)):.1f} % at N={n} (1/√(2(N−1))), "
                    f"this is why N={n}{sibling_note} is treated as sufficient for the σ "
                    "and yield figures above, rather than asserted by convention alone."
                )
            else:
                if not prev["sigma"]:
                    change = (
                        f"σ at N={prev['n']} is zero, so the relative change is "
                        f"undefined and cannot be compared with the {CONVERGENCE_TOL:.0%} "
                        "`sample_count_sufficient` tolerance"
                    )
                else:
                    change = (
                        f"σ changed by {rel:.1%}, exceeding the {CONVERGENCE_TOL:.0%} "
                        "`sample_count_sufficient` tolerance"
                    )
                add(
                    f"N={prev['n']} -> N={last['n']}: {change} "
                    f"(**FAIL**; see `## Checks` below). N={n}{sibling_note} is not "
                    "established as sufficient by this run."
                )
    add("")

    L.extend(
        render_mc_controls(
            r,
            ctrl_vectors=(("vout", "VOUT"),),
            seed_vectors=(("vout", "VOUT"),),
            seed_label=mc_batch.seed_label(r.get("execution"), seed_b) if seed_b is not None else "",
            ctrl_deck_note="identical deck, no coefficient overrides, `MC_MM_SWITCH=0`",
        )
    )
    if campaign:
        L.extend(
            render_negative_control_bullets(
                ctl_points, by_temp, r.get("cross_point_checks", [])
            )
        )
    else:
        add(
            "- **Isolation-bounded check**: every isolated-family σ (`pnp`, `resistor`, `mos`) "
            "must not exceed σ(`all`) by more than 15 % at each temperature — catches a "
            "coefficient-override that silently failed to isolate anything (see "
            "`isolation_bounded` checks below)."
        )
        add(
            "- **Decomposition closure**: σ(`all`) is compared against the root-sum-square of "
            "the three isolated σ's at each temperature — the three families' mismatch draws "
            "are statistically independent (different device parameters, different `AGAUSS()` "
            "terms per instance), so the total is expected to reproduce the RSS of the parts "
            "(see `decomposition_closure` checks below)."
        )
    excl = sum(p["excluded_samples"] for p in r["points"])
    tot = sum(p["parsed_samples"] for p in r["points"])
    add(
        f"- **Startup / solve yield**: {excl} of {tot} draws across all points converged to "
        f"the core's *other* stable solution instead of the operating one and were excluded "
        f"from every statistic (per-point counts and excluded VOUT values are in the "
        f"`mc_solve_yield` check). `bandgap_core` is bistable by construction and ships no "
        f"startup circuit — that is issue #10 — so a non-zero count here is a startup "
        f"datum, not a mismatch one. Not a startup-yield prediction for silicon."
    )
    add("")

    L.extend(
        mc_common.render_mc_checks(
            r, point_label=lambda p: f"{p['role']}, config=`{p['config']}`"
        )
    )

    add("## Scope limits, stated so this record is not over-read")
    add("")
    add(
        "1. **Mismatch only, one process point.** σ(VOUT) here is the *intra-die* spread "
        "at the nominal process corner. The untrimmed ±2 % spec line (DR-005's ratified "
        "accuracy row) also carries global process shift and temperature curvature, both "
        "already substantiated by `sim/output-voltage-tc` (issue #11). A part that passes "
        "this record's yield figure can still miss ±2 % from global corner shift alone, "
        "and vice versa."
    )
    if campaign:
        add(
            "2. **No contributor breakdown in this record.** It runs the `all` config only. "
            "The per-family σ's (isolated re-runs with the other two families' PDK mismatch "
            "coefficients zeroed) and the decomposition-closure cross-check are in this "
            "bench's contributor-breakdown records; this record's control is the opposite "
            "kind of experiment, the same deck with every family's mismatch scaled up."
        )
    else:
        add(
            "2. **Contributor breakdown is by isolated re-run, not simultaneous internal "
            "probing.** Each family's σ comes from a separate MC run with the other two "
            "families' PDK mismatch coefficients set to zero, not from decomposing a single "
            "run's internal nodes (that approach is `sim/error-amp-offset-mc`'s, for issue #9's "
            "amplifier-offset budget specifically). The two approaches are cross-checked by the "
            "decomposition-closure band, not required to match exactly."
        )
    add(
        "3. **No supply sweep.** Justified above as a deterministic axis already covered "
        "by issue #11; if a future revision finds supply-dependent mismatch coupling "
        "(e.g. through a supply-dependent bias current), that would invalidate this "
        "simplification and require a new record."
    )
    add(
        "4. **Trimmed ±0.5 % row not evidenced.** This record grades only the "
        "*untrimmed* ±2 % window (DR-005's first accuracy row). DR-005's second, "
        "*trimmed* ±0.5 % row has no Monte Carlo evidence on file anywhere in this "
        "repo: `tb_vref_tc.sch` (and therefore this bench, which wraps it unmodified) "
        "does not model issue #13's trim network at all, so there is no trimmed "
        "operating point to sample. This is a scope gap, stated rather than silently "
        "left implicit — closing it is issue #13's job (does the design need a trim "
        "network, and what range) once that network exists to sample."
    )
    if campaign:
        add(
            "5. **Every yield here is of draws that reached the operating solution.** A "
            "draw that settled on the core's other stable branch (issue #10) is a startup "
            "datum, not a mismatch one, and is excluded from σ and from the yield's numerator "
            "and denominator alike. The `klt yield` envelope declares each temperature's "
            "count of such draws as `censored`, so its yield is conditional in the same way "
            "and `klt yield` says so in its own warnings. Read each row as two counts — "
            "draws reaching the operating solution (`converged/total` above) and draws "
            "landing in the window — and do not read the yield as a fraction of all draws."
        )
    add("")

    L.extend(render_klt_yield_section(r["record_id"]))

    # `emit_klt_yield.py` runs after this script and *folds* the klt-yield rows
    # into `record["links"]` before re-rendering the record, so on that second
    # render the dynamic rows below are already present in `r["links"]`.
    # Merge by key instead of appending unconditionally — appending would emit
    # `klt_yield_input`/`klt_yield_envelope` twice in the rendered `- **Links**:`
    # block. `setdefault` keeps whatever the record JSON already recorded (the
    # authoritative value) and preserves the record's own link ordering.
    links = dict(r["links"])
    for key, value in klt_yield_links(r["record_id"]):
        links.setdefault(key, value)
    L.extend(
        mc_common.render_mc_footer(
            r, links=links, runner_path="sim/monte-carlo-untrimmed/run_mc_untrimmed.py"
        )
    )
    return "\n".join(L)


# --------------------------------------------------------------------------
# main
# --------------------------------------------------------------------------


def parse_args(argv: list[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mc_batch.add_mc_batch_args(p, samples_default=N_SAMPLES, local_timeout_s=LOCAL_TIMEOUT_S)
    p.add_argument("--batch-max-concurrent-jobs", type=int, default=None, metavar="N",
                   help="batch only: keep at most N shard jobs in flight (request field "
                        "batch.max_concurrent_jobs) so a large split stays under the fleet's "
                        "instance cap; unset leaves requests unchanged")
    p.add_argument("--batch-resume", action="store_true",
                   help="batch only: pass `klt sim --resume` so each point reuses the "
                        "checkpoint under sim/build/monte-carlo-untrimmed/batch/<point>/"
                        "klt-out/ and runs only the shards an earlier attempt did not "
                        "finish; with no matching checkpoint klt does a full submit")
    p.add_argument("--yield-campaign", action="store_true",
                   help="run only what the `klt yield` envelope needs (issue #435): the "
                        "`all` point per temperature -- no pnp/resistor/mos isolation "
                        "points, MC-off control or second-seed point -- each beside a "
                        "seeded negative control")
    p.add_argument("--samples-at", action="append", default=[], metavar="TEMP=N",
                   help="with --yield-campaign: draw N samples at temperature TEMP C, "
                        "repeatable; temperatures not named use --samples. A negative "
                        "temperature needs the = form (--samples-at=-40=11000)")
    p.add_argument("--negative-control-samples", type=int, default=None, metavar="N",
                   help="with --yield-campaign: draws per negative-control point "
                        f"(default {N_SAMPLES})")
    return mc_batch.parse_mc_args(p, argv, local_timeout_s=LOCAL_TIMEOUT_S)


def check_campaign_flags(args) -> tuple[dict[float, int], int]:
    """Validate the `--yield-campaign` flag block: ``({temperature: samples},
    control samples)`` for a campaign, ``({}, N_SAMPLES)`` without one.

    `--samples-at` and `--negative-control-samples` mean nothing to a default
    run, so they are refused rather than silently ignored (the rule
    `check_batch_only_flags()` applies to `--batch-resume`). Every count must
    clear the same floor as `--samples`, so the convergence checkpoints and
    the control's own statistics have data."""
    min_samples = max(CONVERGENCE_CHECKPOINTS)
    if not args.yield_campaign:
        if args.samples_at or args.negative_control_samples is not None:
            raise cr.HarnessError(
                "--samples-at and --negative-control-samples need --yield-campaign"
            )
        return {}, N_SAMPLES
    by_temp = {t: args.samples for t in TEMPS_C}
    axis = ", ".join(f"{a:g}" for a in TEMPS_C)
    for item in args.samples_at:
        temp, _, count = item.partition("=")
        try:
            t, n = float(temp), int(count)
        except ValueError:
            raise cr.HarnessError(f"--samples-at expects TEMP=N; got {item!r}") from None
        axis_temp = next((known for known in TEMPS_C if abs(t - known) < 1e-9), None)
        if axis_temp is None:
            raise cr.HarnessError(
                f"--samples-at {item!r}: {temp!r} is not on this bench's temperature "
                f"axis ({axis} C)"
            )
        if n < min_samples:
            raise cr.HarnessError(f"--samples-at {item!r}: N must be at least {min_samples}")
        by_temp[axis_temp] = n
    control = args.negative_control_samples
    if control is None:
        control = N_SAMPLES
    elif control < min_samples:
        raise cr.HarnessError(f"--negative-control-samples must be at least {min_samples}")
    return by_temp, control


def yield_campaign_block(samples_by_temp: dict[float, int], control_samples: int) -> dict:
    """`experiment.yield_campaign` of a `--yield-campaign` record: what was
    drawn per temperature, and the negative control's declaration -- the block
    `emit_klt_yield.py` reads back through `negative_control_points()`."""
    return {
        "purpose": (
            "T1 item 6's Monte Carlo evidence: the `all` point at each temperature drawn "
            "enough times for `klt yield`'s sample_size.verdict to read sufficient against "
            "its default +/-0.01 confidence half-width, each beside a seeded negative "
            "control that the envelope declares"
        ),
        "samples_by_temperature": {f"{t:g}": n for t, n in samples_by_temp.items()},
        "negative_control": {
            "role": NEGATIVE_CONTROL_ROLE,
            "mismatch_factor": NEGATIVE_CONTROL_MISMATCH_FACTOR,
            "description": negative_control_description(),
            "samples": control_samples,
            "seed": SEED_A,
            "corner_ids": [negative_control_corner_id_for(t) for t in TEMPS_C],
        },
    }


def main(argv: list[str]) -> int:
    args = parse_args(argv)
    if not SCHEMATIC.is_file():
        raise cr.HarnessError(f"missing testbench: {SCHEMATIC}")
    if args.samples < max(CONVERGENCE_CHECKPOINTS):
        raise cr.HarnessError(
            f"--samples must be at least {max(CONVERGENCE_CHECKPOINTS)} so the convergence "
            "checkpoints have data (use a smaller checkpoint list for smoke runs)"
        )

    batch = args.backend == "batch"
    check_batch_only_flags(args)
    samples_by_temp, control_samples = check_campaign_flags(args)

    pin = cr.load_pin()
    pdk = check_pdk_and_ngspice(pin, args.allow_pdk_mismatch, require_ngspice=not batch)

    if args.yield_campaign:
        points = build_campaign_points(samples_by_temp, control_samples)
    else:
        points = build_points(args.samples)
    record_id, git_info, now = new_record_id()

    records_dir, snapshots_dir, corners_dir, record_md, record_json, snapshot = setup_record_paths(
        HERE, record_id
    )

    print(f"experiment      : {SLUG}")
    if args.yield_campaign:
        print("campaign        : yield -- `all` points per temperature, each with a negative control")
    print(f"record id       : {record_id}")
    print(f"PDK             : {pdk.dir} (open_pdks {pdk.installed_commit})")
    print(f"testbench       : {SCHEMATIC.relative_to(REPO_ROOT)} (wrapped, unmodified)")
    if args.yield_campaign:
        draws = ", ".join(f"{samples_by_temp[t]} at {t:g} C" for t in TEMPS_C)
        print(f"points          : {len(points)} (`all` draws: {draws}; control draws: "
              f"{control_samples})")
    else:
        print(f"points          : {len(points)} ({args.samples} samples per MC point)")
    for p in points:
        print(
            f"  {p.corner_id:<38} config={p.config:<9} section={p.section:<6} "
            f"T={p.temp_c:>5g}C seed={p.seed} N={p.samples}"
            + (f" mismatch_factor={p.mismatch_factor:g}" if p.mismatch_factor != 1.0 else "")
        )

    netlist = cr.netlist_with_xschem(SCHEMATIC, BUILD_DIR / "xschem", pdk)
    body = cr.netlist_body(netlist)

    if mc_batch.handle_mc_dry_run(
        args,
        slug=SLUG,
        pin=pin,
        pdk=pdk,
        body=body,
        points=points,
        build_dir=BUILD_DIR,
        build_batch_groups=build_batch_groups,
        build_deck=build_deck,
        control_block=control_block,
        deck_head_lines=10,
    ):
        return 0

    results: dict[str, dict] = {}
    ordered: list[dict] = []
    execution, point_samples = mc_common.collect_operating_samples(
        points,
        batch=batch,
        collect_batch=lambda: collect_batch(pin, pdk, body, points, args, corners_dir),
        run_local_point=lambda pt: mc_common.run_local_mc_point(
            pt,
            pdk=pdk,
            body=body,
            build_dir=BUILD_DIR,
            corners_dir=corners_dir,
            record_id=record_id,
            stamp=now,
            timeout=args.timeout,
            build_deck=build_deck,
            write_log=write_log,
        ),
        vectors=VECTORS,
        operating_window=OPERATING_VOUT_V,
    )
    for i, point, samples, excluded in point_samples:
        res = evaluate(point, samples, excluded)
        results[point.corner_id] = res
        ordered.append(res)
        print(
            f"[{i}/{len(points)}] {point.corner_id:<38} "
            f"{'PASS' if res['pass'] else 'FAIL'}  n={res['converged_samples']}"
            f"(-{res['excluded_samples']})  sigma(vout)={res['stats']['vout']['sigma'] * 1e3:.4f}mV"
        )

    cross = decomposition_checks(results)
    cross += seed_stability(results)
    cross += negative_control_checks(results)
    all_27c = results.get(f"{MM_SECTION}_all_27c_{SUPPLY_V:.2f}v")
    cross += convergence_check(all_27c, execution)
    overall = all(r["pass"] for r in ordered) and all(c["pass"] for c in cross)

    snapshots_dir.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(netlist, snapshot)

    if args.yield_campaign:
        convention = (
            "N as listed per `all` point (experiment.yield_campaign."
            "samples_by_temperature), local mismatch only "
            f"(section {MM_SECTION}: MC_MM_SWITCH=1, MC_PR_SWITCH=0); 1 sigma sample "
            f"standard deviation (N-1), {mc_batch.seed_convention(execution, SEED_A)}"
        )
    else:
        convention = (
            f"N = {args.samples} Monte Carlo samples per point, local mismatch only "
            f"(section {MM_SECTION}: MC_MM_SWITCH=1, MC_PR_SWITCH=0); 1 sigma sample "
            f"standard deviation (N-1), {mc_batch.seed_convention(execution, SEED_A)}"
        )
    experiment = {
        "slug": SLUG,
        "title": TITLE,
        "claim": CLAIM,
        "provenance": "schematic",
        "provenance_source": str(SCHEMATIC.relative_to(REPO_ROOT)),
        "statistical_convention": convention,
    }
    if args.yield_campaign:
        experiment["yield_campaign"] = yield_campaign_block(samples_by_temp, control_samples)
    record = {
        "record_id": record_id,
        "timestamp": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "author": args.author or cr.default_author(),
        "supersedes": args.supersedes,
        "experiment": experiment,
        "mismatch_model": {
            "switch": "MC_MM_SWITCH (set by the .lib section: 0 in tt/ss/ff/sf/fs, 1 in *_mm)",
            "sections": {"mismatch": MM_SECTION, "control": OFF_SECTION},
            "isolation": {
                "mechanism": (
                    "per-family .param override of the PDK's own sw_mm_* coefficients, "
                    "placed after the .lib include (last-definition-wins in ngspice)"
                ),
                "pnp_coefficients": list(PNP_COEFFS),
                "resistor_coefficients": list(RESISTOR_COEFFS),
                "mos_coefficients": list(MOS_COEFFS),
            },
            "source": "libs.tech/combined/continuous/models_*.spice + models_global.spice",
        },
        "spec_window_v": list(RATIFIED_VREF_WINDOW_V),
        "statistics": {"n_samples": args.samples, "seed_a": SEED_A, "seed_b": SEED_B},
        "pdk": pdk_record_fields(pdk, pin),
        "tools": mc_batch.record_tools(cr.tool_versions(), execution),
        "git": git_info,
        "execution": execution or {"backend": "local"},
        "points": ordered,
        "cross_point_checks": cross,
        "overall_pass": overall,
        "links": {
            "testbench": str(SCHEMATIC.relative_to(REPO_ROOT)),
            "runner": str((HERE / "run_mc_untrimmed.py").relative_to(REPO_ROOT)),
            "netlist_snapshot": str(snapshot.relative_to(REPO_ROOT)),
            "logs": str(corners_dir.relative_to(REPO_ROOT)),
            "record_json": str(record_json.relative_to(REPO_ROOT)),
            "device_characterization": "design/device-characterization-summary.md",
        },
    }

    return mc_common.write_mc_record(
        record,
        render_record=render_record,
        corners_dir=corners_dir,
        records_dir=records_dir,
        record_json=record_json,
        record_md=record_md,
        overall=overall,
    )


if __name__ == "__main__":
    mc_common.run_cli(main)
