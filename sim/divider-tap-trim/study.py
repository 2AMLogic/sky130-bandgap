#!/usr/bin/env python3
"""Grade the divider-tap trim from its committed batch records (issue #1031).

No simulation. Reads the two full-matrix records of `run_divider_tap_trim.py`
(pin at code 0 and at code -1, which together carry all 53 codes at 15
corners), any pin-check records, the #1029 reference record and the archived
stock records, and writes one derived study record.

    study.py A.json B.json --pin-check P.json [P.json ...]
    study.py A.json B.json --pin-check P.json --print    # write nothing

`--pin-check` may also be repeated; every file given is used.

Exit 0 when every DR-005 and DR-002 check passes on complete evidence, 2 when
one fails or evidence is incomplete.
"""

import argparse
import json
import math
import re
import shlex
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SIM = HERE.parent
REPO = SIM.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(SIM / "trim-lsb-chained"))

import run_divider_tap_trim as tap
import run_trim_lsb_chained as chained
import stock_r2_trim_tc as stock

from batch_sim import sha256_file
from sim_common import new_record_id

REFERENCE = (SIM / "tc-curvature-candidates/records"
             / "20270101-151754-bd32e103-renull-divider-output-voltage-tc.json")
POST_LAYOUT = SIM / "output-voltage-tc-post-layout/records/20261227-191637-333be490.json"
PROBES = HERE / "probes"
SAMPLES = len(tap.screen.TEMP_GRID)
SPAN_C = 165.0
# Sweep-wide extremes the bench records beside the 16 samples they are taken over.
SWEEP_WIDE = (("va_min", "va", min), ("vb_max", "vb", max), ("vbq_min", "vbq", min),
              ("loop_gap_max", "loop_gap", max))
# The supply-current summaries, as the same 16 samples give them.
CURRENTS = (("iq_peak_ua", max), ("iq_floor_ua", min), ("iq_cold_ua", lambda iq: iq[0]),
            ("iq_27_ua", lambda iq: at_27(iq[6], iq[7])), ("iq_hot_ua", lambda iq: iq[-1]))
# One reading carries the solver's relative tolerance (reltol = 1e-6 of about
# 1.2 V) and half a digit of the seven klt reports. A box TC has two extremes;
# a difference of two box TCs has four. Two readings of one solution differ by
# the reporting alone (the margin is for binary rounding).
HALF_DIGIT_V = 0.5e-6
READING_V = 1.2e-6 + HALF_DIGIT_V
VOLTAGE_DIFF_V = 2 * READING_V
REPORTING_V = 2 * HALF_DIGIT_V + 1e-12
REPORTING_UA = 1e-5 + 1e-11  # the same two half digits on a current of 10 to 100 uA
RESOLUTION_PPM = 4 * READING_V / (1.2 * SPAN_C) * 1e6
# DR-026's footprint of one 5 um unit and its remaining layout headroom (um2).
UNIT_UM2 = 75.58 * 13.60 / 98
HEADROOM_UM2 = 2972.972
R_HEAD_END = 379.705  # ohm per res_high_po instance at W = 1 um (DR-003)
R_PER_UM = 324.827    # ohm per um of drawn length
SPAN_NEED_V = {"dr002": chained.SPAN_MARGIN_TARGET * chained.WORST_CASE_3SIGMA_DR002_V,
               "current": chained.SPAN_MARGIN_TARGET * chained.WORST_CASE_3SIGMA_CURRENT_V}
STEP_BOUND_V = chained.LSB_COMFORTABLE_FRACTION * chained.SPEC_WINDOW_HALF_V


def unit_ohm(length_um):
    return R_HEAD_END + R_PER_UM * length_um


def finite(data):
    """JSON data with each NaN or infinity replaced by None: not a measurement."""
    if isinstance(data, dict):
        return {k: finite(v) for k, v in data.items()}
    if isinstance(data, list):
        return [finite(v) for v in data]
    return None if isinstance(data, float) and not math.isfinite(data) else data


def finite_record(record):
    return record | {"corners": [c | {"measurements": finite(c["measurements"])} for c in record["corners"]]}


def reading_problem(row):
    """Why a sweep's 27 C value and extremes cannot give a box TC, or None."""
    v_27, v_min, v_max = row["tap_27"], row["tap_min"], row["tap_max"]
    if None in (v_27, v_min, v_max):
        return "has no reading"
    if v_27 <= 0:
        return "is not positive at 27 C"
    if v_min > v_max:  # one vector read twice: no rounding can invert them
        return f"reads a sweep minimum of {v_min:.6f} V above its maximum of {v_max:.6f} V"
    if max(v_min - v_27, v_27 - v_max) > REPORTING_V:
        return f"reads {v_27:.6f} V at 27 C, outside its sweep minimum {v_min:.6f} V and maximum {v_max:.6f} V"
    return None


def box_tc(row):
    if reading_problem(row):
        return None
    return (row["tap_max"] - row["tap_min"]) / (row["tap_27"] * SPAN_C) * 1e6


def values(corner):
    return {m["name"]: m["value"] for m in corner["measurements"]}


def key(corner):
    return corner["process"], round(corner["supply_v"], 2)


def record_problems(record):
    """Evidence failures shared by the record's corners. A measured limit
    failure also clears overall_pass, but leaves the trim data usable."""
    execution = record["execution"]
    problems = list(record.get("overall_blockers") or [])
    problems.extend(execution.get("blockers") or [])
    if execution.get("remote_pdk_matches_pin") is False:
        problems.append("remote PDK differs from the pinned library")

    # Preserve the batch verdict and also catch a stale pass on a flat matrix.
    checks = record.get("spread_checks") or []
    if not checks:
        problems.append("missing corner spread checks")
    exp = tap.cr.load_experiment(SIM / tap.BENCH)
    for check in checks + tap.cr.spread_checks(exp, record["corners"]):
        if not check.get("pass"):
            reason = check.get("reason") or "corner coverage unverified"
            problems.append(f"{check['measurement']} spread check failed ({reason})")
    return list(dict.fromkeys(problems))


def sample_problems(sample, temp, supply):
    """The shared branch checks on one sample, as `(failed checks, conflicts)`.
    They read the loop and VBE gaps from fields of their own, so run them again
    on the gaps the node voltages give, and report any gap that differs."""
    check = tap.CHECK
    versions, conflicts = [sample], []
    va, vb, vbq = (sample[k] for k in ("va", "vb", "vbq"))
    if None not in (va, vb, vbq):  # a missing node already fails `rails`
        derived = {"loop_gap": abs(va - vb), "vbe_gap": va - vbq}
        versions.append(sample | derived)
        conflicts = [f"{name} at {temp} C is recorded as {sample[name] * 1e3:.4f} mV, "
                     f"but the node voltages give {gap * 1e3:.4f} mV"
                     for name, gap in derived.items()
                     if sample[name] is not None and abs(sample[name] - gap) > REPORTING_V]
    failed = [name for version in versions for name in
              tap.screen.qualify.branch_checks(version, supply, check["head"], check["nodes"])["failed"]]
    return list(dict.fromkeys(failed)), conflicts


def sweep_wide_problems(v, samples):
    """The sweep-wide extremes and current summaries against the samples, and
    the branch limits on the recorded loop-gap maximum and current minimum.
    A missing current summary costs only its own reference difference."""
    out = []
    for name, node, pick in SWEEP_WIDE:
        got, sampled = v.get(name), [sample[node] for sample in samples]
        if got is None:
            out.append(f"{name} has no reading")
        elif None not in sampled and abs(got - pick(sampled)) > REPORTING_V:
            out.append(f"{name} is recorded as {got * 1e3:.4f} mV, but the samples give {pick(sampled) * 1e3:.4f} mV")
    gap, limit = v.get("loop_gap_max"), tap.screen.qualify.LOOP_GAP_MAX_V
    if gap is not None and gap > limit:
        out.append(f"loop_gap_max is {gap * 1e3:.4f} mV, over the {limit * 1e3:g} mV loop_balanced limit")
    iq = [sample["iq_ua"] for sample in samples]
    if None not in iq:  # a missing sample already fails `supply_delivers`
        for name, pick in CURRENTS:
            got = v.get(name)
            if got is not None and abs(got - pick(iq)) > REPORTING_UA:
                out.append(f"{name} is recorded as {got:.5f} µA, but the samples give {pick(iq):.5f} µA")
    floor = v.get("iq_floor_ua")
    if floor is not None and floor <= 0:
        out.append(f"iq_floor_ua is {floor:.5f} µA, which fails supply_delivers")
    return out


def chain_problems(v, state, samples):
    """One current flows down the divider, so at every temperature its nodes
    rise from VSS through the codes to the regulated node. The sweep minimum,
    maximum and 27 C value keep that order, whatever the unit resistances."""
    out = []
    core = [sample["vcore"] for sample in samples]
    for temp, sample in zip(tap.screen.TEMP_GRID, samples, strict=True):
        vref, source = sample["vref"], sample["vcore"]
        if None not in (vref, source) and not -REPORTING_V <= vref <= source + REPORTING_V:
            out.append(f"the VREF pin at {temp} C reads {vref:.6f} V, outside 0 V to the regulated "
                       f"node's {source:.6f} V")
    nodes = [("VSS", {"tap_27": 0.0, "tap_min": 0.0, "tap_max": 0.0})]
    nodes += [(f"code {code:+d}", row) for code, row in sorted(tap_readings(v, state).items())
              if not reading_problem(row)]  # an invalid reading is reported by its code
    if None not in core:  # an incomplete sweep is reported by the caller's checks
        nodes.append(("the regulated node", {"tap_27": at_27(core[6], core[7]),
                                             "tap_min": min(core), "tap_max": max(core)}))
    for (low, below), (high, above) in zip(nodes, nodes[1:]):
        for field, label in (("tap_min", "sweep minimum"), ("tap_27", "27 C value"), ("tap_max", "sweep maximum")):
            if below[field] - above[field] > REPORTING_V:
                out.append(f"{low} has a {label} of {below[field]:.6f} V, above the {above[field]:.6f} V "
                           f"of {high}, the next node up the divider")
    return out


def read_corner(record, process, supply):
    """Return a single corner's measurements and any evidence failures."""
    found = [c for c in record["corners"] if key(c) == (process, round(supply, 2))]
    if len(found) != 1:
        return {}, [f"expected one corner in the record, found {len(found)}"]
    corner = found[0]
    v = values(corner)
    out = []
    if corner.get("timed_out"):
        out.append("timed out")
    if (corner.get("batch") or {}).get("failure"):
        out.append(f"batch failure: {corner['batch']['failure']}")
    # Keep reported failures even if a replay of the raw vectors now passes.
    point = corner.get("operating_point") or {}
    off = list(point.get("off_branch") or [])
    if not off:
        summary = next((m for m in corner["measurements"] if m["name"] == "samples_on_branch"), {})
        if point.get("on_branch") != SAMPLES or summary.get("value") != SAMPLES or not summary.get("pass"):
            out.append(summary.get("reason") or f"operating point not recorded for all {SAMPLES} samples")
    samples = tap.screen.qualify.record_samples(corner, record.get("direction", "forward"), tap.CHECK["nodes"])
    for temp, sample in zip(tap.screen.TEMP_GRID, samples, strict=True):
        failed, conflicts = sample_problems(sample, temp, supply)
        out.extend(conflicts)
        if failed:
            off.append({"temperature_c": temp, "failed": failed})
    # The pin's summary and its samples are one vector read twice.
    vref = [sample["vref"] for sample in samples]
    if None not in vref:  # a missing sample already fails `rails`
        sweep = {"tap_27": at_27(vref[6], vref[7]), "tap_min": min(vref), "tap_max": max(vref)}
        compare_reading("the VREF pin", pin_reading(v), sweep | {"tc_ppm": box_tc(sweep)}, out, "its own samples")
    out.extend(sweep_wide_problems(v, samples))
    out.extend(chain_problems(v, record["ladder"]["state"], samples))
    for sample in off:
        out.append(f"off the operating point at {sample['temperature_c']} C ({', '.join(sample['failed'])})")
    if v.get("n_temp_points") != SAMPLES:
        out.append(f"the sweep did not return {SAMPLES} points")
    return v, list(dict.fromkeys(out))


def tap_readings(v, state):
    """{code: tap_27 / tap_min / tap_max / tc_ppm} for the codes one deck carries."""
    out = {}
    for code in tap.state_codes(state):
        tag = tap.code_tag(code)
        row = {"tap_27": v.get(f"tap27_{tag}"), "tap_min": v.get(f"tapmin_{tag}"),
               "tap_max": v.get(f"tapmax_{tag}")}
        out[code] = row | {"tc_ppm": box_tc(row)}
    return out


def compare_reading(label, row, node, problems, against="the full-matrix tap"):
    """Compare two readings of one sweep within the bench resolution."""
    voltages = ("tap_27", "tap_min", "tap_max")
    problem = reading_problem(row) or (row["tc_ppm"] is None and "has no reading")
    if node["tc_ppm"] is None:
        problem = problem or f"has no valid reading of {against} to compare"
    if problem:
        problems.append(f"{label} {problem}")
        return None
    dv = max(abs(row[k] - node[k]) for k in voltages)
    dtc = abs(row["tc_ppm"] - node["tc_ppm"])
    if dv > VOLTAGE_DIFF_V or dtc > RESOLUTION_PPM:
        problems.append(f"{label} disagrees with {against} by "
                        f"{dv * 1e6:.2f} µV and {dtc:.4f} ppm/°C")
    return dv * 1e6, dtc


def pin_reading(v):
    return {"tap_27": v.get("vref_27"), "tap_min": v.get("vref_min"),
            "tap_max": v.get("vref_max"), "tc_ppm": v.get("tc_ppm")}


def at_27(v_26, v_37):
    return v_26 + (v_37 - v_26) / 11


def vcore_27(v):
    return at_27(v["vcore_s6"], v["vcore_s7"])


def merge(records):
    """One entry per (process, supply): every code, and what is wrong with it."""
    by_state = {r["ladder"]["state"]: r for r in records}
    pins = {s: r["ladder"].get("pin_code") for s, r in by_state.items()}
    if pins != {"a": 0, "b": -1} or len(records) != 2:
        raise ValueError("need one state-a record (pin 0) and one state-b record (pin -1)")
    blockers = [f"state {state}: {p}" for state, rec in by_state.items() for p in record_problems(rec)]
    lo, hi = chained.VREF_SANITY_V
    corners = {}
    for supply in tap.SUPPLIES:
        for process in tap.PROCESSES:
            entry = {"process": process, "supply_v": supply, "codes": {}, "problems": blockers.copy()}
            peaks = {}
            for state, record in by_state.items():
                v, issues = read_corner(record, process, supply)
                entry["codes"].update(tap_readings(v, state))
                pin_code = pins[state]
                node = entry["codes"][pin_code]
                if node["tc_ppm"] is not None:
                    compare_reading(f"pin {pin_code:+d}", pin_reading(v), node, issues)
                core = [v.get(f"vcore_s{i}") for i in range(SAMPLES)]
                if None in core:
                    issues.append("incomplete regulated-node sweep")
                else:
                    peaks[state] = max(core)
                    if pin_code == 0:
                        entry["code0_pin"] = {k: v.get(k) for k in ("vref_27", "tc_ppm", "iq_27_ua", "iq_peak_ua")}
                        entry["code0_pin"]["vcore_27"] = vcore_27(v)
                entry["problems"].extend(f"state {state}: {p}" for p in issues)
            # Keep the archived peak summary, but test each deck before a
            # healthy peak can hide a low one. This is a measured DR-002 failure.
            entry["vcore_max"] = max(peaks.values(), default=None)
            failed = {state: peak for state, peak in peaks.items() if not lo <= peak <= hi}
            if failed:
                entry["regulation_failures"] = failed
            base = entry["codes"][0]["tc_ppm"]
            for c, row in entry["codes"].items():
                problem = reading_problem(row)
                if problem:
                    entry["problems"].append(f"code {c:+d} {problem}")
                row["dtc_ppm"] = None if None in (row["tc_ppm"], base) else row["tc_ppm"] - base
            corners[f"{process}_{supply:.2f}v"] = entry
    return corners


def dr002_checks(corners):
    """DR-002's engineering criteria on this ladder. Regulation is read on the
    regulated node, which every tap divides. The mean downward step divides
    the span by the ladder's own 26 downward intervals."""
    checks = []
    names = ("regulation", "monotonic", "span_covers_3sigma_dr002",
             "span_covers_3sigma_current", "mean_step")
    lo, hi = chained.VREF_SANITY_V
    for cid, entry in corners.items():
        if entry["problems"]:
            checks += [{"name": f"{n}[{cid}]", "pass": False,
                        "detail": "UNGRADED: " + "; ".join(entry["problems"])} for n in names]
            continue
        v = {c: entry["codes"][c]["tap_27"] for c in tap.CODES}
        steps = [v[c + 1] - v[c] for c in tap.CODES[:-1]]
        span = v[0] - v[-tap.MAX_CODE]
        mean = span / tap.MAX_CODE
        failed = entry.get("regulation_failures", {})
        if failed:
            detail = ", ".join(f"state {state} peaks at {peak:.6f} V" for state, peak in failed.items())
            detail += f", outside {lo:.2f}-{hi:.2f} V"
        else:
            detail = (f"all {SAMPLES} samples of both decks at the operating point; regulated node "
                      f"peaks at {entry['vcore_max']:.6f} V, inside {lo:.2f}-{hi:.2f} V")
        checks += [
            {"name": f"regulation[{cid}]", "pass": not failed, "detail": detail},
            {"name": f"monotonic[{cid}]", "pass": min(steps) > 0,
             "detail": f"tap at 27 C over {len(v)} codes: smallest step {min(steps) * 1e3:.4f} mV, "
                       f"largest {max(steps) * 1e3:.4f} mV"},
            {"name": f"span_covers_3sigma_dr002[{cid}]", "pass": span >= SPAN_NEED_V["dr002"],
             "detail": f"downward span {span * 1e3:.3f} mV, required >= {SPAN_NEED_V['dr002'] * 1e3:.4f} mV"},
            {"name": f"span_covers_3sigma_current[{cid}]", "pass": span >= SPAN_NEED_V["current"],
             "detail": f"downward span {span * 1e3:.3f} mV, required >= {SPAN_NEED_V['current'] * 1e3:.4f} mV"},
            {"name": f"mean_step[{cid}]", "pass": mean <= STEP_BOUND_V,
             "detail": f"mean downward step = span / {tap.MAX_CODE} = {mean * 1e3:.4f} mV, "
                       f"required <= {STEP_BOUND_V * 1e3:.3f} mV"},
        ]
    return checks


def pin_checks(corners, pin_records):
    """A deck with the pin on another code against the chain node that carries
    that code in the full-matrix deck. Flag affected corners before grading."""
    out = []
    for record in pin_records:
        state, pin_code = record["ladder"]["state"], record["ladder"]["pin_code"]
        if pin_code not in tap.state_codes(state):
            raise ValueError(f"pin code {pin_code} is inconsistent with state {state}")
        blockers = record_problems(record)
        diffs, problems, pin_rows = [], blockers.copy(), []
        # Visit the requested points even if a result never arrived.
        for process, _, supply in record["matrix"]["points"]:
            cid = f"{process}_{supply:.2f}v"
            v, issues = read_corner(record, process, supply)
            codes = corners[cid]["codes"]
            for code, row in tap_readings(v, state).items():
                diff = compare_reading(f"code {code:+d}", row, codes[code], issues)
                if diff is not None:
                    diffs.append(diff)
            # The pin's own measurements are independent of the per-code
            # fields. Keep the table's maxima like-for-like (tap vs tap).
            pin, node = pin_reading(v), codes[pin_code]
            compare_reading(f"pin {pin_code:+d}", pin, node, issues)
            problems.extend(f"{cid}: {p}" for p in issues)
            corners[cid]["problems"].extend(f"pin check {record['record_id']}: {p}" for p in blockers + issues)
            pin_rows.append({"corner_id": cid, "pin_27": pin["tap_27"],
                             "pin_tc_ppm": pin["tc_ppm"], "node_27": node["tap_27"],
                             "node_tc_ppm": node["tc_ppm"]})
        out.append({"record_id": record["record_id"], "state": state, "pin_code": pin_code,
                    "corners": len(pin_rows), "readings_compared": len(diffs),
                    "worst_dv_uv": max((dv for dv, _ in diffs), default=None),
                    "worst_dtc_ppm": max((dtc for _, dtc in diffs), default=None),
                    "pin": pin_rows, "problems": problems})
    return out


def reference_delta(corners, reference=REFERENCE):
    """Code 0 of the proposal against the #1029 reference at the same corner."""
    def delta(a, b, scale=1):
        return None if a is None or b is None else (a - b) * scale

    ref = {key(c): values(c) for c in json.loads(reference.read_text())["corners"]
           if c["temperature_c"] == tap.OUTER_TEMP_C}
    rows = {}
    for cid, entry in corners.items():
        pin = entry.get("code0_pin")
        r = ref[(entry["process"], round(entry["supply_v"], 2))]
        if entry["problems"] or not pin:
            rows[cid] = None
            continue
        rows[cid] = {
            "dv27_mv": delta(pin["vref_27"], r.get("vref_27"), 1e3),
            "dtc_ppm": delta(pin["tc_ppm"], r.get("tc_ppm")),
            "dvcore27_uv": delta(pin["vcore_27"], vcore_27(r), 1e6),
            "diq27_na": delta(pin["iq_27_ua"], r.get("iq_27_ua"), 1e3),
            "diq_peak_na": delta(pin["iq_peak_ua"], r.get("iq_peak_ua"), 1e3),
        }
    return rows


def ladder():
    r = unit_ohm(tap.UNIT_UM)
    r1 = 7 * r
    r2 = (tap.screen.RENULL_R2_UNITS["coarse"] * r
          + tap.screen.RENULL_R2_UNITS["fine"] * unit_ohm(0.5))
    units = tap.SERIES_UNITS + 4
    chain = (tap.SERIES_UNITS + 0.5) * r
    ref_units = tap.SERIES_UNITS
    r_out = {c: chain * tap.ratio(c) * (1 - tap.ratio(c)) for c in (tap.MAX_CODE, 0, -tap.MAX_CODE)}
    return {
        "unit": {"device": "sky130_fd_pr__res_high_po", "w_um": 1.0, "l_um": tap.UNIT_UM, "ohm": r},
        "units": {"series": tap.SERIES_UNITS, "pairs": 2, "total": units, "reference": ref_units},
        "chain_ohm": chain, "reference_chain_ohm": ref_units * r,
        "chain_current_change": ref_units / (tap.SERIES_UNITS + 0.5) - 1,
        "codes": {"first": tap.CODES[0], "last": tap.CODES[-1], "count": len(tap.CODES),
                  "half_steps": tap.HALF_STEPS, "code0_ratio": tap.ratio(0),
                  "reference_ratio": tap.screen.DIVIDER_UNITS[1] / ref_units},
        "core": {"r1_ohm": r1, "r2_ohm": r2, "K": r2 / r1},
        "tap_output_ohm": {str(c): v for c, v in r_out.items()},
        "area_um2": {"unit": UNIT_UM2, "ladder": units * UNIT_UM2, "reference": ref_units * UNIT_UM2,
                     "extra_r2_coarse": 12 * UNIT_UM2, "extra_r2_fine_at_most": 4 * UNIT_UM2,
                     "headroom": HEADROOM_UM2},
    }


def probe(name):
    """27 C tap and core voltages and box TC from one committed probe output."""
    text = (PROBES / f"{name}.ngspice.out").read_text()
    get = lambda label: float(re.search(rf"^{re.escape(label)} = (\S+)$", text, re.M).group(1))
    return {"vref_27": get("vref27"), "vcore_27": get("vcore27"),
            "tc_ppm": get("(maximum(v(vref))-minimum(v(vref)))/(vref27*165)*1e6")}


def metal_stage_k():
    """Sizing of a one-time metal K adjustment: a calculation on the archived
    stock and post-layout records plus five single-corner probes of the #1029
    core. One increment is one 0.5 um fine unit in each R2 leg."""
    fine, coarse = unit_ohm(0.5), unit_ohm(5)
    results = json.loads(stock.SOURCE.read_text())["results"]
    post = {key(c): values(c) for c in json.loads(POST_LAYOUT.read_text())["corners"]}
    rows = []
    for supply in tap.SUPPLIES:
        for process in tap.PROCESSES:
            r0, r16 = (results[f"chained|{process}|{supply}|{c}"] for c in (0, -16))
            step_mv = (r0["vref_27"] - r16["vref_27"]) / 16 * 1e3
            dtc = (r16["tc_ppm"] - r0["tc_ppm"]) / 16
            pl = post[(process, round(supply, 2))]
            shift_mv = (pl["vref_27"] - r0["vref_27"]) * 1e3
            rows.append({
                "corner_id": f"{process}_{supply:.2f}v", "step_mv": step_mv, "dtc_per_unit_ppm": dtc,
                "shift_mv": shift_mv, "tc_schematic_ppm": r0["tc_ppm"], "tc_post_layout_ppm": pl["tc_ppm"],
                "tc_drop_ppm": r0["tc_ppm"] - pl["tc_ppm"],
                "units_from_vref": shift_mv / step_mv,
                "units_from_tc": (r0["tc_ppm"] - pl["tc_ppm"]) / dtc,
            })
    span = lambda k: [min(r[k] for r in rows), max(r[k] for r in rows)]
    near = {k: probe(f"k_{n}") for k, n in ((-7, "m7"), (-1, "m1"), (0, "p0"), (1, "p1"), (7, "p7"))}
    null = near[0]["tc_ppm"]
    per_unit = {"down_1": near[-1]["tc_ppm"] - null, "up_1": near[1]["tc_ppm"] - null,
                "down_1_to_7": (near[-7]["tc_ppm"] - near[-1]["tc_ppm"]) / 6,
                "up_1_to_7": (near[7]["tc_ppm"] - near[1]["tc_ppm"]) / 6}
    worst_unit = max(per_unit.values())

    def below_null(units):
        """Box TC above the null, `units` fine units low in K: linear between the probes."""
        if units <= 1:
            return per_unit["down_1"] * units
        return per_unit["down_1"] + per_unit["down_1_to_7"] * (units - 1)

    gap = [r["units_from_vref"] - r["units_from_tc"] for r in rows]
    return {
        "fine_ohm": fine, "coarse_ohm": coarse, "fine_head_end_share": R_HEAD_END / fine,
        "fine_over_coarse": fine / coarse, "dk_per_unit": fine / (7 * coarse),
        "stock": {"step_mv": span("step_mv"), "dtc_per_unit_ppm": span("dtc_per_unit_ppm")},
        "post_layout": {"shift_mv": span("shift_mv"), "units_from_vref": span("units_from_vref"),
                        "units_from_tc": span("units_from_tc"), "units_gap": [min(gap), max(gap)],
                        "tc_drop_ppm": span("tc_drop_ppm"),
                        "tc_ppm": span("tc_post_layout_ppm")},
        "renulled_core_tt_3v3": {
            "probes": {str(k): v for k, v in near.items()}, "dtc_per_unit_ppm": per_unit,
            "core_step_mv": (near[1]["vcore_27"] - near[-1]["vcore_27"]) / 2 * 1e3,
            "tc_at_plus_7_ppm": near[7]["tc_ppm"], "tc_correction_ppm": near[7]["tc_ppm"] - null,
            "residual_half_unit_ppm": max(per_unit["down_1"], per_unit["up_1"]) / 2,
            "residual_over_correction_ppm": [below_null(min(gap)), below_null(max(gap))],
        },
        "goal_ppm_per_increment": 2.0,
        "ohm_for_goal_at_stock": fine * 2.0 / max(r["dtc_per_unit_ppm"] for r in rows),
        "ohm_for_goal_off_null": fine * 2.0 / worst_unit,
        "three_fine_in_parallel_ohm": fine / 3,
        "per_corner": rows,
    }


def grade(records, pin_records):
    corners = merge([finite_record(r) for r in records])
    pins = pin_checks(corners, [finite_record(r) for r in pin_records])
    results = {("divider-tap", e["process"], e["supply_v"], code):
               {"vref_27": None if e["problems"] else row["tap_27"]}
               for e in corners.values() for code, row in e["codes"].items()}
    dr005 = chained.qualify_dr005(results, config="divider-tap", codes=tap.CODES)
    checks = dr002_checks(corners)
    graded = [(abs(row["dtc_ppm"]), cid, code) for cid, e in corners.items() if not e["problems"]
              for code, row in e["codes"].items()]
    worst = max(graded, default=None)
    incomplete = sorted(cid for cid, e in corners.items() if e["problems"])
    tc_all = [row["tc_ppm"] for e in corners.values() if not e["problems"] for row in e["codes"].values()]
    study = {
        "ladder": ladder(),
        "corners": corners,
        "n_corners": len(corners), "n_codes": len(tap.CODES),
        "n_readings": sum(1 for e in corners.values() for r in e["codes"].values() if r["tc_ppm"] is not None),
        "incomplete_corners": incomplete,
        "tc_ppm_range": [min(tc_all), max(tc_all)] if tc_all else None,
        "dtc": {
            "worst_abs_ppm": worst and {"value": worst[0], "corner_id": worst[1], "code": worst[2]},
            "resolution_ppm": RESOLUTION_PPM,
            "resolution_basis": "four extremes of two box TCs, each reading good to the solver's reltol "
                                "(1e-6 of 1.2 V = 1.2 uV) plus half of klt's seventh digit (0.5 uV): "
                                "4 x 1.7 uV / (1.2 V x 165 degC)",
            "resolved": worst[0] > RESOLUTION_PPM if worst else None,
        },
        "dr005": dr005,
        "dr002": {"checks": checks, "overall_pass": all(c["pass"] for c in checks),
                  "down_intervals": tap.MAX_CODE},
        "pin_checks": pins,
        "reference_delta": reference_delta(corners),
        "stock_r2_trim": {k: v["mean_dtc_per_down_step_ppm"]
                          for k, v in stock.comparison()["processes"].items()},
        "metal_stage_k": metal_stage_k(),
    }
    study["evidence_complete"] = not incomplete and not any(p["problems"] for p in pins)
    study["overall_pass"] = (study["evidence_complete"] and dr005["overall"] == "PASS"
                             and study["dr002"]["overall_pass"])
    return study


def codes_csv(study):
    """Every code at every corner: the per-code evidence in one flat file."""
    lines = ["corner,code,state,units_above_tap,tap_min_v,tap_27_v,tap_max_v,tc_ppm,dtc_ppm"]
    for cid, entry in study["corners"].items():
        for code in tap.CODES:
            row = entry["codes"][code]
            state, j = tap.position(code)
            cells = [cid, code, state, j] + [
                "" if row[k] is None else repr(row[k])
                for k in ("tap_min", "tap_27", "tap_max", "tc_ppm", "dtc_ppm")
            ]
            lines.append(",".join(str(c) for c in cells))
    return "\n".join(lines) + "\n"


def span(values, fmt=".2f", scale=1.0):
    lo, hi = min(values) * scale, max(values) * scale
    return f"{lo:{fmt}}" if f"{lo:{fmt}}" == f"{hi:{fmt}}" else f"{lo:{fmt}} to {hi:{fmt}}"


def number(value, fmt):
    return "n/a" if value is None else format(value, fmt)


def render(study):
    corners, lad, dtc = study["corners"], study["ladder"], study["dtc"]
    q, k = study["dr005"], study["metal_stage_k"]
    req, done = q["requirements"], {c: e for c, e in corners.items() if not e["problems"]}
    stock_steps = study["stock_r2_trim"]
    worst = dtc["worst_abs_ppm"]
    out = [
        f"# Divider-tap trim study ({study['record_id']})",
        "",
        "Issue #1031. A derived record: it grades the committed batch records listed under "
        "\"Sources and replay\" and runs no simulation. The proposal itself is in "
        "[`../README.md`](../README.md).",
        "",
        "## Result",
        "",
    ]
    if worst:
        verb = "above" if dtc["resolved"] else "below"
        out += [
            f"**The largest change in box TC from code 0 over "
            f"{study['n_codes']} codes and {len(done)} graded corners is {worst['value']:.4f} ppm/°C "
            f"(code {worst['code']:+d}, `{worst['corner_id']}`), {verb} the "
            f"{dtc['resolution_ppm']:.3f} ppm/°C this bench resolves.** Box TC is "
            f"{span(study['tc_ppm_range'], '.2f')} ppm/°C over those readings. The DR-002 "
            f"trim on R2 moves the stock core's box TC by {span(stock_steps.values(), '+.2f')} "
            "ppm/°C per code.",
            "",
        ]
    verdict = {"PASS": "meets", "FAIL": "does not meet", "INSUFFICIENT_EVIDENCE": "cannot be graded on"}
    out += [
        f"**The ladder {verdict[q['overall']]} the range, step and coverage limits of the DR-005 "
        f"trim row at schematic level, and "
        f"{'passes' if study['dr002']['overall_pass'] else 'does not pass'} the DR-002 engineering "
        f"checks.** Evidence is {'complete' if study['evidence_complete'] else 'INCOMPLETE'} "
        f"with {study['n_readings']} of {study['n_corners'] * study['n_codes']} code readings "
        f"and {len(done)} of {study['n_corners']} corners graded.",
        "",
        "| DR-005 requirement at 27 °C | Limit | Worst corner | Verdict |",
        "|---|---|---:|---|",
    ]
    rows = (("Upward travel from code 0", "range_up", "≥ 60 mV (5 %)"),
            ("Downward travel from code 0", "range_down", "≥ 60 mV (5 %)"))
    for label, name, limit in rows:
        r = req[name]
        got = "n/a" if r["worst_mv"] is None else f"{r['worst_mv']:.3f} mV ({r['worst_pct']:.3f} %)"
        out.append(f"| {label} | {limit} | {got} | {r['verdict']} |")
    r = req["resolution"]
    got = "n/a" if r["worst_mv"] is None else f"{r['worst_mv']:.4f} mV ({r['worst_pct']:.4f} %)"
    out.append(f"| Largest adjacent step | ≤ 3 mV (0.25 %) | {got} | {r['verdict']} |")
    r = req["code_coverage"]
    got = "n/a" if r["worst_codes"] is None else f"{r['worst_codes']} levels ({r['worst_bits']:.2f} bits)"
    out += [
        f"| Coverage | ≥ 32 levels (5 bits) | {got} | {r['verdict']} |",
        "",
        "Percentages are of 1.20 V. These verdicts are for a nominal, unloaded, schematic-level "
        "ladder; \"What this does not show\" in the README lists what they leave open.",
        "",
        "## The ladder as run",
        "",
        f"- **{lad['units']['total']} identical units**, `{lad['unit']['device']}` "
        f"W = {lad['unit']['w_um']:g} µm, L = {lad['unit']['l_um']:g} µm, "
        f"{lad['unit']['ohm']:,.2f} Ω each: the reference's {lad['units']['series']} in series plus "
        "one parallel pair at each end, one pair strapped out in metal.",
        f"- **{lad['codes']['count']} codes, −{lad['codes']['last']} to +{lad['codes']['last']}**, "
        f"at (493 + code)/{lad['codes']['half_steps']} of the regulated node. Even codes are "
        "state a (bottom pair in circuit), odd codes state b (top pair in circuit).",
        f"- **Core unchanged at every code:** R1 {lad['core']['r1_ohm'] / 1e3:.2f} kΩ, "
        f"R2 {lad['core']['r2_ohm'] / 1e3:.2f} kΩ, K = {lad['core']['K']:.3f}.",
        f"- **Load on the core:** {lad['chain_ohm'] / 1e3:.1f} kΩ in both states "
        f"(reference {lad['reference_chain_ohm'] / 1e3:.1f} kΩ). The tap itself is unloaded.",
        "",
        "## Code 0 against the #1029 reference",
        "",
        "Same corner, same bench, the pin on code 0. The ideal ratio moves from "
        f"{lad['codes']['reference_ratio']:.6f} to {lad['codes']['code0_ratio']:.6f}.",
        "",
        "| Corner | VREF at 27 °C (mV) | Box TC (ppm/°C) | Regulated node at 27 °C (µV) "
        "| Supply current at 27 °C (nA) | Peak supply current (nA) |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    columns = (("dv27_mv", "+.3f"), ("dtc_ppm", "+.4f"), ("dvcore27_uv", "+.1f"),
               ("diq27_na", "+.1f"), ("diq_peak_na", "+.1f"))
    for cid, d in study["reference_delta"].items():
        cells = [number((d or {}).get(field), fmt) for field, fmt in columns]
        out.append(f"| `{cid}` | " + " | ".join(cells) + " |")
    out += [
        "",
        "Every column is proposal minus reference. The chain draws "
        f"{abs(lad['chain_current_change']) * 100:.2f} % less current than the reference's.",
        "",
        "## Box TC by code",
        "",
        "Each code is held for the whole −40 to 125 °C sweep. ΔTC is a code's box TC minus "
        "code 0's at the same corner and load.",
        "",
        "| Corner | Box TC at code 0 (ppm/°C) | Box TC over all codes (ppm/°C) | ΔTC, most negative "
        "| ΔTC, most positive | Code of largest ΔTC |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for cid, e in corners.items():
        if e["problems"]:
            out.append(f"| `{cid}` | not graded | | | | |")
            continue
        d = {c: row["dtc_ppm"] for c, row in e["codes"].items()}
        tcs = [row["tc_ppm"] for row in e["codes"].values()]
        at = max(d, key=lambda c: abs(d[c]))
        out.append(f"| `{cid}` | {e['codes'][0]['tc_ppm']:.4f} | {min(tcs):.4f} to {max(tcs):.4f} "
                   f"| {min(d.values()):+.4f} | {max(d.values()):+.4f} | {at:+d} |")
    out += [
        "",
        f"**Resolution: {dtc['resolution_ppm']:.3f} ppm/°C.** A difference of two box TCs rests on "
        "four sweep extremes. Each reading is good to the solver's relative tolerance (10⁻⁶ of "
        "1.2 V, 1.2 µV) plus half of the seventh digit klt reports (0.5 µV), so the bound is "
        "4 × 1.7 µV / (1.2 V × 165 °C). The spread in the table is the seventh digit: one "
        "microvolt on one extreme is 0.005 ppm/°C.",
        "",
        "## DR-005 at 27 °C, per corner",
        "",
        "| Corner | Code 0 (V) | Up (mV) | Up (%) | Down (mV) | Down (%) | Largest step (mV) "
        "| Largest step (%) | Strictly increasing | Codes | Effective bits |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---|---:|---:|",
    ]
    for cid, c in q["corners"].items():
        if not c["complete"]:
            out.append(f"| `{cid}` | not graded | | | | | | | | | |")
            continue
        mono = "yes" if c["effective_codes"] == c["n_codes"] else "NO"
        out.append(
            f"| `{cid}` | {c['v_code0']:.6f} | {c['up_mv']:.3f} | {c['up_pct']:.3f} | {c['down_mv']:.3f} "
            f"| {c['down_pct']:.3f} | {c['max_step_mv']:.4f} | {c['max_step_pct']:.4f} | {mono} "
            f"| {c['n_codes']} | {c['effective_bits']:.2f} |")
    out += [
        "",
        "Effective bits are log₂ of the longest strictly increasing run in code order. "
        "Graded by `qualify_dr005` of `sim/trim-lsb-chained/run_trim_lsb_chained.py`.",
        "",
        "**Departure from DR-005's wording.** The row says \"binary-weighted segments, "
        "`res_high_po`\". This ladder is `res_high_po`, but it is a tapped string with a "
        "one-position half-step, selected in metal, not binary-weighted segments.",
        "",
        "## DR-002 engineering checks",
        "",
        "Reported apart from the DR-005 row. The mean downward step divides the span by this "
        f"ladder's {study['dr002']['down_intervals']} downward intervals.",
        "",
        "| Check | Requirement | Corners passing | Measured |",
        "|---|---|---:|---|",
    ]
    checks = study["dr002"]["checks"]
    labels = (("regulation", "each deck's peak inside 1.10–1.30 V, all samples at the operating point"),
              ("monotonic", "tap strictly increasing with code"),
              ("span_covers_3sigma_dr002", f"downward span ≥ {SPAN_NEED_V['dr002'] * 1e3:.2f} mV"),
              ("span_covers_3sigma_current", f"downward span ≥ {SPAN_NEED_V['current'] * 1e3:.4f} mV"),
              ("mean_step", f"mean downward step ≤ {STEP_BOUND_V * 1e3:.0f} mV"))
    downs = [c["down_mv"] for c in q["corners"].values() if c["complete"]]
    cores = [e["vcore_max"] for e in done.values()]
    smallest = [min(e["codes"][c + 1]["tap_27"] - e["codes"][c]["tap_27"] for c in tap.CODES[:-1])
                for e in done.values()]
    measured = {
        "regulation": f"highest peak per corner {span(cores, '.4f')} V" if cores else "n/a",
        "monotonic": f"smallest step {span(smallest, '.4f', 1e3)} mV" if smallest else "n/a",
        "span_covers_3sigma_dr002": f"{span(downs, '.3f')} mV" if downs else "n/a",
        "span_covers_3sigma_current": f"{span(downs, '.3f')} mV" if downs else "n/a",
        "mean_step": f"{span([d / tap.MAX_CODE for d in downs], '.4f')} mV" if downs else "n/a",
    }
    for name, text in labels:
        mine = [c for c in checks if c["name"].startswith(name + "[")]
        out.append(f"| `{name}` | {text} | {sum(c['pass'] for c in mine)} of {len(mine)} | {measured[name]} |")
    regulation = {f"regulation[{cid}]" for cid in done}
    for check in checks:
        if check["name"] in regulation and not check["pass"]:
            out += ["", f"- `{check['name']}` {check['detail']}"]
    out += ["", "## Pin checks", ""]
    if study["pin_checks"]:
        out += [
            "The full-matrix decks read most codes on chain nodes. Each deck below moves the "
            "graded pin, and the solver seed that sits on it, to an end code and re-reads every "
            "code of its state.",
            "",
            "| Record | Pin at code | Corners | Readings compared | Largest voltage difference (µV) "
            "| Largest box-TC difference (ppm/°C) |",
            "|---|---:|---:|---:|---:|---:|",
        ]
        for p in study["pin_checks"]:
            dv = "n/a" if p["worst_dv_uv"] is None else f"{p['worst_dv_uv']:.2f}"
            dt = "n/a" if p["worst_dtc_ppm"] is None else f"{p['worst_dtc_ppm']:.4f}"
            out.append(f"| `{p['record_id']}` | {p['pin_code']:+d} | {p['corners']} | {p['readings_compared']} "
                       f"| {dv} | {dt} |")
        out += ["", "The table compares each tap with its full-matrix reading at 27 °C and at "
                    "both sweep extremes. Each tap and the VREF pin must agree with the corresponding "
                    f"full-matrix tap within {VOLTAGE_DIFF_V * 1e6:.1f} µV (two readings) and "
                    f"{RESOLUTION_PPM:.3f} ppm/°C (four extremes) for the corner to be graded.", ""]
    else:
        out += ["No pin-check record was given.", ""]
    home = "tt_3.30v"
    out += [
        f"## Every code at `{home}`",
        "",
        "All 15 corners are in the `-codes.csv` file beside this record and under "
        "`corners.<corner>.codes` in the JSON.",
        "",
        "| Code | State | Units above tap | Tap min (V) | Tap at 27 °C (V) | Tap max (V) "
        "| Box TC (ppm/°C) | ΔTC (ppm/°C) |",
        "|---:|---|---:|---:|---:|---:|---:|---:|",
    ]
    for code in reversed(tap.CODES):
        row = corners[home]["codes"][code]
        state, j = tap.position(code)
        if row["tc_ppm"] is None:
            out.append(f"| {code:+d} | {state} | {j} | no valid reading | | | | |")
        else:
            delta = "n/a" if row["dtc_ppm"] is None else f"{row['dtc_ppm']:+.4f}"
            out.append(f"| {code:+d} | {state} | {j} | {row['tap_min']:.6f} | {row['tap_27']:.6f} "
                       f"| {row['tap_max']:.6f} | {row['tc_ppm']:.4f} | {delta} |")
    near, pl = k["renulled_core_tt_3v3"], k["post_layout"]
    per = near["dtc_per_unit_ppm"]
    out += [
        "",
        "## Metal-stage K adjustment: sizing",
        "",
        "A calculation, not a graded result. It uses the archived stock trim record, the "
        "post-layout TC record and five single-corner local probes of the #1029 core "
        "([`../probes/README.md`](../probes/README.md)). One increment is one fine unit in each "
        "R2 leg, set once in metal for the mask, not per die.",
        "",
        "| Quantity | Value |",
        "|---|---|",
        f"| Fine unit, L = 0.5 µm | {k['fine_ohm']:.2f} Ω, of which {R_HEAD_END:.3f} Ω "
        f"({k['fine_head_end_share'] * 100:.0f} %) is head and end |",
        f"| Coarse unit, L = 5 µm | {k['coarse_ohm']:,.2f} Ω; fine/coarse = {k['fine_over_coarse']:.3f} |",
        f"| K per increment | {k['dk_per_unit']:.4f} |",
        f"| Stock core, per increment (15 corners, archived) | {span(k['stock']['step_mv'], '.3f')} mV "
        f"and {span(k['stock']['dtc_per_unit_ppm'], '.2f')} ppm/°C |",
        f"| #1029 core at `tt` / 3.30 V, first increment either side of the null | "
        f"{per['up_1']:+.2f} ppm/°C up, {per['down_1']:+.2f} ppm/°C down, "
        f"{near['core_step_mv']:.3f} mV at the regulated node |",
        f"| #1029 core, mean of increments 2 to 7 | {per['up_1_to_7']:+.2f} ppm/°C up, "
        f"{per['down_1_to_7']:+.2f} ppm/°C down |",
        f"| Stock layout against stock schematic, VREF at 27 °C | {span(pl['shift_mv'], '.2f')} mV "
        f"higher, worth {span(pl['units_from_vref'], '.2f')} increments |",
        f"| Stock layout against stock schematic, box TC | {span(pl['tc_drop_ppm'], '.2f')} ppm/°C "
        f"lower, worth {span(pl['units_from_tc'], '.2f')} increments |",
        "",
        f"- **Resolution against the 2 ppm/°C goal.** One increment is about 2 ppm/°C only beside "
        f"the null of the #1029 core ({per['up_1']:.1f} up, {per['down_1']:.1f} down). It is "
        f"{per['down_1_to_7']:.1f} ppm/°C further down and "
        f"{span(k['stock']['dtc_per_unit_ppm'], '.1f')} ppm/°C on the stock core. A 2 ppm/°C "
        f"increment would be {k['ohm_for_goal_off_null']:.0f} Ω per leg in the first case and "
        f"{k['ohm_for_goal_at_stock']:.0f} Ω in the second. Both are below the {R_HEAD_END:.0f} Ω "
        f"head and end of any series unit, so a shorter unit cannot reach them; three fine units "
        f"in parallel give {k['three_fine_in_parallel_ohm']:.0f} Ω.",
        f"- **Estimated correction.** If the layout moved the #1029 core by the same "
        f"{span(pl['units_from_vref'], '.1f')} increments of K, box TC at `tt` / 3.30 V would read "
        f"{near['tc_at_plus_7_ppm']:.1f} ppm/°C at +7. Removing seven fine units per leg recovers "
        f"{near['tc_correction_ppm']:.1f} ppm/°C.",
        f"- **Residual.** Half an increment leaves up to {near['residual_half_unit_ppm']:.1f} ppm/°C. "
        f"The larger term is the K share: the stock layout's box TC moved by only "
        f"{span(pl['units_from_tc'], '.1f')} increments' worth, {span(pl['units_gap'], '.1f')} fewer "
        f"than its VREF did. A correction sized from VREF alone would overshoot by that much and leave "
        f"{span(near['residual_over_correction_ppm'], '.1f')} ppm/°C.",
        "- **Assumptions.** The post-layout shift acts as a K change and carries over to the "
        "#1029 core unit for unit; the `tt` / 3.30 V probe slopes hold at other corners; units are "
        "removed only, DR-002's collapse-free direction. The K share and the terminal convention "
        "(#1003) are unresolved.",
        "",
        "## Evidence completeness",
        "",
    ]
    if study["evidence_complete"]:
        out.append(f"All {study['n_readings']} code readings are present, and every one of the "
                   f"{2 * study['n_corners'] * SAMPLES} full-matrix samples passes the five "
                   "operating-point checks. No corner timed out or failed to converge.")
    else:
        out.append("**Incomplete. No pass is claimed for the corners below.**")
        out += [f"- `{cid}`: {'; '.join(corners[cid]['problems'])}" for cid in study["incomplete_corners"]]
        out += [f"- pin check `{p['record_id']}`: {'; '.join(p['problems'])}"
                for p in study["pin_checks"] if p["problems"]]
    use = study["fleet_use"]
    total = use["total"]
    out += [
        "",
        "## Fleet use",
        "",
        "| Record | Jobs | Corner runs | Engine time (s) | Job time (s) | Submit to collect (s) |",
        "|---|---:|---:|---:|---:|---:|",
        *(f"| `{r['record_id']}` | {r['jobs']} | {r['corner_runs']} | {number(r['engine_s'], '.1f')} "
          f"| {number(r['job_s'], '.0f')} | {number(r['submit_to_collect_s'], '.0f')} |" for r in use["records"]),
        f"| **Total** | {total['jobs']} | {total['corner_runs']} "
        f"| {number(total['engine_s'], '.1f')} | {number(total['job_s'], '.0f')} | |",
        "",
        "The batch records report no billed cost.",
    ]
    bound = total["job_wall_bound_s"]
    if bound is None:
        out.append("The available timing does not establish a cost bound for all jobs.")
    else:
        hours = bound / 3600
        out.append(f"Charging every job for its record's whole submit-to-collect time gives "
                   f"{bound:,.0f} instance-seconds ({hours:.2f} h), which stays under the issue's $2 "
                   f"estimate at any price below ${2 / hours:.2f} per instance-hour.")
    src = study["sources"]
    out += [
        "",
        "## Sources and replay",
        "",
        "| Input | File | sha256 |",
        "|---|---|---|",
    ]
    named = ([("Full matrix", s) for s in src["full_matrix"]] + [("Pin check", s) for s in src["pin_checks"]]
             + [("#1029 reference", src["reference"]), ("Stock trim", src["stock_trim"]),
                ("Post-layout TC", src["post_layout"])])
    out += [f"| {label} | `{s['json']}` | `{s['sha256'][:16]}…` |" for label, s in named]
    pin_args = ["--pin-check", *(s["json"] for s in src["pin_checks"])] if src["pin_checks"] else []
    out += [
        "",
    ]
    if any(s.get("external") for _, s in named):
        out += ["An input listed without a directory is not in this repository. Its sha256 identifies "
                "it (in full in the JSON). Put a file with that digest at the repository root to replay.", ""]
    out += [
        "```sh",
        "python3 sim/divider-tap-trim/study.py \\",
        *(f"  {shlex.quote(s['json'])} \\" for s in src["full_matrix"]),
        "  " + shlex.join([*pin_args, "--print"]),
        "```",
        "",
    ]
    return "\n".join(out)


def sum_times(durations):
    """A partial sum is not a total runtime."""
    times = list(durations)
    return sum(times) if times and None not in times else None


def fleet_use(records):
    """What the batch records say they cost: jobs, corner runs, engine and job time."""
    rows, bounds = [], []
    for record in records:
        ex, corners = finite(record["execution"]), finite(record["corners"])
        jobs = ex["jobs"]
        job_s = sum_times(j.get("job_elapsed_s") for j in jobs)
        wall_s = ex.get("submit_to_collect_wall_s")
        # Batch sums only reported runtimes, so a missing sweep can look like zero seconds.
        engine_s = ex.get("corner_runtime_sum_s") if all(c.get("elapsed_s") is not None for c in corners) else None
        # A job still in flight at collection can outlast the record's wall time.
        unobserved = any(d.get("code") in tap.batch_sim.INCOMPLETE_CODES for c in corners
                         for d in (c.get("batch") or {}).get("diagnostics") or [])
        bounded = not unobserved and job_s is not None and wall_s is not None and wall_s > 0
        bounds.append(len(jobs) * wall_s if bounded else None)
        rows.append({
            "record_id": record["record_id"], "jobs": len(jobs),
            "corner_runs": len(corners), "engine_s": engine_s,
            "job_s": job_s, "submit_to_collect_s": wall_s,
            "instance_types": ex["remote_instance_types"],
        })
    total = {k: sum(r[k] for r in rows) for k in ("jobs", "corner_runs")}
    total.update({k: sum_times(r[k] for r in rows) for k in ("engine_s", "job_s")})
    total["job_wall_bound_s"] = sum_times(bounds)
    return {"records": rows, "total": total}


def source(path):
    """A repo-relative input, or an external one by name and digest: never by
    where it sits on this machine."""
    path = path.resolve()
    if path.is_relative_to(REPO):
        return {"json": str(path.relative_to(REPO)), "sha256": sha256_file(path)}
    return {"json": path.name, "sha256": sha256_file(path), "external": True}


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("records", nargs=2, type=Path, metavar="RECORD.json")
    parser.add_argument("--pin-check", nargs="+", action="extend", type=Path, default=[], metavar="RECORD.json",
                        help="pin-check records; a repeated flag adds to the earlier ones")
    parser.add_argument("--print", action="store_true", dest="show")
    args = parser.parse_args(argv)
    load = lambda p: json.loads(p.read_text())
    records, pins = [load(p) for p in args.records], [load(p) for p in args.pin_check]
    try:
        study = grade(records, pins)
    except ValueError as err:
        parser.error(str(err))
    study["fleet_use"] = fleet_use(records + pins)
    stamp, git, now = new_record_id()
    study |= {
        "record_id": f"{stamp}-study", "kind": "derived", "new_simulation": False,
        "timestamp": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "git": git,
        "sources": {"full_matrix": [source(p) for p in args.records],
                    "pin_checks": [source(p) for p in args.pin_check],
                    "reference": source(REFERENCE), "stock_trim": source(stock.SOURCE),
                    "post_layout": source(POST_LAYOUT)},
    }
    if args.show:
        print(render(study))
    else:
        out = HERE / "records" / study["record_id"]
        for suffix, text in ((".json", json.dumps(study, indent=2, sort_keys=True, allow_nan=False) + "\n"),
                             (".md", render(study)), ("-codes.csv", codes_csv(study))):
            with open(f"{out}{suffix}", "x") as fh:  # append-only: never overwrite a record
                fh.write(text)
        print(out.relative_to(REPO))
    return 0 if study["overall_pass"] else 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
