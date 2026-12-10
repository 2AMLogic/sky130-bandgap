#!/usr/bin/env python3
"""Shared chained-resistor-array / trim-sweep helpers for the bespoke
`sim/*/run_*.py` experiment scripts that replace the core netlist's
single-device `res_high_po` cards with chained unit-instance arrays, and the
DC-temperature-sweep deck skeleton they run in (issue #788).

Follows `sim/bin/sim_common.py`'s sibling-module rule for bench families
(alongside `post_layout_common.py`, `injector_common.py` and `mc_common.py`).
Callers: `sim/res-array-resize/run_res_array_resize.py`,
`sim/res-array-head-resistance/run_res_array_head_resistance.py`,
`sim/trim-lsb-chained/run_trim_lsb_chained.py` and
`sim/trim-range-monotonicity/run_trim_sweep.py`, plus -- for `chain_lines()`
only -- `sim/tc-curvature-candidates/run_candidates.py`. Importers put
`sim/bin` on `sys.path` first. See each function's own docstring for what it
does and which issue introduced it.
"""

from __future__ import annotations

from pathlib import Path

from sim_common import _cr  # noqa: E402  (importers put sim/bin on sys.path first)


def chain_lines(
    prefix: str,
    node_lo: str,
    node_hi: str,
    segments_um: list[float],
    bulk: str,
    r_w_um: float = 1.0,
) -> list[str]:
    """N series `sky130_fd_pr__res_high_po` unit instances between two nodes.

    Reproduces the routed layout's own `bus_res_series` topology: each unit
    is a separately-contacted two-terminal device (real drawn metal+via
    between adjacent units), not a single device's internal length
    subdivision -- so this emits N distinct `X` lines, each paying the model
    card's own `rhead`/`leff` terms once, not one device with an
    N-times-longer `L`.
    """
    lines = []
    prev = node_lo
    for i, length_um in enumerate(segments_um):
        nxt = node_hi if i == len(segments_um) - 1 else f"{prefix}_n{i + 1}"
        lines.append(
            f"X{prefix}_{i} {prev} {nxt} {bulk} sky130_fd_pr__res_high_po "
            f"W={r_w_um} L={length_um} mult=1 m=1"
        )
        prev = nxt
    return lines


def r1_segments_um(n_r1: int, r_lseg_um: float) -> list[float]:
    """R1 leg unit lengths: `n_r1` coarse units of `r_lseg_um` length each."""
    return [r_lseg_um] * n_r1


# The exact single-device lines the bespoke chained-array scripts replace
# (verified present exactly once each in their base netlist snapshot before
# substitution) -- identical `XR2A`/`XR2B`/`XR1` templates in both
# `sim/res-array-resize/run_res_array_resize.py` and
# `sim/trim-lsb-chained/run_trim_lsb_chained.py` (issue #198).
TARGET_LINES = {
    "XR2A": (
        "XR2A VA VOUT VSS sky130_fd_pr__res_high_po W='r_w' "
        "L='r_lseg*n_r2+r_lseg_trim*n_r2_trim' mult=1 m=1"
    ),
    "XR2B": (
        "XR2B VB VOUT VSS sky130_fd_pr__res_high_po W='r_w' "
        "L='r_lseg*n_r2+r_lseg_trim*n_r2_trim' mult=1 m=1"
    ),
    "XR1": "XR1 VBQ VB VSS sky130_fd_pr__res_high_po W='r_w' L='r_lseg*n_r1' mult=1 m=1",
}


def r2_segments_um(
    n_r2: int,
    trim_code: int,
    trim_unit_um: float = 1.0,
    r_lseg_um: float = 5.0,
    n_r2_fine_units: int = 20,
) -> list[float]:
    """R2A/R2B leg unit lengths at a given sizing (n_r2), a DOWNWARD trim
    code, and a candidate fine-unit length.

    coarse_units * r_lseg_um + n_r2_fine_units * trim_unit_um == r_lseg_um * n_r2
    (the untrimmed leg length stays fixed at `r_lseg_um * n_r2`; only the
    coarse/fine split of it moves with `trim_unit_um`). `trim_code` <= 0;
    code 0 keeps all `n_r2_fine_units` fine units in circuit (= the
    untrimmed length).

    `trim_unit_um` defaults to 1.0, matching `res-array-resize`'s fixed fine
    unit length (its shipped `R_LSEG_TRIM_UM`); `trim-lsb-chained` passes a
    candidate value explicitly to compare fine-unit lengths (issue #106).
    `r_lseg_um`/`n_r2_fine_units` default to the values both callers'
    `R_LSEG_UM`/`N_R2_FINE_UNITS` module constants already agree on (issue
    #198 -- consolidated from the two near-identical closed-form geometry
    helpers those scripts previously defined locally).
    """
    cr = _cr()
    if trim_code > 0:
        raise cr.HarnessError(f"trim_code must be <= 0 (downward-only), got {trim_code}")
    fine_um_at_code0 = n_r2_fine_units * trim_unit_um
    coarse_um = r_lseg_um * n_r2 - fine_um_at_code0
    if coarse_um <= 0 or (coarse_um % r_lseg_um) != 0:
        raise cr.HarnessError(
            f"trim_unit_um={trim_unit_um} does not divide the fixed {r_lseg_um * n_r2:.1f} um "
            f"leg length into an integer number of {r_lseg_um} um coarse units (coarse_um="
            f"{coarse_um})"
        )
    coarse_units = int(round(coarse_um / r_lseg_um))
    active_fine = n_r2_fine_units + trim_code
    if active_fine < 0:
        raise cr.HarnessError(f"invalid decomposition at n_r2={n_r2}, trim={trim_code}")
    return [r_lseg_um] * coarse_units + [trim_unit_um] * active_fine


def substitute_chained_arrays(
    body: list[str],
    r1_seg: list[float],
    r2_seg: list[float],
    *,
    base_snapshot: Path,
) -> list[str]:
    """Replace the three `TARGET_LINES` single-device lines in `body` with
    chained unit-instance arrays at the explicit `r1_seg`/`r2_seg` unit
    lengths (issue #617 -- factored out of `substitute_arrays` so callers
    with their own segment lists, e.g. the head-resistance bench's
    layout-transcribed geometry, share the same replacement loop and
    missing-card diagnostics).

    `base_snapshot` is included in the "missing expected line" error message
    only -- callers pass their own `BASE_SNAPSHOT` constant so the error
    still names the exact netlist snapshot involved.
    """
    cr = _cr()
    out: list[str] = []
    found: set[str] = set()
    for line in body:
        stripped = line.strip()
        replaced = False
        for key, target in TARGET_LINES.items():
            if stripped == target:
                if key in found:
                    raise cr.HarnessError(f"{key} line appears more than once in base body")
                found.add(key)
                if key == "XR2A":
                    out.extend(chain_lines("R2A", "VA", "VOUT", r2_seg, "VSS"))
                elif key == "XR2B":
                    out.extend(chain_lines("R2B", "VB", "VOUT", r2_seg, "VSS"))
                elif key == "XR1":
                    out.extend(chain_lines("R1", "VBQ", "VB", r1_seg, "VSS"))
                replaced = True
                break
        if not replaced:
            out.append(line)
    missing = set(TARGET_LINES) - found
    if missing:
        raise cr.HarnessError(
            f"expected line(s) for {sorted(missing)} not found exactly once in {base_snapshot}"
        )
    return out


def substitute_arrays(
    body: list[str],
    n_r1: int,
    n_r2: int,
    trim_code: int,
    trim_unit_um: float = 1.0,
    *,
    base_snapshot: Path,
    r_lseg_um: float = 5.0,
) -> list[str]:
    """Replace the three `TARGET_LINES` single-device lines in `body` with
    chained unit-instance arrays at the sizing given by `n_r1`/`n_r2`/
    `trim_code` (issue #198 -- consolidated from the two
    byte-for-byte-identical (module constants aside) copies this function
    previously had in `run_res_array_resize.py` and
    `run_trim_lsb_chained.py`); the replacement loop itself lives in
    `substitute_chained_arrays()`.
    """
    return substitute_chained_arrays(
        body,
        r1_segments_um(n_r1, r_lseg_um),
        r2_segments_um(n_r2, trim_code, trim_unit_um),
        base_snapshot=base_snapshot,
    )


def dc_temp_sweep_control() -> list[str]:
    """The DC-temperature-sweep-and-vref-TC-measurement `.control` block
    shared by every bespoke chained-array script (`dc temp -40 125 11`,
    `meas dc vref27`, and the five `let`/`print meas_*` lines) -- extracted
    out of `build_deck()` so `trim-range-monotonicity/run_trim_sweep.py`'s
    otherwise-private `build_deck()` can reuse it too (issue #152)."""
    return [
        ".control",
        "save all",
        "dc temp -40 125 11",
        "meas dc vref27 FIND v(vref) AT=27",
        "let vspan = 165",
        "let meas_vref_27 = vref27",
        "let meas_vref_min = minimum(v(vref))",
        "let meas_vref_max = maximum(v(vref))",
        "let meas_tc_ppm = (maximum(v(vref))-minimum(v(vref)))/(vref27*vspan)*1e6",
        "let meas_n_temp_points = length(v(vref))",
        "print meas_vref_27",
        "print meas_vref_min",
        "print meas_vref_max",
        "print meas_tc_ppm",
        "print meas_n_temp_points",
        "quit",
        ".endc",
        ".end",
        "",
    ]


def build_deck(
    slug: str,
    script_name: str,
    pdk,
    process: str,
    supply_v: float,
    body: list[str],
    *,
    label: str | None = None,
) -> str:
    """Assemble the DC-temperature-sweep-and-vref-TC-measurement deck skeleton
    shared by the bespoke chained-array scripts (`dc temp -40 125 11`,
    `meas dc vref27`, and the five `let`/`print meas_*` lines).

    `label` replaces `{slug}` in the leading comment line only, so a runner
    that builds more than one deck (the head-resistance bench's Phase A and
    Phase B) can tell them apart while `generated by sim/{slug}/{script_name}`
    still names the real script (issue #788)."""
    head = [
        f"* {label or slug} deck (process={process}, supply={supply_v}) -- "
        f"generated by sim/{slug}/{script_name}, do not edit",
        ".option wnflag=1 reltol=1e-6 vntol=1e-9 abstol=1e-15",
        f".param vsup={supply_v}",
        f'.lib "{pdk.lib_file}" {process}',
    ]
    return "\n".join(head + body + dc_temp_sweep_control())
