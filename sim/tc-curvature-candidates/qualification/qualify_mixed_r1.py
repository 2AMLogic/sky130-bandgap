#!/usr/bin/env python3
"""Qualification bench for the `mixed-r1` TC candidate (issue #958).

The pinned TC sweep can accept an alternative, non-physical DC solution for a
sample and grade the corner as an ordinary limit failure. This module keeps the
intended operating branch visible:

- `branch_checks` are circuit properties of the Kuijk core's regulated state,
  chosen independently of the VREF, TC and Iq screen limits: every core
  node inside the supply rails, the supply delivering
  current, the error-amp input gap closed, the three resistor legs carrying
  one current, and both PNP emitter junctions forward-biased.
- `probes` replays every invalid sample of a batch record at its exact
  temperature with single-analysis recovery recipes on the dispatch host.
- `check` joins the forward and reverse batch replays with the probes into a
  per-sample status and gates every TC claim on all 16 samples being resolved.

Evidence is append-only: each command writes a new record under `records/`.
"""

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
CANDIDATES = HERE.parent
SIM = CANDIDATES.parent
sys.path.insert(0, str(SIM / "bin"))

import sim_common  # noqa: E402

cr = sim_common.load_corner_run()
SNAPSHOT = CANDIDATES / "netlist-snapshots" / "20261219-223436-efe6d058-mixed-r1-output-voltage-tc.spice"
BASELINE = CANDIDATES / "records" / "20261219-223436-efe6d058-mixed-r1-output-voltage-tc.json"
STOCK_SNAPSHOT = "20261112-072452-f9871d93.spice"
RECORDS = HERE / "records"
DECKS = HERE / "probes"
SAMPLES = 16
GRID = [-40 + 11 * i for i in range(SAMPLES)]
VSPAN = 165.0
SUPPLIES = (2.97, 3.30, 3.63)

# Circuit checks. Thresholds come from the core's regulated state, not the
# screen limits; README.md "Branch checks" derives each one.
RAIL_TOL_V = 0.05
LOOP_GAP_MAX_V = 5e-3
LEG_MATCH = 0.02
VBE_MIN_V, VBE_MAX_V = 0.2, 1.2
VBE_GAP_MAX_V = 0.2
HEAD_MULT = {"r1": 2.0, "r2a": 68.0, "r2b": 68.0}
LEGS = {"r1": "e.xbg.er1_hd#branch", "r2a": "e.xbg.er2a_hd#branch", "r2b": "e.xbg.er2b_hd#branch"}
PINNED = {"reltol": 1e-6, "abstol": 1e-15, "vntol": 1e-9}
RELAXED = {"reltol": 1e-3, "abstol": 1e-12, "vntol": 1e-6}
LIMITS = {
    "tc_ppm_max": 50.0,
    "vref_min": sim_common.RATIFIED_VREF_WINDOW_V[0],
    "vref_max": sim_common.RATIFIED_VREF_WINDOW_V[1],
    "iq_peak_ua_max": 50.0,
}
OPEN_STATUSES = ("relaxed_only", "unresolved")
RESOLVED_STATUSES = ("valid", "recovered")

WR_VECTORS = ["v(vref)", "v1#branch", "v(xbg.va)", "v(xbg.vb)", "v(xbg.vbq)", *LEGS.values()]
WR_NAMES = ["vref", "iq_a", "va", "vb", "vbq", "leg_r1", "leg_r2a", "leg_r2b"]


def close(a, b, tol=1e-6):
    return a is not None and b is not None and abs(a - b) <= tol * max(1.0, abs(b))


# --------------------------------------------------------------------------
# branch checks
# --------------------------------------------------------------------------


def unit_drops(sample, head_mult=HEAD_MULT):
    """One number per leg that is proportional to its current, in the
    evidence's own unit (uA for the probes' leg currents, volts for the
    batch replays' head-chain drops divided by `head_mult[leg]`). Only the
    three values' ratios are compared, so the unit does not matter.
    `head_mult` is the netlist's n_*_ov replica count per leg; the default is
    mixed-r1's.
    """
    out = {}
    for leg, mult in head_mult.items():
        current = sample.get(f"leg_{leg}")
        if current is not None:
            out[leg] = current
        elif sample.get(f"head_{leg}") is not None:
            out[leg] = -sample[f"head_{leg}"] / mult
    return out


def branch_checks(sample, supply_v, head_mult=HEAD_MULT, extra_nodes=()):
    """Circuit checks for one sample; `sample` maps plain names to V or uA.
    `extra_nodes` are further sample keys held to the `rails` check."""
    nodes = [sample.get(k) for k in ("vref", "va", "vb", "vbq", *extra_nodes)]
    drops = unit_drops(sample, head_mult)
    iq, gap = sample.get("iq_ua"), sample.get("loop_gap")
    vbe_gap = sample.get("vbe_gap")
    spread = (max(drops.values()) - min(drops.values())) if len(drops) == 3 else None
    largest = max(abs(v) for v in drops.values()) if len(drops) == 3 else 0.0
    checks = {
        "rails": all(v is not None and -RAIL_TOL_V <= v <= supply_v + RAIL_TOL_V for v in nodes),
        "supply_delivers": iq is not None and iq > 0,
        "loop_balanced": gap is not None and gap <= LOOP_GAP_MAX_V,
        "legs_equal": spread is not None and largest > 0 and spread <= LEG_MATCH * largest,
        "pnp_forward": all(
            v is not None and VBE_MIN_V < v < VBE_MAX_V for v in (sample.get("va"), sample.get("vbq"))
        ) and (vbe_gap is not None and 0 < vbe_gap < VBE_GAP_MAX_V),
    }
    return {"checks": checks, "on_branch": all(checks.values()), "failed": [k for k, ok in checks.items() if not ok]}


def on_branch(sample, supply_v):
    return branch_checks(sample, supply_v)["on_branch"]


# --------------------------------------------------------------------------
# reading evidence
# --------------------------------------------------------------------------


def record_samples(corner, direction="forward", extra_nodes=()):
    """The 16 samples of one qualified-replay corner, in temperature-grid order.

    The replay's sample index is the sweep position, so a reverse record is
    re-indexed onto the grid before it is compared with a forward one.
    `extra_nodes` are further per-sample node names the record carries.
    """
    values = {m["name"]: m["value"] for m in corner.get("measurements", [])}
    rows = []
    for index in range(SAMPLES):
        row = {name: values.get(f"{name}_s{index}") for name in
               ("vref", "iq", "loop_gap", "vbe_gap", "va", "vb", "vbq", "head_r1", "head_r2a", "head_r2b", *extra_nodes)}
        row["iq_ua"] = row.pop("iq")
        rows.append(row)
    return rows[::-1] if direction == "reverse" else rows


def load_replay(path):
    """A qualified-replay record -> ({corner_id: samples}, record_id)."""
    record = json.loads(Path(path).read_text())
    direction = record.get("direction", "forward")
    sweeps = {}
    for corner in record["corners"]:
        corner_id = corner["corner_id"]
        if corner_id in sweeps:
            raise ValueError(f"duplicate replay corner: {corner_id}")
        sweeps[corner_id] = record_samples(corner, direction)
    return sweeps, record["record_id"]


def parse_wrdata(path):
    """ngspice `wrdata` (single scale, vector names) -> (scale, {vector: [values]})."""
    lines = Path(path).read_text().splitlines()
    if len(lines) < 2:
        return [], {}
    names = lines[0].split()[1:]
    scale, columns = [], {name: [] for name in names}
    for line in lines[1:]:
        parts = line.split()
        scale.append(float(parts[0]))
        for name, text in zip(names, parts[1:]):
            columns[name].append(float(text))
    return scale, columns


def wr_row(columns, index):
    """One wrdata row as a sample dict with plain-value keys."""
    if index is None or any(index >= len(columns.get(v, [])) for v in WR_VECTORS):
        return {}
    row = {}
    for name, vector in zip(WR_NAMES, WR_VECTORS):
        row[name] = columns[vector][index]
    row["iq_ua"] = -row.pop("iq_a") * 1e6
    for leg in LEGS:
        row[f"leg_{leg}"] = -row.pop(f"leg_{leg}") * 1e6
    row["loop_gap"] = abs(row["va"] - row["vb"])
    row["vbe_gap"] = row["va"] - row["vbq"]
    return row


def sweep_of(corner_id):
    """`ss_125c_2.97v` -> ('ss', 2.97); the sweep is the same at every outer temperature."""
    m = re.match(r"(\w+)_(-?\d+)c_([\d.]+)v$", corner_id)
    return m.group(1), float(m.group(3))


# --------------------------------------------------------------------------
# exact-point recipes
# --------------------------------------------------------------------------


def nearest_grid(temp_c, side):
    """The grid temperature nearest `temp_c` strictly on one side of it."""
    candidates = [t for t in GRID if (t < temp_c if side < 0 else t > temp_c)]
    if not candidates:
        return None
    return candidates[-1] if side < 0 else candidates[0]


def recipes(temp_c, supply_v, forward_valid_supply):
    """Single-analysis recovery recipes for one invalid sample.

    Each is `(name, tolerance, control lines, target)`: the lines run after
    `reset`, so the first point starts from the testbench `.nodeset` exactly
    as the pinned bench does, and `target` is the sweep value (temperature or
    supply) of the row that answers for the sample. `None` target means the
    single operating point itself. Every recipe is one analysis, the form a
    `klt sim` request can carry.
    """
    step = 11
    below, above = nearest_grid(temp_c, -1), nearest_grid(temp_c, 1)
    out = [
        ("reverse_sweep", "pinned", ["dc temp 125 -40 -11"], temp_c),
        ("op_nodeset", "pinned", [f"set temp = {temp_c:g}", "op"], None),
        ("fine_from_colder", "pinned", [f"dc temp {temp_c - 0.5:g} {temp_c:g} 0.5"], temp_c),
        ("fine_from_hotter", "pinned", [f"dc temp {temp_c + 0.5:g} {temp_c:g} -0.5"], temp_c),
    ]
    if below is not None:
        out.append(("cont_from_below", "pinned", [f"dc temp {below:g} {temp_c:g} {step}"], temp_c))
    if above is not None:
        out.append(("cont_from_above", "pinned", [f"dc temp {above:g} {temp_c:g} -{step}"], temp_c))
    if forward_valid_supply is not None and not close(forward_valid_supply, supply_v):
        # through the target and 0.27 V beyond it: whether the intended branch
        # exists below the target supply tells a solver island from a fold
        out.append((
            "supply_through_target", "pinned",
            [f"set temp = {temp_c:g}", f"dc v1 {forward_valid_supply:g} {supply_v - 0.27:g} -0.011"], supply_v,
        ))
    for name, seed in (("relaxed_from_below", below), ("relaxed_from_above", above)):
        if seed is not None:
            out.append((
                name, "relaxed",
                [f"set {k}={v:g}" for k, v in RELAXED.items()]
                + [f"dc temp {seed:g} {temp_c:g} {step if seed < temp_c else -step}"],
                temp_c,
            ))
    return out


def tolerance_lines(kind):
    return [f"set {k}={v:g}" for k, v in (PINNED if kind == "pinned" else RELAXED).items()]


def probe_deck(process, supply_v, temp_c, recipe, netlist, pdk_lib, wr_path):
    """One independent ngspice process per recipe, with its own log."""
    name, kind, control, _ = recipe
    lines = [
        f"* mixed-r1 qualification probe: {process}, {supply_v:.2f} V, sample {temp_c:g} C, {name}",
        "* generated by sim/tc-curvature-candidates/qualification/qualify_mixed_r1.py",
        f".lib {pdk_lib} {process}",
        f".include {netlist}",
        ".temp -40",
        ".control",
        "reset",
        "save all",
        "set wr_singlescale",
        "set wr_vecnames",
        *tolerance_lines(kind),
        *control,
        f"wrdata {wr_path} {' '.join(WR_VECTORS)}",
        "quit", ".endc", ".end", "",
    ]
    return "\n".join(lines)


def block_status(lines):
    """What ngspice reported for one recipe: data rows and diagnostics."""
    rows = [int(m.group(1)) for line in lines if (m := re.match(r"\s*No\. of Data Rows : (\d+)", line))]
    return {
        "data_rows": rows[-1] if rows else 0,
        "gmin_stepping_notes": sum("gmin stepping" in line for line in lines),
        "diagnostics": [line.strip() for line in lines if re.search(r"Error|arning|singular|onverg", line)],
    }


def run_probe(deck_path, work_dir, log_path, timeout_s=900):
    proc = subprocess.run(
        ["ngspice", "-b", str(deck_path)], cwd=work_dir, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=timeout_s
    )
    text = proc.stdout
    Path(log_path).write_text(text)
    return proc.returncode, text


# --------------------------------------------------------------------------
# assembling the qualification
# --------------------------------------------------------------------------


def interpolated_vref27(vrefs):
    """The bench's `FIND v(vref) AT=27` on the 11 C grid: between 26 C and 37 C."""
    lo, hi = vrefs[6], vrefs[7]
    return lo + (27 - GRID[6]) / (GRID[7] - GRID[6]) * (hi - lo)


def screen(vrefs, iqs):
    """DR-005 screen quantities over 16 resolved samples."""
    vref27 = interpolated_vref27(vrefs)
    return {
        "vref_27": vref27,
        "vref_min": min(vrefs),
        "vref_max": max(vrefs),
        "tc_ppm": (max(vrefs) - min(vrefs)) / (vref27 * VSPAN) * 1e6,
        "iq_peak_ua": max(iqs),
    }


def resolve(forward, reverse, probes, supply_v):
    """Per-sample status for one (process, supply) sweep.

    `forward`/`reverse`: 16 sample dicts on the temperature grid (`reverse`
    may be `None`). `probes`: {grid temperature: [attempt, ...]}, each attempt
    carrying `recipe`, `tolerance`, `sample` and `on_branch`. A sample is
    `valid` on the intended branch in the pinned sweep, `recovered` when the
    reverse replay or a pinned-tolerance recipe reaches it, `relaxed_only`
    when only a relaxed-tolerance recipe does, else `unresolved`.
    """
    out = []
    for index, temp_c in enumerate(GRID):
        entry = {"index": index, "temperature_c": temp_c}
        if forward and on_branch(forward[index], supply_v):
            entry.update(status="valid", source="forward", sample=forward[index])
        elif reverse and on_branch(reverse[index], supply_v):
            entry.update(status="recovered", source="reverse", sample=reverse[index], forward_sample=forward[index] if forward else None)
        else:
            attempts = list(probes.get(temp_c, []))
            pinned = next((a for a in attempts if a["tolerance"] == "pinned" and a["on_branch"]), None)
            relaxed = next((a for a in attempts if a["tolerance"] == "relaxed" and a["on_branch"]), None)
            chosen = pinned or relaxed
            entry.update(
                status=("recovered" if pinned else "relaxed_only") if chosen else "unresolved",
                source=chosen["recipe"] if chosen else None,
                sample=chosen["sample"] if chosen else None,
                forward_sample=forward[index] if forward else None,
                attempts=attempts,
            )
        out.append(entry)
    return out


def corner_verdict(samples, original_pass):
    """Grade one sweep from its resolved samples; no TC claim without all 16."""
    resolved = [s for s in samples if s["status"] in RESOLVED_STATUSES]
    open_samples = [
        {"temperature_c": s["temperature_c"], "status": s["status"]}
        for s in samples if s["status"] in OPEN_STATUSES
    ]
    verdict = {
        "statuses": [s["status"] for s in samples],
        "unresolved_samples": open_samples,
        "original_pass": original_pass,
    }
    if len(resolved) != len(samples) or [s["temperature_c"] for s in samples] != GRID:
        verdict.update(grade="unresolved", tc_claim=False)
        return verdict
    quantities = screen([s["sample"]["vref"] for s in resolved], [s["sample"]["iq_ua"] for s in resolved])
    checks = {
        "tc_ppm": quantities["tc_ppm"] < LIMITS["tc_ppm_max"],
        "vref_27": LIMITS["vref_min"] <= quantities["vref_27"] <= LIMITS["vref_max"],
        "vref_min": quantities["vref_min"] >= LIMITS["vref_min"],
        "vref_max": quantities["vref_max"] <= LIMITS["vref_max"],
        "iq_peak_ua": quantities["iq_peak_ua"] < LIMITS["iq_peak_ua_max"],
    }
    verdict.update(
        quantities=quantities,
        limits=checks,
        grade="pass" if all(checks.values()) else "measured_fail",
        tc_claim=True,
    )
    return verdict


def local_grid_samples(scale, columns, supply_v, source):
    """Classify each returned row using its actual temperature and branch."""
    rows = []
    for i, temp_c in enumerate(scale):
        sample = wr_row(columns, i)
        rows.append(dict(
            status="valid" if on_branch(sample, supply_v) else "unresolved",
            source=source, temperature_c=temp_c, index=i, sample=sample,
        ))
    return rows


def invalid_samples(corners):
    """Unique (process, supply, grid temperature) targets across all corners."""
    out = set()
    for corner_id, samples in corners.items():
        process, supply_v = sweep_of(corner_id)
        out.update((process, supply_v, GRID[i]) for i, sample in enumerate(samples) if not on_branch(sample, supply_v))
    return sorted(out)


def write_record(record, markdown=None):
    """Reserve the ID with exclusive JSON creation before publishing either file."""
    RECORDS.mkdir(parents=True, exist_ok=True)
    record_id = record["record_id"]
    md_path = RECORDS / f"{record_id}.md"
    if md_path.exists():
        raise FileExistsError(f"{md_path} already exists; evidence is append-only")
    with (RECORDS / f"{record_id}.json").open("x") as reserved:
        reserved.write(json.dumps(record, indent=2, sort_keys=True) + "\n")
    if markdown is not None:
        with md_path.open("x") as stream:
            stream.write(markdown)


def pdk_and_tools():
    pin = cr.load_pin()
    pdk = sim_common.check_pdk_and_ngspice(pin, allow_pdk_mismatch=False)
    versions = cr.tool_versions()
    versions["klt"] = cr.first_line(["klt", "--version"])
    return pin, pdk, versions


# --------------------------------------------------------------------------
# commands
# --------------------------------------------------------------------------


def cmd_probes(args):
    forward, forward_id = load_replay(args.forward)
    pin, pdk, versions = pdk_and_tools()
    targets = invalid_samples(forward)
    valid_supply = {}
    for process, supply_v, temp_c in targets:
        for higher in SUPPLIES:
            if higher > supply_v and any(
                sweep_of(corner_id) == (process, higher) and on_branch(samples[GRID.index(temp_c)], higher)
                for corner_id, samples in forward.items()
            ):
                valid_supply[(process, supply_v, temp_c)] = higher
                break
    stamp, git, now = sim_common.new_record_id()
    run_id = f"{stamp}-mixed-r1-qualification-probes"
    out_dir = DECKS / run_id
    out_dir.mkdir(parents=True, exist_ok=False)
    (out_dir / ".spiceinit").write_text("set num_threads=1\n" + (SIM / "spiceinit").read_text())
    results, files = {}, []
    body = SNAPSHOT.read_text().splitlines()
    if body[-1].strip() != ".end":
        raise ValueError(f"{SNAPSHOT.name} does not end with .end")
    body = body[:-1]
    netlists = {}
    for supply_v in sorted({s for _, s, _ in targets}):
        name = f"netlist_{supply_v:.2f}v.cir"
        netlists[supply_v] = out_dir / name
        netlists[supply_v].write_text(
            "\n".join(
                [f"* mixed-r1 qualification probe netlist, {supply_v:g} V; the batch request header "
                 "(sim/bin/batch_sim.py netlist_text) and the committed snapshot body",
                 f".param vsup={supply_v:g}"]
                + [f".option {o}" for o in ("wnflag=1", "reltol=1e-6", "vntol=1e-9", "abstol=1e-15")]
                + body
            )
            + "\n"
        )
        files.append(name)
    for process, supply_v, temp_c in targets:
        tag = f"{process}_{supply_v:.2f}v_{temp_c:g}c"
        attempts = []
        plan = recipes(temp_c, supply_v, valid_supply.get((process, supply_v, temp_c)))
        for index, recipe in enumerate(plan):
            name, kind, control, target = recipe
            stem = f"{tag}_{index}_{name}"
            deck_path = out_dir / f"{stem}.cir"
            wr_path = out_dir / f"{stem}.txt"
            log_path = out_dir / f"{stem}.ngspice.out"
            deck_path.write_text(probe_deck(process, supply_v, temp_c, recipe,
                                            netlists[supply_v].name, pdk.lib_file, wr_path.name))
            returncode, log = run_probe(deck_path, out_dir, log_path)
            files.extend([deck_path.name, log_path.name])
            scale, columns = parse_wrdata(wr_path) if wr_path.exists() else ([], {})
            if target is None:
                row = 0 if scale else None
            else:
                row = next((i for i, value in enumerate(scale) if close(value, target)), None)
            sample = wr_row(columns, row) if row is not None else {}
            checks = branch_checks(sample, supply_v) if sample else {"checks": {}, "on_branch": False, "failed": ["no row"]}
            attempt = {
                "recipe": name,
                "tolerance": kind,
                "analysis": control[-1],
                "rows_returned": len(scale),
                "row_at_target": row is not None,
                "sample": sample or None,
                "checks": checks["checks"],
                "on_branch": checks["on_branch"],
                "failed_checks": checks["failed"],
                "ngspice": block_status(log.splitlines()),
                "ngspice_exit": returncode,
                "deck": deck_path.name,
                "log": log_path.name,
            }
            if name.startswith("supply_"):
                supply_rows = [dict(supply_v=v, **wr_row(columns, i)) for i, v in enumerate(scale)]
                below = [r for r in supply_rows if r["supply_v"] < target - 1e-9 and on_branch(r, r["supply_v"])]
                attempt["supply_trace"] = {
                    "highest_off_branch_supply_v": next((r["supply_v"] for r in supply_rows if not on_branch(r, r["supply_v"])), None),
                    "on_branch_rows_below_target": len(below),
                    "lowest_on_branch_supply_v": min((r["supply_v"] for r in below), default=None),
                    "nearest_on_branch_supply_below_target_v": max((r["supply_v"] for r in below), default=None),
                    "nearest_on_branch_supply_above_target_v": min(
                        (r["supply_v"] for r in supply_rows if r["supply_v"] > target + 1e-9 and on_branch(r, r["supply_v"])), default=None
                    ),
                }
            attempts.append(attempt)
            if wr_path.exists():
                files.append(wr_path.name)
        results[f"{process}_{supply_v:.2f}v_{temp_c:g}c"] = {"attempts": attempts}
        print(f"{tag}: " + ", ".join(
            f"{a['recipe']}={'on' if a['on_branch'] else ('off' if a['row_at_target'] else 'no-row')}"
            for a in attempts))
    record = {
        "record_id": run_id,
        "timestamp": now.isoformat(timespec="seconds"),
        "git": git,
        "forward_record": forward_id,
        "pdk": {"variant": pin["variant"], "open_pdks_commit": pin["open_pdks_commit"],
                "installed_commit": pdk.installed_commit, "matches_pin": pdk.matches_pin,
                "lib": str(pdk.lib_file)},
        "tools": versions,
        "files": sorted(files),
        "results": results,
    }
    write_record(record)
    print(f"records/{run_id}.json")
    return 0


def cmd_check(args):
    forward, forward_id = load_replay(args.forward)
    reverse, reverse_id = load_replay(args.reverse) if args.reverse else ({}, None)
    probes = {}
    probes_id = None
    if args.probes:
        probe_record = json.loads(args.probes.read_text())
        probes_id = probe_record["record_id"]
        for key, block in probe_record["results"].items():
            m = re.match(r"(\w+)_([\d.]+)v_(-?\d+)c$", key)
            probes.setdefault((m.group(1), float(m.group(2))), {})[float(m.group(3))] = block["attempts"]
    baseline = json.loads(BASELINE.read_text())
    original = {corner["corner_id"]: corner["pass"] for corner in baseline["corners"]}
    if unexpected := (forward.keys() | reverse.keys()) - original.keys():
        raise ValueError(f"unexpected replay corners: {sorted(unexpected)}")
    stamp, git, now = sim_common.new_record_id()
    run_id = f"{stamp}-mixed-r1-qualification-check"
    rows = []
    for corner_id, original_pass in sorted(original.items()):
        process, supply_v = sweep_of(corner_id)
        # Keep the 45 outer corners independent. A missing forward corner
        # has no sample evidence and must remain open in the matrix.
        samples = forward.get(corner_id)
        resolved = resolve(samples, reverse.get(corner_id) if samples else None,
                           probes.get((process, supply_v), {}) if samples else {}, supply_v)
        verdict = corner_verdict(resolved, original_pass)
        verdict["resolved_samples"] = sum(s in RESOLVED_STATUSES for s in verdict["statuses"])
        rows.append({"corner_id": corner_id, "process": process, "supply_v": supply_v,
                     "forward_present": corner_id in forward, "reverse_present": corner_id in reverse,
                     "samples": resolved, "verdict": verdict})
    sweeps_with_open = sum(r["verdict"]["grade"] == "unresolved" for r in rows)
    record = {
        "record_id": run_id,
        "timestamp": now.isoformat(timespec="seconds"),
        "git": git,
        "inputs": {"forward": forward_id, "reverse": reverse_id, "probes": probes_id,
                   "baseline": BASELINE.name},
        "thresholds": {
            "rail_tol_v": RAIL_TOL_V, "loop_gap_max_v": LOOP_GAP_MAX_V, "leg_match": LEG_MATCH,
            "vbe_window_v": [VBE_MIN_V, VBE_MAX_V], "vbe_gap_max_v": VBE_GAP_MAX_V, "head_mult": HEAD_MULT,
        },
        "limits": LIMITS,
        "sweeps": rows,
        "summary": {
            "sweeps": len(rows),
            "sweeps_with_unresolved_samples": sweeps_with_open,
            "sweeps_passing": sum(r["verdict"]["grade"] == "pass" for r in rows),
            "sweeps_measured_fail": sum(r["verdict"]["grade"] == "measured_fail" for r in rows),
            "outer_corners_with_open_samples": sweeps_with_open,
            "missing_forward_corners": [r["corner_id"] for r in rows if not r["forward_present"]],
        },
    }
    write_record(record, render_md(record))
    print(f"records/{run_id}.md")
    return 0


def render_md(record):
    by = {}
    for row in record["sweeps"]:
        for s in row["samples"]:
            by.setdefault(s["status"], []).append((row["process"], row["supply_v"], s["temperature_c"], s["source"]))

    lines = [
        f"# mixed-r1 qualification {record['record_id']}",
        "",
        "Generated by `sim/tc-curvature-candidates/qualification/qualify_mixed_r1.py check`.",
        "",
        f"- **Forward replay**: `{record['inputs']['forward']}`",
        f"- **Reverse replay**: `{record['inputs']['reverse']}`",
        f"- **Exact-point probes**: `{record['inputs']['probes']}`",
        f"- **Original screen**: `{record['inputs']['baseline']}`",
        "",
        "`valid`: on the intended branch in the pinned sweep. `recovered`: on it in the reverse replay or a "
        "pinned-tolerance exact-point recipe. `relaxed_only`: reached only at `reltol` 1e-3. `unresolved`: by "
        "every recipe. A TC is claimed only when all 16 samples are `valid` or `recovered`.",
        "",
        "| Corner | Forward present | Not valid in pinned sweep (C) | Recovered (C) | Relaxed only (C) | Unresolved (C) | Resolved | Box TC ppm/degC | VREF 27 C V | VREF min-max V | Peak Iq uA | Grade | Original |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for row in record["sweeps"]:
        v = row["verdict"]
        q = v.get("quantities")
        group = [s for s in row["samples"] if s["status"] != "valid"]
        lines.append(
            "| {corner} | {present} | {inv} | {rec} | {rel} | {unres} | {n}/16 | {tc} | {v27} | {vr} | {iq} | {g} | {o} |".format(
                corner=row["corner_id"], present="yes" if row["forward_present"] else "no",
                inv=", ".join(f"{s['temperature_c']:g}" for s in group) or "none",
                rec=", ".join(f"{s['temperature_c']:g} ({s['source']})" for s in group if s["status"] == "recovered") or "none",
                rel=", ".join(f"{s['temperature_c']:g}" for s in group if s["status"] == "relaxed_only") or "none",
                unres=", ".join(f"{s['temperature_c']:g}" for s in group if s["status"] == "unresolved") or "none",
                n=v["resolved_samples"],
                tc=f"{q['tc_ppm']:.2f}" if q else "no claim",
                v27=f"{q['vref_27']:.6f}" if q else "n/a",
                vr=f"{q['vref_min']:.6f}-{q['vref_max']:.6f}" if q else "n/a",
                iq=f"{q['iq_peak_ua']:.3f}" if q else "n/a",
                g=v["grade"], o="PASS" if v["original_pass"] else "FAIL",
            )
        )
    s = record["summary"]
    lines += [
        "",
        f"Samples: valid {len(by.get('valid', []))}, recovered {len(by.get('recovered', []))}, "
        f"relaxed only {len(by.get('relaxed_only', []))}, unresolved {len(by.get('unresolved', []))} "
        f"over {s['sweeps']} outer corners.",
        "",
        f"{s['sweeps_passing']} sweep(s) pass the DR-005 screen on resolved samples, "
        f"{s['sweeps_measured_fail']} fail it on resolved samples, and "
        f"{s['sweeps_with_unresolved_samples']} carry unresolved samples and make no TC claim "
        f"({s['outer_corners_with_open_samples']} of 45 outer corners).",
    ]
    return "\n".join(lines) + "\n"


def cmd_control(args):
    """A valid operating branch outside the screen limits must grade
    `measured_fail`, never `unresolved`: the stock core at tt / 3.30 V."""
    pin, pdk, versions = pdk_and_tools()
    stock = SIM / "output-voltage-tc" / "netlist-snapshots" / STOCK_SNAPSHOT
    body = stock.read_text().splitlines()
    if body[-1].strip() != ".end":
        raise ValueError(f"{stock.name} does not end with .end")
    stamp, git, now = sim_common.new_record_id()
    run_id = f"{stamp}-mixed-r1-qualification-control"
    out_dir = DECKS / run_id
    out_dir.mkdir(parents=True, exist_ok=False)
    (out_dir / ".spiceinit").write_text("set num_threads=1\n" + (SIM / "spiceinit").read_text())
    netlist = out_dir / "netlist_3.30v.cir"
    netlist.write_text("\n".join(
        ["* stock core, 3.30 V: the pinned bench's request netlist", ".param vsup=3.3"]
        + [f".option {o}" for o in ("wnflag=1", "reltol=1e-6", "vntol=1e-9", "abstol=1e-15")] + body[:-1]
    ) + "\n")
    deck = out_dir / "stock_tt_3.30v.cir"
    trace = deck.with_suffix(".txt")
    deck.write_text("\n".join([
        "* qualification control: stock core, tt, 3.30 V, the pinned sweep",
        f".lib {pdk.lib_file} tt", f".include {netlist.name}", ".temp -40", ".control", "save all",
        "set wr_singlescale", "set wr_vecnames", "dc temp -40 125 11",
        f"wrdata {trace.name} {' '.join(WR_VECTORS)}", "quit", ".endc", ".end", "",
    ]))
    run_probe(deck, out_dir, out_dir / "stock_tt_3.30v.ngspice.out")
    scale, columns = parse_wrdata(trace)
    samples = local_grid_samples(scale, columns, 3.30, "stock_control")
    off = [s["temperature_c"] for s in samples if s["status"] != "valid"]
    verdict = corner_verdict(samples, None)
    record = {
        "record_id": run_id, "timestamp": now.isoformat(timespec="seconds"), "git": git,
        "tools": versions, "deck": deck.name,
        "pdk": {"variant": pin["variant"], "open_pdks_commit": pin["open_pdks_commit"],
                "installed_commit": pdk.installed_commit, "matches_pin": pdk.matches_pin},
        "off_branch_samples_c": off, "verdict": verdict,
        "rows_returned": len(scale),
        "samples": samples,
    }
    write_record(record)
    print(f"records/{run_id}.json: off-branch samples {off or 'none'}; grade {verdict['grade']}; "
          + (f"tc {verdict['quantities']['tc_ppm']:.2f} ppm/degC" if verdict.get("quantities") else ""))
    return 0


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("probes", help="run the exact-point recovery recipes locally")
    p.add_argument("--forward", required=True, type=Path, help="forward qualified-replay record (.json)")
    c = sub.add_parser("check", help="join replays and probes into a qualification record")
    c.add_argument("--forward", required=True, type=Path)
    c.add_argument("--reverse", type=Path, help="a reverse qualified-replay record (.json)")
    c.add_argument("--probes", type=Path, help="a probes record (.json)")
    sub.add_parser("control", help="stock core at tt / 3.30 V: a valid branch that fails the limits")
    args = parser.parse_args(argv)
    return {"probes": cmd_probes, "check": cmd_check, "control": cmd_control}[args.command](args)


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except (cr.HarnessError, ValueError, OSError, subprocess.TimeoutExpired) as err:
        sys.exit(f"qualification: {err}")
