#!/usr/bin/env python3
"""DR-002's trim criteria (monotonic-in-code, downward span, LSB) on the
EXTRACTED routed layout, every code 0..-16 (issue #1010).

The layout routes code 0 only: the trim code is a metal option. The DUT body is
the pinned graph-mode extraction of `layout/bandgap-core/reports/LATEST`
(`post_layout_common.build_extracted_body()`, the same snapshot every other
post-layout bench measures). Code -k is CONSTRUCTED from it on each leg:

  * the drawn end of the fine chain (the last unit's `VA`/`VB` pin) is
    disconnected and left on a node of its own;
  * the extracted `VA`/`VB` parasitic-network terminal that sat on that pin is
    moved, unchanged, onto the tap: the terminal of the unit `k` units short of
    the end.

The k skipped units stay attached to the tap and carry no DC current. What this
omits is stated in every record (`CONSTRUCTION_NOTE`).

The tap map is derived from connectivity, cross-checked against device
placement and the layout record's own port table, and checked before anything
is submitted (`check_tap_map()`).

Grading and the fleet plumbing are `sim/trim-lsb-chained/`'s own, imported, so
no threshold is restated here. Re-run after a layout or extractor change with:

    sim/trim-lsb-extracted/run_trim_lsb_post_layout.py [--dry-run]

Exit status: 0 all checks passed, 2 record written with a failing check,
1 harness/batch error (no record; nothing is run locally).
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SIM_DIR = HERE.parent
REPO_ROOT = SIM_DIR.parent
SLUG = "trim-lsb-extracted"
BUILD_DIR = SIM_DIR / "build" / SLUG

sys.path.insert(0, str(SIM_DIR / "bin"))
sys.path.insert(0, str(REPO_ROOT / "scripts" / "ci"))
import batch_sim  # noqa: E402
import post_layout_common as plc  # noqa: E402
from content_hash import sha256_text  # noqa: E402
from script_module import load_script_module  # noqa: E402
from sim_common import (  # noqa: E402
    add_common_args,
    append_only_notice,
    check_pdk_and_ngspice,
    new_record_id,
    pdk_record_fields_compact,
    publish_run_evidence,
    render_pdk_tools_repo_state,
    render_record_id_experiment,
    run_cli,
    setup_record_paths,
    write_record,
)

rt = load_script_module(SIM_DIR / "trim-lsb-chained" / "run_trim_lsb_chained.py", "run_trim_lsb_chained")
cr = rt.cr

SCHEMATIC_RECORD = SIM_DIR / "trim-lsb-chained" / "records" / "20261112-224417-24a14a1.json"
CONFIG = rt.GRADED_CONFIG
CODES = rt.CHAINED_CODES
LEGS = (("A", "VA", 0), ("B", "VB", 1))
FINE_PER_LEG = 20
# `res_trim` is drawn as 4 rows of 10 units, serpentine (row 0 left to right);
# the leg of segment i is i % 2 and its chain position i // 2 from res_r2.
FINE_COLUMNS = 10

TITLE = "DR-002 fine-trim steps on the extracted routed layout (issue #1010)"

#: Model library in the fleet image's PDK; a deck list expands `$PDK_ROOT` on the executing host.
WORKER_LIB = "$PDK_ROOT/sky130A/libs.tech/combined/sky130.lib.spice"
DECK_TIMEOUT_S = 120  # per point; a point takes about 5 s on the fleet

CONSTRUCTION_NOTE = (
    "Code 0 is the extraction as drawn. Codes -1..-16 are CONSTRUCTED: on each leg the last fine unit's `VA`/`VB` "
    "pin is left on a node of its own, and the extracted `VA`/`VB` network terminal that sat on it (its Kron-reduced "
    "branch resistances and capacitance, values unchanged) is moved onto the tap terminal of the unit k short of "
    "the end. The k skipped units stay hung on the tap and carry no DC current; the tap net's own extracted star "
    "resistance stays between the unit terminals and its hub. OMITTED: no drawn metal exists for codes -1..-16, so "
    "the metal, via and contact resistance that a real re-routed tap would add or remove (between the tap and the "
    "`VA`/`VB` devices, in place of the drawn end connection) is not modelled. The step values are those of the "
    "extracted unit chain plus the code-0 `VA`/`VB` network, not of a routed code -k layout."
)

_NET_TAIL_RE = re.compile(r"__t\d+$")
_PLACE_RE = re.compile(r"^\* device instance \S+ \S+ \S+ (\S+),(\S+) res_high_po$")
_RES_RE = re.compile(r"^(X\S+) (\S+) (\S+) (\S+) sky130_fd_pr__res_high_po .*\bl=(\S+)")


def net_of(node: str) -> str:
    return _NET_TAIL_RE.sub("", node)


class TapMapError(cr.HarnessError):
    pass


def resistor_units(body: list[str]) -> dict[str, dict]:
    """{instance: {nodes, length_um, xy, line}} for every extracted resistor card."""
    units: dict[str, dict] = {}
    xy = None
    for i, line in enumerate(body):
        place = _PLACE_RE.match(line.strip())
        if place:
            xy = (float(place.group(1)), float(place.group(2)))
            continue
        m = _RES_RE.match(line.strip())
        if m:
            if xy is None or m.group(1) in units:
                raise TapMapError(f"{m.group(1)}: no placement annotation, or a duplicate instance")
            units[m.group(1)] = {"nodes": (m.group(2), m.group(3)), "length_um": float(m.group(5)), "xy": xy, "line": i}
            xy = None
    return units


def fine_chain(units: dict[str, dict], head_net: str, fine_um: float) -> list[dict]:
    """The fine units of one leg, ordered from the `res_r2` junction (position 0)
    to the drawn end on `head_net`. `vout_node` / `end_node` are each unit's
    terminals towards `res_r2` and towards `head_net`."""
    fine = {n: u for n, u in units.items() if u["length_um"] == fine_um}
    chain: list[dict] = []
    seen: set[str] = set()
    net = head_net
    while True:
        here = [n for n, u in fine.items() if n not in seen and net in map(net_of, u["nodes"])]
        if not here:
            break
        if len(here) != 1:
            raise TapMapError(f"{head_net} chain branches at net {net}: {sorted(here)}")
        name = here[0]
        a, b = fine[name]["nodes"]
        if net_of(a) == net_of(b):
            raise TapMapError(f"{name} is shorted on net {net_of(a)}")
        end, vout = (a, b) if net_of(a) == net else (b, a)
        seen.add(name)
        chain.append({"unit": name, "end_node": end, "vout_node": vout, "xy": fine[name]["xy"]})
        net = net_of(vout)
    coarse = [u for u in units.values() if u["length_um"] != fine_um and net in map(net_of, u["nodes"])]
    if len(coarse) != 1:
        raise TapMapError(f"{head_net} chain ends on net {net}, which does not join exactly one coarse unit")
    return chain[::-1]


def segment_index(unit_xy: tuple[float, float], all_xy: list[tuple[float, float]]) -> int:
    xs = sorted({x for x, _ in all_xy})
    ys = sorted({y for _, y in all_xy})
    if len(xs) != FINE_COLUMNS or len(ys) * len(xs) != len(all_xy):
        raise TapMapError(f"fine units are not a {FINE_COLUMNS}-column grid: {len(xs)} x {len(ys)}")
    row, col = ys.index(unit_xy[1]), xs.index(unit_xy[0])
    return row * FINE_COLUMNS + (col if row % 2 == 0 else FINE_COLUMNS - 1 - col)


def build_tap_map(body: list[str], sizing: dict) -> dict:
    """{"chains": {leg: [...]}, "taps": {code: {leg: {...}}}} from the extracted body."""
    units = resistor_units(body)
    for name, u in units.items():
        if net_of(u["nodes"][0]) == net_of(u["nodes"][1]):
            raise TapMapError(f"{name} is shorted on net {net_of(u['nodes'][0])}")
    fine_um = sizing["r_lseg_trim"]
    all_xy = [u["xy"] for u in units.values() if u["length_um"] == fine_um]
    if int(sizing["n_r2_fine"]) != FINE_PER_LEG or len(all_xy) != 2 * FINE_PER_LEG:
        raise TapMapError(f"expected {2 * FINE_PER_LEG} fine units, found {len(all_xy)}")
    chains: dict[str, list[dict]] = {}
    for leg, head, leg_no in LEGS:
        chain = fine_chain(units, head, fine_um)
        if len(chain) != FINE_PER_LEG:
            raise TapMapError(f"leg {leg}: {len(chain)} fine units in series, expected {FINE_PER_LEG}")
        for pos, u in enumerate(chain):
            seg = segment_index(u["xy"], all_xy)
            if seg != 2 * pos + leg_no:
                raise TapMapError(
                    f"leg {leg} position {pos} ({u['unit']}) is placed as segment {seg}, expected {2 * pos + leg_no}"
                )
            u["segment"] = seg
        chains[leg] = chain
    taps: dict[int, dict] = {}
    for code in CODES:
        taps[code] = {}
        for leg, _head, _n in LEGS:
            pos = FINE_PER_LEG - 1 + code
            u = chains[leg][pos]
            taps[code][leg] = {
                "unit": u["unit"],
                "position": pos,
                "layout_port": f"res_trim.R{u['segment']}_B",
                "node": u["end_node"],
                "net": net_of(u["end_node"]),
            }
    return {"chains": chains, "taps": taps}


def check_tap_map(body: list[str], tap_map: dict, sizing: dict) -> None:
    """Raise `TapMapError` if a tap is absent, two codes resolve to the same
    node, adjacent codes differ by other than one fine unit per leg, a unit is
    shorted, or a tap is not the port the layout ladder names for its code."""
    units = resistor_units(body)
    problems: list[str] = []
    for name, u in units.items():
        if net_of(u["nodes"][0]) == net_of(u["nodes"][1]):
            problems.append(f"{name} is shorted on net {net_of(u['nodes'][0])}")
    if problems:
        raise TapMapError("tap map check failed: " + "; ".join(problems))
    taps = tap_map["taps"]
    for leg, _head, leg_no in LEGS:
        positions: dict[int, int] = {}
        nets: dict[str, int] = {}
        # from the netlist, not from `tap_map`: position p is the junction towards `VA`/`VB` of the p-th unit
        chain = fine_chain(units, _head, sizing["r_lseg_trim"])
        junctions = [net_of(u["end_node"]) for u in chain]
        for code in CODES:
            tap = (taps.get(code) or {}).get(leg)
            if tap is None:
                problems.append(f"code {code} leg {leg}: no tap")
                continue
            unit = units.get(tap["unit"])
            if unit is None or tap["node"] not in unit["nodes"]:
                problems.append(f"code {code} leg {leg}: tap {tap['unit']}/{tap['node']} is absent from the netlist")
                continue
            net = net_of(tap["node"])
            if tap["net"] != net:
                problems.append(f"code {code} leg {leg}: tap names net {tap['net']}, its node is on {net}")
            if net in nets:
                problems.append(f"codes {nets[net]} and {code} leg {leg} resolve to the same node {net}")
            nets[net] = code
            if net not in junctions:
                problems.append(f"code {code} leg {leg}: net {net} is not a junction of the fine chain")
                continue
            pos = positions[code] = junctions.index(net)
            if (tap["unit"], tap["node"]) != (chain[pos]["unit"], chain[pos]["end_node"]):
                problems.append(
                    f"code {code} leg {leg}: tap {tap['unit']}/{tap['node']} is not the chain's terminal at position "
                    f"{pos} ({chain[pos]['unit']}/{chain[pos]['end_node']})"
                )
            if pos != FINE_PER_LEG - 1 + code:
                problems.append(
                    f"code {code} leg {leg}: tap is at position {pos}, expected {FINE_PER_LEG - 1 + code}"
                )
            want = f"res_trim.R{2 * (FINE_PER_LEG - 1 + code) + leg_no}_B"
            if tap["layout_port"] != want:
                problems.append(f"code {code} leg {leg}: tap is {tap['layout_port']}, layout ladder says {want}")
        for code in sorted(positions):
            if code + 1 in positions and positions[code + 1] - positions[code] != 1:
                problems.append(
                    f"codes {code} -> {code + 1} leg {leg}: differ by {positions[code + 1] - positions[code]} "
                    "fine units, expected 1"
                )
    if problems:
        raise TapMapError("tap map check failed: " + "; ".join(problems))


def body_at_code(body: list[str], tap_map: dict, code: int) -> list[str]:
    """The extracted body with `VA`/`VB` re-connected to `code`'s taps (see the
    module docstring). Code 0 (the drawn taps) returns the body unchanged."""
    out = list(body)
    units = resistor_units(body)
    for leg, _head, _n in LEGS:
        last = tap_map["chains"][leg][-1]
        drawn, tap = last["end_node"], tap_map["taps"][code][leg]["node"]
        if drawn == tap:
            continue
        unit_line = units[last["unit"]]["line"]
        moved = 0
        for i, line in enumerate(out):
            if line.startswith("*"):
                continue
            tokens = line.split()
            if drawn not in tokens:
                continue
            if i != unit_line:
                moved += 1
            new = f"trimend_{leg}" if i == unit_line else tap
            out[i] = " ".join(new if t == drawn else t for t in tokens)
        if not moved:
            raise TapMapError(f"leg {leg}: no parasitic card on the drawn end node {drawn}")
    return out


def junction_resistance(body: list[str], tap_map: dict) -> dict[str, list[float]]:
    """Per leg, the extracted net resistance (ohm, both star branches) between
    each pair of adjacent fine units, from the `res_r2` end."""
    cards = [t for t in (line.split() for line in body if line.startswith("R")) if len(t) == 4]
    out = {}
    for leg, _head, _n in LEGS:
        nets = [net_of(u["end_node"]) for u in tap_map["chains"][leg][:-1]]
        out[leg] = [sum(float(t[3]) for t in cards if t[2] == net) for net in nets]
    return out


def determination(checks: list[dict]) -> list[str]:
    """One PASS/FAIL count per DR-002 criterion over the 15 corners."""
    out = []
    for name in ("collapse_free", "monotonic", "range_covers_mc_spread", "range_covers_current_mc_spread",
                 "lsb_comfortable"):
        mine = [c for c in checks if c["name"].startswith(name + "[")]
        ok = sum(1 for c in mine if c["pass"])
        out.append(f"- `{name}`: **{'PASS' if ok == len(mine) else 'FAIL'}** ({ok}/{len(mine)} corners)")
    return out


def build_body(args, pdk, run_dir: Path) -> tuple[list[str], dict]:
    return plc.build_extracted_body(
        cr, pdk, run_dir, HERE / "parasitics-snapshot",
        str(rt.TB_SCH.relative_to(REPO_ROOT)), extraction_mode=plc.EXTRACTION_MODE_GRAPH,
    )


INPUTS_TAG = "trim_inputs_sha256"


def inputs_digest(netlist: str, deck: str, init_lines: list[str]) -> str:
    """Identity of what one point simulates. It is echoed by the deck, so a
    job's logs say which inputs it was submitted with."""
    return sha256_text(json.dumps([netlist, deck, init_lines]))


def deck_text(process: str, lib: str, digest: str | None = None) -> str:
    """One point's deck: the lines `klt sim` composes for a corner of
    `sim/trim-lsb-chained/`'s request, plus a `sha256sum` of the worker's model
    library so the record can check which models actually ran."""
    return "\n".join(
        ["* trim post-layout corner deck, generated, do not edit",
         f".lib {lib} {process}",
         ".include netlist.cir",
         f".temp {rt.TEMP_C}",
         *(spice for _name, spice in rt.MEASUREMENTS),
         ".control",
         *([f"echo {INPUTS_TAG} {digest}"] if digest else []),
         "save all",
         f"dc {rt.TEMP_SWEEP_ARGS}",
         f"shell sha256sum {lib}",
         "quit",
         ".endc",
         ".end", ""]
    )


def unit_id(supply: float, code: int, process: str) -> str:
    return f"{rt.Job(CONFIG, supply, code).name}_{process}"


def write_request(body, tap_map, pdk, out_dir: Path, timeout_s: int) -> tuple[Path, dict[str, str], dict[str, str]]:
    """One deck-list request holding all 255 points, so the grid is one fleet
    job (one instance launch). Returns (request_path, {netlist name: sha256},
    {unit id: inputs digest})."""
    saved = rt.with_vref_saved(body)
    init_lines = batch_sim.spiceinit_lines((SIM_DIR / "spiceinit").read_text())
    decks, hashes, digests = [], {}, {}
    for supply in rt.SUPPLIES:
        for code in CODES:
            name = rt.Job(CONFIG, supply, code).name
            # klt resolves `.include netlist.cir` beside each deck, so each netlist has its own deck directory
            deck_dir = out_dir / name
            deck_dir.mkdir(parents=True, exist_ok=True)
            netlist_text = "\n".join(
                [f"* {SLUG} {name} -- generated by sim/{SLUG}/run_trim_lsb_post_layout.py, do not edit",
                 f".param vsup={supply}"] + body_at_code(saved, tap_map, code) + [""]
            )
            (deck_dir / "netlist.cir").write_text(netlist_text, encoding="utf-8", newline="\n")
            hashes[name] = sha256_text(netlist_text)
            for process in rt.PROCESSES:
                uid = unit_id(supply, code, process)
                digests[uid] = inputs_digest(netlist_text, deck_text(process, WORKER_LIB), init_lines)
                (deck_dir / f"{process}.cir").write_text(deck_text(process, WORKER_LIB, digests[uid]))
                decks.append({"id": uid, "deck": f"{name}/{process}.cir", "timeout_s": timeout_s})
    request = {
        "backend": "batch",
        "engine": "ngspice",
        "models": {"pdk": pdk.variant},
        "decks": decks,
        "options": {"ngspice_init": init_lines,
                    "max_workers": 16},  # the fleet instances have 16 vCPU
        "batch": {
            "capacity_wait_s": rt.BATCH_CAPACITY_WAIT_S,
            "runner_version_check": rt.BATCH_RUNNER_VERSION_CHECK,
            "poll_interval_s": rt.BATCH_POLL_INTERVAL_S,
            # the real whole-job bound; the default is the fully serial sum of the deck timeouts
            "job_timeout_s": batch_sim.FLEET_JOB_CEILING_S - batch_sim.FLEET_JOB_OVERHEAD_S,
        },
    }
    path = out_dir / "request.json"
    path.write_text(json.dumps(request, indent=2, sort_keys=True) + "\n")
    return path, hashes, digests


def check_job_inputs(report: dict, outdir: Path, digests: dict[str, str], *, attached: bool) -> None:
    """Refuse a job that was not submitted from the inputs about to be
    recorded (`--attach` to an older job: klt compares deck ids only). Every
    digest a log carries must match and every passing unit must carry one. An
    attached job that reports none at all cannot be identified."""
    problems, verified = [], 0
    for unit in report["units"]:
        uid = unit.get("id")
        log = outdir / str(uid) / "stdout.bin"
        text = log.read_text(errors="replace") if log.is_file() else ""
        seen = set(re.findall(rf"^{INPUTS_TAG} ([0-9a-f]{{64}})\s*$", text, re.M))
        if seen and seen == {digests.get(uid)}:
            verified += 1
        elif seen or unit.get("status") == "pass":
            problems.append(f"{uid}: {'different inputs' if seen else 'no inputs digest'}")
    if problems or (attached and not verified):
        raise batch_sim.BatchError(
            f"the job's inputs are not the ones being recorded ({len(problems)} unit(s) refused, {verified} "
            f"verified): {problems[:5]}"
        )


def run_batch(request_path: Path, attach: str | None) -> dict:
    """Submit (or `--attach` to) the one fleet job. Nothing runs locally."""
    cmd = ["klt", "sim", str(request_path), "--backend", "batch", "--format", "json",
           "-o", str(request_path.parent / "klt-out")]
    if attach:
        cmd += ["--attach", attach]
    proc = subprocess.run(cmd, capture_output=True, text=True, stdin=subprocess.DEVNULL)
    try:
        report = json.loads(proc.stdout)
        units = report["units"]
    except (json.JSONDecodeError, KeyError, TypeError) as exc:
        raise batch_sim.BatchError(
            f"klt sim exited {proc.returncode} with no deck report: {(proc.stderr + proc.stdout)[-3000:]}"
        ) from exc
    # A deck that failed or timed out on its own is a result (graded UNGRADED). A job-level
    # diagnostic (`batch_job_failed`, `batch_poll_timeout`, ...) with nothing passing is not.
    job_level = [d for u in units for d in u.get("diagnostics") or [] if str(d.get("code", "")).startswith("batch_")]
    if not units or (job_level and not any(u.get("status") == "pass" for u in units)):
        raise batch_sim.BatchError(f"the fleet job did not run: {job_level[:1] or report}")
    (request_path.parent / "klt-report.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    return report


_MEAS_RE = re.compile(r"^(vref_\w+)\s*=\s*([-+0-9.eE]+)", re.M)
_SHA_RE = re.compile(r"^([0-9a-f]{64})\s+" + r"\S*sky130\.lib\.spice", re.M)


def fold_results(report: dict, outdir: Path) -> tuple[dict, dict, set[str]]:
    """-> (results, missing {key: reason}, model-library sha256s seen on the
    worker; "unreported" stands for a unit that printed none)."""
    units = {u["id"]: u for u in report["units"]}
    results, missing, lib_shas = {}, {}, set()
    for supply in rt.SUPPLIES:
        for code in CODES:
            for process in rt.PROCESSES:
                key = (CONFIG, process, supply, code)
                uid = unit_id(supply, code, process)
                unit = units.get(uid)
                if unit is None:
                    missing[key] = "no unit returned"
                    continue
                log = outdir / uid / "stdout.bin"
                text = log.read_text(errors="replace") if log.is_file() else ""
                sha = _SHA_RE.search(text)
                vals = {n: float(v) for n, v in _MEAS_RE.findall(text)}
                if unit.get("status") != "pass" or any(n not in vals for n, _ in rt.MEASUREMENTS):
                    missing[key] = f"{unit.get('status')}: {[d.get('message') for d in unit.get('diagnostics') or []]}"
                    continue
                lib_shas.add(sha.group(1) if sha else "unreported")
                v27, vmin, vmax = vals["vref_27"], vals["vref_min"], vals["vref_max"]
                results[key] = {"vref_27": v27, "vref_min": vmin, "vref_max": vmax,
                                # undefined for a fully collapsed output; no check here uses it
                                "tc_ppm": (vmax - vmin) / (v27 * rt.VSPAN_C) * 1e6 if v27 else None}
    return results, missing, lib_shas


def compare_with_schematic(results: dict, schematic: dict) -> list[dict]:
    """Per-corner span / step next to the schematic record; None where a side is incomplete."""
    rows = []
    for supply in rt.SUPPLIES:
        for proc in rt.PROCESSES:
            rows.append({
                "process": proc, "supply_v": supply,
                "post": rt.corner_summary(results, CONFIG, proc, supply),
                "schematic": rt.corner_summary(schematic, CONFIG, proc, supply),
            })
    return rows


def render_record(r: dict) -> str:
    results = rt.parse_results_json(r["results"])
    lp = r["layout_provenance"]
    snap = lp["parasitics_snapshot"]
    L: list[str] = [f"# Record {r['record_id']}", ""]
    add = L.append
    L.extend(render_record_id_experiment(r["record_id"], SLUG, TITLE))
    add("- **Claim**: issue #1010 -- DR-002's monotonic-in-code, downward span, LSB and collapse-free criteria on a "
        "body derived from the extracted layout, all 17 codes 0..-16 x 5 processes x 3 supplies. Thresholds are "
        "those of `sim/trim-lsb-chained/run_trim_lsb_chained.py::evaluate()`, unchanged.")
    add(f"- **Netlist provenance**: extracted. Layout record `{lp['layout_record_id']}`; GDS sha256 "
        f"`{lp['layout_gds_source']['sha256']}`; extracted netlist `{snap['spice']}` sha256 "
        f"`{snap['pex_spice_sha256']}`; extraction mode `{snap['extraction_mode']}`, klt `{snap['klt_version']}`. "
        f"Layout LVS verdict: {json.dumps(lp['layout_lvs'])}. Testbench `{rt.TB_SCH.relative_to(REPO_ROOT)}`; "
        f"code-0 body snapshot `{r['links']['snapshot']}`.")
    add("- **How codes other than 0 were built**: " + CONSTRUCTION_NOTE)
    add("- **Startup injector**: IN this bench (it is part of the extracted cell). Schematic record "
        f"`{SCHEMATIC_RECORD.stem}` says `startup_injector_in_bench: false`, so the comparison below is not like "
        "for like: a difference is layout parasitics, the injector and the construction above together.")
    L.extend(render_pdk_tools_repo_state({**r, "jobs": None}))
    e = r["execution"]
    add(f"- **Execution**: one Spot batch fleet job, `klt sim --backend batch` deck-list request (job "
        f"`{e['job_id']}`, {e['units']} decks, instance `{e['instance_type']}`, worker klt `{e['klt_version']}`, "
        f"ngspice `{e['engine_version']}`; client `{r['klt_version']}`). A single job avoids one instance launch per "
        "(code, supply); each deck carries the lines `klt sim` composes for a corner of the schematic bench. Model "
        f"library sha256 read on the worker {'matches' if r['models_sha_match'] else '**DOES NOT MATCH**'} the "
        "pinned local one.")
    add("- **Corner matrix**: process tt/ss/ff/sf/fs x supply 2.97/3.30/3.63 V x codes 0..-16 = 255 points, each "
        f"with the in-deck `dc {rt.TEMP_SWEEP_ARGS}` sweep. Span, LSB, steps and monotonicity use VREF at 27 C; "
        "`collapse_free` uses vref_max over -40..125 C.")
    add("- **Statistical convention**: N/A (deterministic corner sweep, not a distribution claim).")
    if r["missing_points"]:
        add(f"- **MISSING/NONCONVERGENT POINTS ({len(r['missing_points'])})**: "
            + "; ".join(f"`{k}`: {v}" for k, v in r["missing_points"].items()))
    add("")
    add("## Determination")
    add("")
    L.extend(determination(r["checks"]))
    add("")
    jr = [x for leg in r["junction_resistance_ohm"].values() for x in leg]
    add(f"Read the step sizes with this limit: the extraction puts {min(jr):.1f} to {max(jr):.1f} ohm of net "
        "resistance between adjacent fine units, which every step includes on top of the unit model's own "
        "resistance. Issue #990 (`sim/pex-native/README.md`, 'Disposition') holds as a leading hypothesis, not a "
        "result, that part of this duplicates the head/contact term the unit model already carries; issue #1003 "
        "waits for an extractor release that changes how resistor ends are modelled. Until this bench is re-run "
        "on it, the post-layout step, span and LSB are what this pinned extraction yields. No threshold is changed "
        "and this record does not rule on DR-002 or DR-005.")
    add("")
    add("## Tap map (checked before submission)")
    add("")
    add("Unit is the extracted instance, terminal is its pin towards `VA`/`VB`, net is the extracted net. Position "
        "counts fine units from the `res_r2` junction; the placement of every unit agrees with its layout port.")
    add("")
    add("| code | leg A port | unit / terminal | net | position | leg B port | unit / terminal | net | position |")
    add("|---|---|---|---|---|---|---|---|---|")
    for code in CODES:
        cells = []
        for leg, _h, _n in LEGS:
            t = r["tap_map"][str(code)][leg]
            cells.append(f"{t['layout_port']} | `{t['unit']}` / `{t['node']}` | `{t['net']}` | {t['position']}")
        add(f"| {code} | " + " | ".join(cells) + " |")
    add("")
    add("## Post-layout vs schematic record, per corner")
    add("")
    add("LSB is span/16 (the mean step). Delta is post-layout minus schematic. The schematic side has no startup "
        "injector.")
    add("")
    add("| process | supply (V) | VREF27 @0 (V) | VREF27 @-16 (V) | span post / sch / delta (mV) | "
        "LSB post / sch / delta (mV) | min step post / sch (mV) | max step post / sch (mV) |")
    add("|---|---|---|---|---|---|---|---|")
    for row in r["comparison"]:
        p, s = row["post"], row["schematic"]
        head = f"| {row['process']} | {row['supply_v']:.2f} |"
        if p is None or s is None:
            add(head + " INCOMPLETE | | | | | |")
            continue
        add(head + f" {p['v0']:.6f} | {p['v16']:.6f} | {p['span_mv']:.3f} / {s['span_mv']:.3f} / "
            f"{p['span_mv'] - s['span_mv']:+.3f} | {p['lsb_mv']:.4f} / {s['lsb_mv']:.4f} / "
            f"{p['lsb_mv'] - s['lsb_mv']:+.4f} | {p['step_min_mv']:.4f} / {s['step_min_mv']:.4f} | "
            f"{p['step_max_mv']:.4f} / {s['step_max_mv']:.4f} |")
    add("")
    add("## VREF(27 C) (V) by code, tt")
    add("")
    add("| code | " + " | ".join(f"{v:.2f} V" for v in rt.SUPPLIES) + " |")
    add("|---|" + "---|" * len(rt.SUPPLIES))
    for code in CODES:
        cells = [results.get((CONFIG, "tt", v, code)) for v in rt.SUPPLIES]
        add(f"| {code} | " + " | ".join("MISSING" if m is None else f"{m['vref_27']:.6f}" for m in cells) + " |")
    add("")
    add("Every other corner's per-code data is in the record JSON.")
    add("")
    add("## Checks")
    add("")
    for c in r["checks"]:
        add(f"- {'PASS' if c['pass'] else 'FAIL'} `{c['name']}` — {c['detail']}")
    n_fail = sum(1 for c in r["checks"] if not c["pass"])
    add("")
    add(f"- **Overall: {'PASS' if r['overall_pass'] else 'FAIL'}** ({n_fail} check(s) failed of {len(r['checks'])})")
    add("")
    add("## Request netlists")
    add("")
    add("One netlist per (supply, code), shared by that pair's five process decks.")
    add("")
    add("| netlist | sha256 |")
    add("|---|---|")
    for name, sha in r["request_netlist_sha256"].items():
        add(f"| {name} | `{sha[:16]}` |")
    add("")
    add("- **Links**:")
    add(f"  - runner: `sim/{SLUG}/run_trim_lsb_post_layout.py`")
    add(f"  - schematic-level record: `{SCHEMATIC_RECORD.with_suffix('.md').relative_to(REPO_ROOT)}`")
    add(f"  - logs and exact requests/netlists: `{r['links']['corners_dir']}`")
    add(f"  - record_json: `{r['links']['json']}`")
    add(f"- **Timestamp / author**: {r['timestamp']}, {r['author']}")
    add(f"- **Supersedes**: {r['supersedes'] or '(none specified)'}")
    add("")
    add(append_only_notice(f"sim/{SLUG}/run_trim_lsb_post_layout.py"))
    add("")
    return "\n".join(L)


def verify(args) -> int:
    pin = cr.load_pin()
    pdk = check_pdk_and_ngspice(pin, args.allow_pdk_mismatch, verbose=False)
    sizing = rt.read_design_sizing()
    record_id, git_info, now = new_record_id()
    run_dir = BUILD_DIR / record_id

    body, layout_provenance = build_body(args, pdk, run_dir)
    tap_map = build_tap_map(body, sizing)
    check_tap_map(body, tap_map, sizing)
    requests_dir = run_dir / "request"
    request_path, netlist_hashes, input_digests = write_request(body, tap_map, pdk, requests_dir, args.timeout)
    print(f"record id  : {record_id}")
    print(f"layout     : {layout_provenance['layout_record_id']}")
    print(f"request    : {request_path.relative_to(REPO_ROOT)}")
    if args.dry_run:
        print("(dry run: nothing submitted, nothing written under sim/ records)")
        return 0

    record_paths = setup_record_paths(HERE, record_id, with_snapshot=True)
    _, snapshots_dir, corners_dir, record_md, record_json, snapshot = record_paths
    try:
        report = run_batch(request_path, args.attach)
        check_job_inputs(report, requests_dir / "klt-out", input_digests, attached=bool(args.attach))
    except batch_sim.BatchError as err:
        print(f"{SLUG}: batch error: {err}", file=sys.stderr)
        return 1
    outdir = requests_dir / "klt-out"
    results, missing, lib_shas = fold_results(report, outdir)
    env = report.get("environment") or {}
    remote = env.get("remote") or {}
    execution = {
        "job_id": remote.get("job_id"), "instance_type": remote.get("instance_type"),
        "engine_version": env.get("engine_version"), "klt_version": env.get("klt_version"),
        "fleet_elapsed_s": remote.get("elapsed_seconds"), "units": len(report["units"]),
        "klt_status": report.get("status"), "worker_models_sha256": sorted(lib_shas),
    }

    local_sha = batch_sim.sha256_file(pdk.lib_file)
    sha_match = lib_shas == {local_sha}
    checks = rt.evaluate(results, missing, lumped_crosscheck=False)
    if not sha_match:
        checks.append({"name": "models_lib_sha256", "pass": False,
                       "detail": f"worker model library sha256 {sorted(lib_shas)} differs from the pinned local one"})
    overall = all(c["pass"] for c in checks)
    schematic = rt.parse_results_json(json.loads(SCHEMATIC_RECORD.read_text())["results"])

    snapshots_dir.mkdir(parents=True, exist_ok=True)
    snapshot.write_text("\n".join(body) + "\n.end\n")
    corners_dir.mkdir(parents=True, exist_ok=True)
    for name in ("request.json", "klt-report.json"):
        shutil.copyfile(requests_dir / name, corners_dir / name)
    for name in netlist_hashes:
        shutil.copytree(requests_dir / name, corners_dir / name)
    for unit in report["units"]:
        log = outdir / unit["id"] / "stdout.bin"
        if log.is_file():
            shutil.copyfile(log, corners_dir / f"{unit['id']}.log")

    record = {
        "record_id": record_id,
        "timestamp": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "author": args.author or cr.default_author(),
        "supersedes": args.supersedes,
        "sizing": sizing,
        "pdk": pdk_record_fields_compact(pdk),
        "tools": cr.tool_versions(),
        "klt_version": cr.first_line(["klt", "--version"]) if hasattr(cr, "first_line") else "klt",
        "local_models_sha256": local_sha,
        "models_sha_match": sha_match,
        "git": git_info,
        "execution": execution,
        "layout_provenance": layout_provenance,
        "startup_injector_in_bench": True,
        "construction": CONSTRUCTION_NOTE,
        "junction_resistance_ohm": junction_resistance(body, tap_map),
        "tap_map": {str(c): legs for c, legs in tap_map["taps"].items()},
        "results": {f"{c}|{p}|{v}|{k}": m for (c, p, v, k), m in results.items()},
        "missing_points": {f"{c}|{p}|{v}|{k}": why for (c, p, v, k), why in missing.items()},
        "comparison_record": str(SCHEMATIC_RECORD.relative_to(REPO_ROOT)),
        "comparison": compare_with_schematic(results, schematic),
        "request_netlist_sha256": netlist_hashes,
        "checks": checks,
        "overall_pass": overall,
        "links": {
            "corners_dir": str(corners_dir.relative_to(REPO_ROOT)) + "/",
            "json": str(record_json.relative_to(REPO_ROOT)),
            "record": str(record_md.relative_to(REPO_ROOT)),
            "snapshot": str(snapshot.relative_to(REPO_ROOT)),
        },
    }
    return write_record(
        record_paths, record, render_record(record), overall=overall,
        publish=publish_run_evidence, default=str, print_logs=False,
    )


def main(argv: list[str]) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    add_common_args(p, timeout_default=DECK_TIMEOUT_S)
    p.add_argument("--attach", metavar="JOB_ID", default=None,
                   help="collect an already-submitted fleet job instead of launching one; refused unless its "
                        "logs carry these inputs' digests")
    return verify(p.parse_args(argv))


if __name__ == "__main__":
    run_cli(main, prog="run_trim_lsb_post_layout")
