#!/usr/bin/env python3
"""Shared helpers for the Monte Carlo mismatch runners
(`sim/error-amp-offset-mc/run_amp_offset_mc.py`,
`sim/monte-carlo-untrimmed/run_mc_untrimmed.py`, and
`sim/pnp-mismatch/run_pnp_mismatch.py`): the mismatch-only half of the family
-- the `MismatchPoint` shape and 3-point sweep, the `.control` loop skeleton,
Monte Carlo log parsing, the summary statistics, the seed-stability checks and
the `## Controls` prose -- moved verbatim out of `sim/bin/sim_common.py`
(issue #784), followed by the orchestration and record-rendering boilerplate
(`## Checks` and the record footer for all three) this module was created
with (issue #722).

Follows `sim/bin/sim_common.py`'s sibling-module rule for bench families
(alongside `post_layout_common.py` and `injector_common.py`). What stays
per-bench, deliberately: `build_points()`, `build_deck()`,
`build_batch_groups()`, `collect_batch()`, `evaluate()`, bench-specific record
tables/prose, `run_mc_untrimmed.py`'s `klt_yield_links` merge and
`render_klt_yield_section()`, and `run_pnp_mismatch.py`'s local-only runner
loop. `RATIFIED_VREF_WINDOW_V` and `pdk_record_fields()` stay in
`sim_common.py`: they have callers outside the Monte Carlo family.
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path

import batch_sim  # noqa: E402  (importers put sim/bin on sys.path first)
import sim_common  # noqa: E402
from sim_common import (  # noqa: E402
    REPO_DIR,
    SPICEINIT_FILE,
    _cr,
    publish_run_evidence,
    run_ngspice,
)


@dataclass(frozen=True)
class MismatchPoint:
    """One ngspice invocation: a (section, temperature, seed, N) tuple.

    Shared shape across the three mismatch-Monte-Carlo experiments' local
    `Point` classes (issue #194): `pnp-mismatch/run_pnp_mismatch.py` and
    `error-amp-offset-mc/run_amp_offset_mc.py` use this directly.
    `monte-carlo-untrimmed/run_mc_untrimmed.py` additionally sweeps a
    `config` axis (`"all"|"pnp"|"resistor"|"mos"`) the other two don't have,
    so it subclasses this and adds just that one field rather than polluting
    the two callers that don't use it.
    """

    corner_id: str
    section: str
    temp_c: float
    seed: int
    samples: int
    role: str  # "mismatch" | "control" | "seed-check"
    purpose: str


def build_mismatch_points(
    samples: int,
    *,
    mm_section: str,
    off_section: str,
    temps_c: list[float],
    seed_a: int,
    seed_b: int,
    n_control: int,
    corner_suffix: str,
    control_extra: str = "",
) -> list[MismatchPoint]:
    """The 3-point mismatch-distribution sweep shared verbatim between
    `pnp-mismatch/run_pnp_mismatch.py` and `error-amp-offset-mc/
    run_amp_offset_mc.py`'s local `build_points()` functions (issue #219):
    a per-temperature local-mismatch sweep on `mm_section`, one control
    point on `off_section` with `MC_MM_SWITCH=0` (samples capped at
    `n_control`), and a seed-B stability check re-using the 27 C mismatch
    point's temperature with `seed_b` in place of `seed_a`.

    `corner_suffix` is the one string that actually varies between the two
    callers' corner ids (`f"{SUPPLY_V:.2f}v"` for error-amp-offset-mc, which
    sweeps a supply rail, vs. `"nosupply"` for pnp-mismatch, which has none)
    -- it lands between the temperature and any point-role suffix in every
    corner id. `control_extra` appends caller-specific detail to the control
    point's `purpose=` text (error-amp-offset-mc's control purpose has one
    extra clause pnp-mismatch's does not); the seed-check `purpose=` text is
    identical between the two callers and is not parameterized.
    """
    control_n = min(n_control, samples)
    points = [
        MismatchPoint(
            corner_id=f"{mm_section}_{t:g}c_{corner_suffix}",
            section=mm_section,
            temp_c=t,
            seed=seed_a,
            samples=samples,
            role="mismatch",
            purpose="local-mismatch distribution at the nominal process point",
        )
        for t in temps_c
    ]
    points.append(
        MismatchPoint(
            corner_id=f"{off_section}_27c_{corner_suffix}_mm-off",
            section=off_section,
            temp_c=27.0,
            seed=seed_a,
            samples=control_n,
            role="control",
            purpose=(
                "control: identical deck on the plain `tt` section (MC_MM_SWITCH=0); "
                "every sigma must come back exactly 0, which is what proves the spread "
                "above is the mismatch switch and not solver noise" + control_extra
            ),
        )
    )
    points.append(
        MismatchPoint(
            corner_id=f"{mm_section}_27c_{corner_suffix}_seed-b",
            section=mm_section,
            temp_c=27.0,
            seed=seed_b,
            samples=samples,
            role="seed-check",
            purpose=(
                "seed-stability: same point, different setseed -- the samples must "
                "change while sigma must not, i.e. the reported spread is a property of "
                "the model, not of one lucky draw"
            ),
        )
    )
    return points


def mc_control_block(point: MismatchPoint, loop_body: list[str], prints: str) -> str:
    """The Monte Carlo `.control` dowhile-loop skeleton shared byte-for-byte
    between `error-amp-offset-mc/run_amp_offset_mc.py` and `monte-carlo-
    untrimmed/run_mc_untrimmed.py`'s local `control_block()` functions
    (issue #224): `setseed`/`set width`/`set height`/`let nruns`/`dowhile
    run < nruns` around a caller-supplied `loop_body`, then `print
    {prints}`/`let run = run + 1`/`end`/`quit`/`.endc`/`.end`.

    `loop_body` is inserted verbatim between `dowhile run < nruns` and
    `print {prints}` -- it covers everything from the per-experiment `reset`
    line through the per-experiment `let <name> = ...` measurement lines
    (including an optional `save all`, with its own explanatory comment, for
    callers whose testbench narrows the saved-vector list on `reset`).
    Callers own their own two-space loop-body indentation, matching the
    pre-existing scripts this consolidates.
    """
    return "\n".join(
        [
            ".control",
            f"setseed {point.seed}",
            "set width = 512",
            "set height = 100000",
            f"let nruns = {point.samples}",
            "let run = 0",
            "dowhile run < nruns",
            *loop_body,
            f"  print {prints}",
            "  let run = run + 1",
            "end",
            "quit",
            ".endc",
            ".end",
            "",
        ]
    )


_PRINT_LINE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(-?[0-9.]+(?:[eE][-+]?[0-9]+)?)$")


def parse_samples(log: str, vectors) -> list[dict[str, float]]:
    """Parse the repeated `op` + `print` blocks of a Monte Carlo loop.

    A new sample starts whenever a vector name that is already in the current
    sample repeats. Shared by the bespoke Monte Carlo run scripts (issue
    #153) -- lifted to `pnp-mismatch/run_pnp_mismatch.py`'s already-
    parameterized `(log, vectors)` signature rather than reading a
    module-level `VECTORS` constant.
    """
    wanted = set(vectors)
    samples: list[dict[str, float]] = []
    current: dict[str, float] = {}
    for line in log.splitlines():
        m = _PRINT_LINE.match(line.strip())
        if not m or m.group(1) not in wanted:
            continue
        name, value = m.group(1), float(m.group(2))
        if name in current:
            samples.append(current)
            current = {}
        current[name] = value
    if current:
        samples.append(current)
    return [s for s in samples if wanted <= set(s)]


def partition_by_window(
    samples: list[dict[str, float]], key: str, window: tuple[float, float]
) -> tuple[list[dict], list[dict]]:
    """Split Monte Carlo draws into those with `sample[key]` inside `window`
    and those outside it (issue #163).

    Shared by `monte-carlo-untrimmed/run_mc_untrimmed.py` and
    `error-amp-offset-mc/run_amp_offset_mc.py`, both of which call this with
    `key="vout"` and their own module-level `OPERATING_VOUT_V` constant --
    kept per-caller rather than moved here since the two callers already
    define it independently (same name, same value, but no cross-file
    coupling implied).
    """
    lo, hi = window
    good = [s for s in samples if lo <= s[key] <= hi]
    bad = [s for s in samples if not (lo <= s[key] <= hi)]
    return good, bad


def mean(values: list[float]) -> float:
    """Arithmetic mean, exactly the common value when every value is equal.

    Two reasons this is not `sum(values) / len(values)`:

      * `math.fsum` is correctly rounded and identical on every interpreter,
        while the builtin `sum` is not -- CPython 3.12 gave it Neumaier
        compensation (gh-100425), so the same draws summed by the builtin
        differ in the last bit between 3.11 and 3.12. These statistics are
        recorded evidence compared across runs, so they must not depend on
        which interpreter produced them.
      * even correctly rounded, `fsum(values) / n` is not exact for every
        (value, n): 7 draws of `1.21` come back as 1.2099999999999997. That is
        below `min(values)`, so `per_vector_stats`, which reports `mean`
        alongside `min` and `max`, would emit a block whose mean sits outside
        its own range. The mean of a set of equal values is that value, so
        answer from the definition instead (PR #515).

    The equality test is `all(v == values[0] ...)`, not `min == max`: `min`
    and `max` skip a NaN that is not the first element, so a draw list whose
    finite values are all equal would take the shortcut with NaN still in it
    and report a clean mean for a sample set that has none. `v == values[0]`
    is false for a NaN wherever it sits, so a NaN anywhere declines the
    shortcut and falls through to the sum, which propagates it.
    """
    if not values:
        raise ZeroDivisionError("mean of no values")
    if all(v == values[0] for v in values):
        return values[0]
    return math.fsum(values) / len(values)


def stdev(values: list[float]) -> float:
    """Sample standard deviation (n-1), exactly 0 when every value is equal.

    The MC-off control points of the mismatch benches assert `sigma == 0.0`
    exactly: with the mismatch switch off every draw is bit-identical, so any
    non-zero sigma means mismatch leaked into the models. Deriving that sigma
    through the mean leaves float residue whenever the mean is not exact --
    ~1 ulp per draw, squared and summed into a sigma of ~1e-16 rather than 0.
    That is how PR #515 found this: 20 draws of `1.21` gave 4.55626e-16 and
    failed the check on CI's Python 3.11, while passing on 3.12, whose
    compensated builtin `sum` happened to hide it.

    `mean` is exact on equal values, so the shortcut below is what that
    invariant rests on rather than an accident of rounding: the spread of a
    set of equal values is zero by definition, on every interpreter and every
    sample count. A single ulp of *real* spread still reports non-zero.

    The shortcut tests `all(v == values[0] ...)` rather than `min == max` for
    the reason given in `mean`: a NaN must not be able to pass for "every draw
    is equal". A control point with a NaN draw has to keep reporting a NaN
    sigma, so that `sigma == 0.0` fails loudly instead of recording a clean
    spread for a sample set that is already broken.
    """
    n = len(values)
    if n < 2:
        return 0.0
    if all(v == values[0] for v in values):
        return 0.0
    mu = mean(values)
    return math.sqrt(math.fsum((v - mu) ** 2 for v in values) / (n - 1))


def per_vector_stats(vectors: Sequence[str], samples: list[dict[str, float]]) -> dict:
    """n/mean/sigma/max_abs/min/max for each name in `vectors`, across `samples`.

    Lifted out of `run_amp_offset_mc.py` and `run_pnp_mismatch.py`'s
    `evaluate()` (issue #245) -- both called this loop with an identical body,
    differing only in which vector-list constant they iterated
    (`STAT_VECTORS` vs `ALL_VECTORS`).
    """
    stats = {}
    for name in vectors:
        values = [s[name] for s in samples]
        stats[name] = {
            "n": len(values),
            "mean": mean(values),
            "sigma": stdev(values),
            "max_abs": max(abs(v) for v in values),
            "min": min(values),
            "max": max(values),
        }
    return stats


def mv(value: float) -> str:
    """Format a volt-scale value as a millivolt string with 4 decimal places."""
    return f"{value * 1e3:.4f}"


def seed_stability_checks(
    a: dict,
    b: dict,
    vector: str,
    seed_a: int,
    seed_b: int,
    tol: float,
    *,
    sample_field: str = "max_abs",
    sample_label: str = "magnitude",
    sample_unit: str = "mV",
    sample_scale: float = 1e3,
    sample_precision: int = 4,
) -> list[dict]:
    """Two-check seed-stability block for one Monte Carlo vector (issue #154).

    Compares a run seeded with `seed_a` against a second run seeded with
    `seed_b`: `seed_sigma_stable[vector]` checks the sigma drift stays within
    `tol`, `seed_sample_differs[vector]` checks the worst-sample value
    (`stats[vector][sample_field]`) actually changed between seeds -- i.e.
    the second draw wasn't a no-op. `SEED_A`/`SEED_B`/`SEED_SIGMA_TOL` are
    per-script module constants with different *values* across the three
    callers (`error-amp-offset-mc`, `pnp-mismatch`, `monte-carlo-untrimmed`),
    so they are passed in rather than imported. `sample_field` defaults to
    `"max_abs"` (error-amp-offset-mc, pnp-mismatch); `monte-carlo-untrimmed`
    passes `sample_field="max", sample_label="VOUT", sample_unit="V",
    sample_scale=1.0, sample_precision=6` to preserve its pre-existing
    (differently-formatted, absolute-VOUT rather than mV-magnitude) detail
    text.
    """
    sa = a["stats"][vector]["sigma"]
    sb = b["stats"][vector]["sigma"]
    drift = abs(sb / sa - 1.0) if sa else float("inf")
    sample_a = a["stats"][vector][sample_field]
    sample_b = b["stats"][vector][sample_field]
    sample_differs = sample_a != sample_b
    sample_pair = (
        f"({sample_a * sample_scale:.{sample_precision}f} {sample_unit} vs "
        f"{sample_b * sample_scale:.{sample_precision}f} {sample_unit})"
    )
    return [
        {
            "name": f"seed_sigma_stable[{vector}]",
            "pass": drift <= tol,
            "detail": (
                f"sigma(seed {seed_b}) / sigma(seed {seed_a}) = "
                f"{(sb / sa) if sa else float('nan'):.3f} "
                f"({mv(sb)} mV vs {mv(sa)} mV; tolerance +/-{tol:.0%})"
                + (f"; {SEED_REF_ZERO_NOTE}" if not sa else "")
            ),
        },
        {
            "name": f"seed_sample_differs[{vector}]",
            "pass": sample_differs,
            "detail": (
                f"worst-sample {sample_label} differs between the two seeds "
                f"{sample_pair}, i.e. the draw really did change"
                if sample_differs
                else f"worst-sample {sample_label} did not change between the two seeds "
                f"{sample_pair}"
            ),
        },
    ]


SEED_REF_ZERO_NOTE = (
    "reference sigma is zero, so the relative change is undefined and cannot be "
    "compared with the tolerance"
)


def _vector_key_label(entry: str | tuple[str, str]) -> tuple[str, str]:
    return (entry, entry) if isinstance(entry, str) else entry


def render_mc_controls(
    r: dict,
    *,
    ctrl_vectors: Sequence[str | tuple[str, str]],
    seed_vectors: Sequence[str | tuple[str, str]],
    seed_label: str,
    ctrl_unit: str = " V",
    ctrl_deck_note: str = "identical deck with `MC_MM_SWITCH=0`",
) -> list[str]:
    """Shared `## Controls` heading plus the MC-off and second-seed bullets
    for the three Monte Carlo mismatch runners (issue #691).

    Each bullet derives its outcome clause from the run's recorded checks
    (`ctrl["checks"]`'s `sigma_zero[*]` and `r["cross_point_checks"]`'s
    `seed_sigma_stable[*]` / `seed_sample_differs[*]`) so a failed control or
    seed check never renders as a confirmation above a failing `## Checks` row.
    """
    lines = ["## Controls", ""]
    ctrl = next((p for p in r["points"] if p["role"] == "control"), None)
    if ctrl:
        ctrl_pairs = [_vector_key_label(v) for v in ctrl_vectors]
        ctrl_n = min(ctrl["stats"][key]["n"] for key, _ in ctrl_pairs)
        ctrl_insufficient = ctrl_n < 2
        if ctrl_insufficient:
            sig = "σ not estimable"
        else:
            sig = ", ".join(
                f"σ({label}) = {ctrl['stats'][key]['sigma']:.3g}{ctrl_unit}"
                for key, label in ctrl_pairs
            )
        zero_checks = [c for c in ctrl.get("checks", []) if c["name"].startswith("sigma_zero[")]
        failed_zero = [c["name"] for c in zero_checks if not c["pass"]]
        nonzero_displayed = any(ctrl["stats"][key]["sigma"] != 0.0 for key, _ in ctrl_pairs)
        undefined_displayed = any(math.isnan(ctrl["stats"][key]["sigma"]) for key, _ in ctrl_pairs)
        if ctrl_insufficient:
            ctrl_outcome = (
                f"**FAIL**: only {ctrl_n} usable draw(s); a sample standard deviation needs "
                "at least 2, so the control did not establish zero spread "
                "(see `## Checks` below)."
            )
        elif undefined_displayed:
            names = ", ".join(f"`{name}`" for name in failed_zero)
            ctrl_outcome = (
                f"**FAIL** ({names}): spread is undefined (non-finite σ), so the control "
                "did not establish zero spread (see `## Checks` below)."
            )
        elif zero_checks and not failed_zero and not nonzero_displayed:
            ctrl_outcome = (
                "exactly zero, so the spread reported above comes from the mismatch "
                "switch rather than solver noise or a re-randomised bias point."
            )
        elif failed_zero:
            names = ", ".join(f"`{name}`" for name in failed_zero)
            ctrl_outcome = (
                f"**FAIL** ({names}): non-zero spread with `MC_MM_SWITCH=0` "
                "(see `## Checks` below), so mismatch spread is not isolated from "
                "deterministic drift."
            )
        else:
            ctrl_outcome = (
                "non-zero spread with `MC_MM_SWITCH=0` or missing `sigma_zero` check "
                "(see `## Checks` below), so mismatch spread is not isolated from "
                "deterministic drift."
            )
        lines.append(
            f"- **MC-off control** (`{ctrl['corner_id']}`, section `{ctrl['section']}`, "
            f"N = {ctrl['parsed_samples']}): {ctrl_deck_note}. {sig} — {ctrl_outcome}"
        )

    seedb = next((p for p in r["points"] if p["role"] == "seed-check"), None)
    if seedb:
        ref_point = next(
            (p for p in r["points"] if p["corner_id"] + "_seed-b" == seedb["corner_id"]), None
        )
        seed_n = min(
            [seedb["stats"][key]["n"] for key, _ in map(_vector_key_label, seed_vectors)]
            + (
                [ref_point["stats"][key]["n"] for key, _ in map(_vector_key_label, seed_vectors)]
                if ref_point
                else []
            )
        )
        seed_insufficient = seed_n < 2
        if seed_insufficient:
            sig = "σ not estimable"
        else:
            sig = "; ".join(
                f"σ({label}) = {mv(seedb['stats'][key]['sigma'])} mV"
                for key, label in (_vector_key_label(v) for v in seed_vectors)
            )
        cross = r.get("cross_point_checks", [])
        sigma_checks = [c for c in cross if c["name"].startswith("seed_sigma_stable[")]
        sample_checks = [c for c in cross if c["name"].startswith("seed_sample_differs[")]
        failed_sigma = [c["name"] for c in sigma_checks if not c["pass"]]
        failed_sample = [c["name"] for c in sample_checks if not c["pass"]]
        if seed_insufficient:
            seed_outcome = (
                f"**FAIL** — only {seed_n} usable draw(s) at one of the two seeds; a sample "
                "standard deviation needs at least 2, so seed stability was not established "
                "(see `## Checks` below)."
            )
        elif not sigma_checks or not sample_checks:
            seed_outcome = "seed-stability checks were not emitted (see `## Checks` below)."
        elif not failed_sigma and not failed_sample:
            seed_outcome = (
                "see the seed-stability checks below: individual samples differ "
                "between seeds while σ stays within tolerance."
            )
        else:
            ref_stats = next(
                (p["stats"] for p in r["points"] if p["corner_id"] + "_seed-b" == seedb["corner_id"]),
                {},
            )
            failures: dict[str, list[str]] = {}
            for name in failed_sigma:
                vector = name.removeprefix("seed_sigma_stable[").removesuffix("]")
                ref_sigma = ref_stats.get(vector, {}).get("sigma")
                if ref_sigma == 0:
                    reason = "first-seed σ is zero, so the relative change is undefined"
                elif ref_sigma is None:
                    reason = "seed stability could not be established"
                else:
                    reason = "σ drifted outside the seed-stability tolerance"
                failures.setdefault(reason, []).append(name)
            if failed_sample:
                failures["worst-sample draw did not change between seeds"] = failed_sample
            clauses = []
            for reason, names in failures.items():
                checks = ", ".join(f"`{name}`" for name in names)
                clauses.append(f"{checks} ({reason})")
            seed_outcome = f"**FAIL** — {'. '.join(clauses)}. See `## Checks` below."
        lines.append(
            f"- **Second-seed point** (`{seedb['corner_id']}`, {seed_label}, "
            f"N = {seedb['parsed_samples']}): {sig} — {seed_outcome}"
        )
    return lines


def _display_path(path: Path) -> Path:
    try:
        return path.relative_to(REPO_DIR)
    except ValueError:
        return path


def handle_mc_dry_run(
    args,
    *,
    slug: str,
    pin,
    pdk,
    body,
    points,
    build_dir: Path,
    build_batch_groups,
    build_deck,
    control_block,
    deck_head_lines: int,
) -> bool:
    """Handle `--dry-run` for a batch-capable Monte Carlo runner.

    Returns `True` when `args.dry_run` is set (caller should `return 0`) and
    `False` otherwise. Batch dry runs build the `klt sim` requests and print
    through `batch_sim.print_mc_batch_dry_run()`; local dry runs print the
    first `deck_head_lines` lines of `points[0]`'s deck plus its control block.
    """
    if not args.dry_run:
        return False
    if args.backend == "batch":
        groups = build_batch_groups(
            pin, body, points, SPICEINIT_FILE.read_text(), build_dir / "batch", args
        )
        batch_sim.print_mc_batch_dry_run(groups, slug)
        return True
    print("\n-- deck head + control block for the first point --")
    deck = build_deck(pdk, points[0], body)
    print("\n".join(deck.splitlines()[:deck_head_lines]))
    print("...")
    print(control_block(points[0]))
    print(f"(dry run: nothing written under sim/{slug}/)")
    return True


def run_local_mc_point(
    point,
    *,
    pdk,
    body,
    build_dir: Path,
    corners_dir: Path,
    record_id: str,
    stamp,
    timeout: int,
    build_deck,
    write_log,
) -> tuple[str, int, bool, Path]:
    """Build one local MC deck, run ngspice, write its corner log, and return
    `(raw, rc, timed_out, log_path)`."""
    run_dir = build_dir / record_id / point.corner_id
    deck = build_deck(pdk, point, body)
    raw, rc, timed_out = run_ngspice(run_dir, point.corner_id, deck, timeout)
    log_path = write_log(corners_dir, point, pdk, record_id, stamp, deck, raw, rc, timed_out)
    return raw, rc, timed_out, log_path


def collect_operating_samples(
    points,
    *,
    batch: bool,
    collect_batch,
    run_local_point,
    vectors,
    operating_window: tuple[float, float],
    parse_samples=parse_samples,
    enrich=None,
) -> tuple[dict | None, Iterator[tuple[int, object, list[dict[str, float]], list[dict[str, float]]]]]:
    """Run or collect every MC point and yield `(index, point, samples, excluded)`.

    Returns `(execution, point_iter)`: batch collection runs immediately so its
    `execution` block is available up front, while local points execute lazily
    as the caller iterates and prints per-point progress.
    """
    cr = _cr()
    execution: dict | None = None
    batch_parsed: dict[str, list] = {}
    if batch:
        batch_parsed, execution = collect_batch()

    def _iter_points():
        for i, point in enumerate(points, start=1):
            if batch:
                parsed = batch_parsed[point.corner_id]
            else:
                raw, rc, timed_out, log_path = run_local_point(point)
                if rc != 0 or timed_out:
                    raise cr.HarnessError(
                        f"ngspice exit {rc}{' (timeout)' if timed_out else ''} for "
                        f"{point.corner_id}; see {_display_path(log_path)}"
                    )
                parsed = parse_samples(raw, vectors)
            if enrich is not None:
                enrich(parsed)
            if not parsed:
                raise cr.HarnessError(
                    f"no Monte Carlo samples parsed for {point.corner_id} — see the log"
                )
            samples, excluded = partition_by_window(parsed, "vout", operating_window)
            if len(samples) < 2:
                raise cr.HarnessError(
                    f"only {len(samples)} of {len(parsed)} draws for {point.corner_id} "
                    f"converged to the operating solution — nothing to compute a sigma from; "
                    f"see the log"
                )
            yield i, point, samples, excluded

    return execution, _iter_points()


def write_mc_record(
    record: dict,
    *,
    render_record,
    corners_dir: Path,
    records_dir: Path,
    record_json: Path,
    record_md: Path,
    overall: bool,
) -> int:
    """Publish raw evidence, write the JSON + Markdown record pair, print their
    paths, and return the CLI exit code (0 PASS / 2 FAIL)."""
    publish_run_evidence(corners_dir)
    records_dir.mkdir(parents=True, exist_ok=True)
    record_json.write_text(json.dumps(record, indent=2) + "\n")
    record_md.write_text(render_record(record))
    print(f"\nrecord: {_display_path(record_md)}")
    print(f"        {_display_path(record_json)}")
    return 0 if overall else 2


def run_cli(main_fn, argv: list[str] | None = None) -> None:
    """Invoke a Monte Carlo runner's `main(argv)` through `sim_common.run_cli()`
    (issue #753): a `HarnessError` becomes `error: <msg>` on stderr -- no `prog`
    prefix, which is what every Monte Carlo runner printed -- and exit code 1."""
    sim_common.run_cli(main_fn, argv)


def render_mc_checks(r: dict, *, point_label=None) -> list[str]:
    """Render the shared `## Checks` section for a Monte Carlo record.

    `point_label(p)`, if given, formats the parenthetical label after
    `` `{p['corner_id']}` ``; the default is `p['role']` (used by
    `run_amp_offset_mc.py` and `run_pnp_mismatch.py`), while
    `run_mc_untrimmed.py` appends its `config` axis.
    """
    lines = ["## Checks", ""]
    for p in r["points"]:
        label = p["role"] if point_label is None else point_label(p)
        lines.append(f"- `{p['corner_id']}` ({label}): **{'PASS' if p['pass'] else 'FAIL'}**")
        for c in p["checks"]:
            lines.append(
                f"  - {'PASS' if c['pass'] else 'FAIL'} `{c['name']}` — {c['detail']}"
            )
    for c in r["cross_point_checks"]:
        lines.append(
            f"- {'PASS' if c['pass'] else 'FAIL'} `{c['name']}` — {c['detail']}"
        )
    lines.append(f"- **Overall: {'PASS' if r['overall_pass'] else 'FAIL'}**")
    lines.append("")
    return lines


def render_mc_footer(
    r: dict, *, links: dict[str, str] | None = None, runner_path: str
) -> list[str]:
    """Render the shared `- **Links**:` / timestamp / supersedes / append-only
    footer for a Monte Carlo record.

    `links`, when passed, overrides `r["links"]` (used by `run_mc_untrimmed.py`
    after merging its dynamic `klt_yield_links`).
    """
    link_map = r["links"] if links is None else links
    lines = ["- **Links**:"]
    for key, value in link_map.items():
        lines.append(f"  - {key}: `{value}`")
    lines.append(f"- **Timestamp / author**: {r['timestamp']}, {r['author']}")
    supersedes = r["supersedes"] or "(none — first record for this claim)"
    lines.append(f"- **Supersedes**: {supersedes}")
    lines.append("")
    lines.append(
        f"Written by `{runner_path}`. Append-only: never edit this "
        "file — a correction is a new record with a `Supersedes` field (see "
        "`sim/README.md`)."
    )
    lines.append("")
    return lines
