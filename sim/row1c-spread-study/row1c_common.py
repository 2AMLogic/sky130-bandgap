"""Shared pieces of the issue #956 deterministic spread study: the circuits,
the deck edits and one labeled-group batch record writer.

Three schematic-level circuits, every one edited from committed netlist
snapshots; `design/` is never touched.

- `stock`: the archived stock TC snapshot, unedited.
- `renull-divider`: the archived #1029 snapshot, unedited.
- `low-gain-<f>`: `tc-curvature-candidates/low_gain.py`'s edit of the stock
  snapshot -- a 24-unit Q2, a 12-unit R1, a re-nulled R2 of 66 coarse + `f`
  fine units per leg and a 4 + 75 narrow-unit output divider. `f` is the
  centring lever: one fine unit is about 1.94 mV at the tap (`tt`, 27 C).

Every multi-corner run is one batch record built from labeled `klt sim`
requests (`batch_sim.build_adhoc_group`, one netlist per label) so a whole
study set is one fleet round. Nothing runs locally.
"""

import json
import os
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SIM = HERE.parent
sys.path.insert(0, str(SIM / "bin"))
sys.path.insert(0, str(SIM / "tc-curvature-candidates"))
sys.path.insert(0, str(SIM / "tc-curvature-candidates" / "qualification"))

import batch_sim  # noqa: E402
import low_gain as lg  # noqa: E402
import run_candidates as rc  # noqa: E402
import run_large_pair as rl  # noqa: E402
import sim_common  # noqa: E402
from injector_common import write_batch_log  # noqa: E402

cr = sim_common.load_corner_run()
SLUG = HERE.name
STOCK_SNAPSHOT = SIM / "output-voltage-tc/netlist-snapshots/20261112-072452-f9871d93.spice"
RENULL_SNAPSHOT = SIM / (
    "tc-curvature-candidates/netlist-snapshots/"
    "20270101-151754-bd32e103-renull-divider-output-voltage-tc.spice"
)
SUPPLY_V = 3.3
PROCESSES = ("tt", "ss", "ff", "sf", "fs")
GAIN_TEMPS_C = (-40, 27, 125)
OUTER_TEMP_C = 27  # the -40..125 C sweep is inside the deck
WAIT_S = rc.WAIT_S
TIMEOUT_S = rc.TIMEOUT_S
# The offset probe: a series source in front of the amplifier's VA input.
AMP_CARD = "XAMP VB VA GDRV TAIL VDD VSS error_amp"
AMP_CARD_VOS = "XAMP VB AMPVA GDRV TAIL VDD VSS error_amp"
VOS_CARD = "VOS AMPVA VA DC 0"
VOS_SWEEP = "v.xbg.vos -0.5m 0.5m 0.5m"  # the source lives inside bandgap_core
VOS_VALUES_V = (-0.5e-3, 0.0, 0.5e-3)
STOCK_N_R2_INST = 49 + 20  # n_r2_coarse (51 - 0.5 * 20 / 5) + n_r2_fine at n_r2_trim = 0
RENULL_N_R2_INST = 55 + 22
STOCK_N_R1 = 7
RENULL_N_R1 = 7
# low-gain centrings tried, by fine-unit count per R2 leg (66 coarse units each)
LOW_GAIN_CENTRINGS = {"f20": 20, "f21": 21, "f22": 22, "f23": 23}

SAMPLE_NAMES = ("vref", "va", "vb", "vbq", "gdrv", "tail", "core", "iq", "head_r1", "head_r2a", "head_r2b")


def low_gain_name(fine):
    return f"low-gain-f{fine}"


def stock_body():
    return cr.netlist_body(STOCK_SNAPSHOT)


def renull_body():
    """The #1029 candidate exactly as its 45-corner record netlisted it."""
    return cr.netlist_body(RENULL_SNAPSHOT)


def low_gain_body(fine):
    return lg.body(stock_body(), r2=(lg.R2_COARSE, fine))


def design_body(name):
    if name == "stock":
        return stock_body()
    if name == "renull-divider":
        return renull_body()
    if name.startswith("low-gain-f"):
        return low_gain_body(int(name[len("low-gain-f"):]))

    raise ValueError(f"unknown design {name}")


def head_mult(name):
    """Replica counts behind each head-chain drop (`n_*_ov`), per design."""
    if name == "stock":
        return {"r1": STOCK_N_R1 - 1, "r2a": STOCK_N_R2_INST - 1, "r2b": STOCK_N_R2_INST - 1}
    if name == "renull-divider":
        return {"r1": RENULL_N_R1 - 1, "r2a": RENULL_N_R2_INST - 1, "r2b": RENULL_N_R2_INST - 1}
    if name.startswith("low-gain-f"):
        fine = int(name[len("low-gain-f"):])
        r2 = lg.R2_COARSE + fine - 1
        return {"r1": lg.N_R1 - 1, "r2a": r2, "r2b": r2}
    raise ValueError(f"unknown design {name}")


def core_node(name):
    """The core's own output: VCORE behind the divider, else the VOUT pin."""
    return "v(vref)" if name == "stock" else "v(xbg.vcore)"


def with_offset_source(body):
    """Insert the series source in front of the amplifier's VA input.

    The amplifier senses `v(AMPVA) = v(VA) + VOS`; everything else on VA
    (Q1's emitter, the R2A chain) is unchanged. The loop answers a positive
    VOS by raising `I * R1`, so the output rises: the signed gain
    `dVREF/dVOS` is positive and is the offset gain.
    """
    if body.count(AMP_CARD) != 1 or any(ln.startswith("VOS ") for ln in body):
        raise ValueError("the deck does not carry exactly one stock amplifier card")
    at = body.index(AMP_CARD)
    return body[:at] + [VOS_CARD, AMP_CARD_VOS] + body[at + 1:]


def gain_measurements(name):
    """Per sweep point (VOS = -0.5, 0, +0.5 mV): the readings the operating-
    point check needs, then the gain as klt reports it from the sweep."""
    core = core_node(name)
    out = []
    for k in range(len(VOS_VALUES_V)):
        out += [
            cr.Measurement(f"vref_k{k}", f"v(vref)[{k}]", "V"),
            cr.Measurement(f"va_k{k}", f"v(xbg.va)[{k}]", "V"),
            cr.Measurement(f"vb_k{k}", f"v(xbg.vb)[{k}]", "V"),
            cr.Measurement(f"vbq_k{k}", f"v(xbg.vbq)[{k}]", "V"),
            cr.Measurement(f"gdrv_k{k}", f"v(gdrv)[{k}]", "V"),
            cr.Measurement(f"tail_k{k}", f"v(xbg.tail)[{k}]", "V"),
            cr.Measurement(f"core_k{k}", f"{core}[{k}]", "V"),
            cr.Measurement(f"iq_k{k}", f"-i(v1)[{k}]*1e6", "uA"),
            cr.Measurement(f"head_r1_k{k}", f"v(xbg.vbq)[{k}]-v(xbg.r1_hd2)[{k}]", "V"),
            cr.Measurement(f"head_r2a_k{k}", f"v(xbg.va)[{k}]-v(xbg.r2a_hd2)[{k}]", "V"),
            cr.Measurement(f"head_r2b_k{k}", f"v(xbg.vb)[{k}]-v(xbg.r2b_hd2)[{k}]", "V"),
        ]
    out += [
        cr.Measurement("gain_vv", "(v(vref)[2]-v(vref)[0])/1e-3", "V/V"),
        cr.Measurement("gain_lo_vv", "(v(vref)[1]-v(vref)[0])/0.5e-3", "V/V"),
        cr.Measurement("gain_hi_vv", "(v(vref)[2]-v(vref)[1])/0.5e-3", "V/V"),
    ]
    return out


def sample(values, k):
    """The per-point operating-point sample the shared check expects."""
    return {n: values.get(f"{n}_k{k}") for n in SAMPLE_NAMES}


# ngspice's `meas FIND ... AT=27` is a linear interpolation between the sweep's
# 26 C and 37 C points (indices 6 and 7); these expressions are that reading.
VREF27 = "(v(vref)[6]+(v(vref)[7]-v(vref)[6])/11)"
IQ27 = "(i(v1)[6]+(i(v1)[7]-i(v1)[6])/11)"


def tc_experiment():
    """The pinned output-voltage-tc bench without its `meas` cards.

    A labeled ad-hoc request is a scalar analysis, and klt only lets a
    measurement read a `meas` result inside an `analysis_steps[]` step. The
    two cards feed `vref_27`/`tc_ppm` and `iq_27_ua`, so those read the same
    interpolation as expressions instead; every limit is the bench's own.
    """
    exp, _, _ = rl.experiment("output-voltage-tc", "low-gain")
    exp.raw["deck"]["analyses"] = ["dc temp -40 125 11"]
    for m in exp.measurements:
        m.expr = m.expr.replace("vref27", VREF27).replace("vspan", "165").replace("supply27", IQ27)
    return exp


def tc_measurements(exp):
    analysis, lets, cards = batch_sim.split_analyses(list(exp.raw["deck"]["analyses"]))
    if cards or lets:
        raise ValueError("the TC request must be a scalar analysis without let/meas cards")
    return batch_sim.request_measurements(exp, lets, cards)


def gain_analysis():
    return {"kind": "dc", "args": VOS_SWEEP}


def request_measurements(measurements):
    """`cr.Measurement`s -> the request's `measurements[]` dicts."""
    return batch_sim.request_measurements(type("E", (), {"measurements": measurements})(), {}, [])


def labeled_group(label, work, body, corners, analysis, measurements, pin, spiceinit):
    """One `klt sim` request: the bench's solver options and supply, the
    edited body, and the corners it covers."""
    netlist = batch_sim.netlist_text(tc_experiment(), corners[0], body)
    return batch_sim.build_adhoc_group(
        label, work, netlist, pin, corners, analysis, measurements,
        spiceinit, TIMEOUT_S, capacity_wait_s=WAIT_S, runner_version_check="enforce", poll_interval_s=30,
    )


def dry_run(groups):
    for g in groups:
        print(f"{g.request_path} ({len(g.corners)} corners)")
    return 0


def run_labeled(groups, corners_dir, record_id, pdk, runner):
    """Submit every group at once, collect, and keep the raw evidence under
    `corners_dir` (request, netlist, report and one log per corner)."""
    try:
        outcomes = batch_sim.collect(groups, runner)
    except batch_sim.BatchError as err:
        raise cr.HarnessError(str(err)) from err
    lib_sha = batch_sim.sha256_file(pdk.lib_file)
    values, klt_corners, blockers, jobs = batch_sim.collect_values(outcomes, lib_sha)
    for o in outcomes:
        gdir = corners_dir / f"batch-{o.group.label}"
        gdir.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(o.group.request_path, gdir / "request.json")
        shutil.copyfile(o.group.netlist_path, gdir / "netlist.cir")
        if o.report_path:
            shutil.copyfile(o.report_path, gdir / "klt-report.json")
    for (process, temp, supply, label), kc in sorted(klt_corners.items(), key=lambda kv: str(kv[0])):
        name = f"{label}__{process}_{temp:g}c_{supply:.2f}v"
        write_batch_log(corners_dir, name, record_id, {"main": kc})
    for (process, temp, _, label), kc in klt_corners.items():
        failure = batch_sim.corner_failure(kc)
        if failure:
            blockers.append(f"{label} / {process} / {temp:g} C: {failure}")
    versions = sorted({str(j["engine_version"]) for j in jobs})
    execution = {
        "backend": "batch",
        "mechanism": "klt sim --backend batch (2am EDA batch fleet, Spot)",
        "requests": len(groups),
        "labels": [g.label for g in groups],
        "capacity_wait_s": WAIT_S,
        "jobs": jobs,
        batch_sim.WORKER_ENVIRONMENTS_TABLE: batch_sim.hoist_worker_environments(jobs),
        "remote_engine_versions": versions,
        "remote_instance_types": sorted({str(j["remote"].get("instance_type")) for j in jobs}),
        "corner_runtime_sum_s": round(sum(j["corner_runtime_sum_s"] or 0 for j in jobs), 1),
        "job_elapsed_sum_s": round(sum(j["job_elapsed_s"] or 0 for j in jobs), 1),
        "submit_to_collect_wall_s": round(sum(j["submit_to_collect_wall_s"] or 0 for j in jobs), 1),
        "local_pinned_lib_sha256": lib_sha,
        "remote_pdk_matches_pin": not any("model library sha256" in b for b in blockers),
        "blockers": blockers,
    }
    return values, klt_corners, blockers, execution


def tools_block(pdk, pin, execution):
    tools = cr.tool_versions() | {"klt": cr.first_line(["klt", "--version"])}
    tools["ngspice"] = (
        f"ngspice-{'/'.join(execution['remote_engine_versions'])} (remote, batch fleet "
        f"{'/'.join(execution['remote_instance_types'])}; not the dispatch host's ngspice)"
    )
    return tools


def snapshot_path(snapshots_dir, record_id, label):
    return snapshots_dir / f"{record_id}-{label}.spice"


def refuse_existing(paths):
    for path in paths:
        if path.exists():
            raise cr.HarnessError(f"{path} already exists; sim/ is append-only")


def record_paths(here, record_id, labels):
    """`setup_record_paths()` plus the same overwrite guard on the labeled
    snapshots this study writes instead of `<record_id>.spice`."""
    paths = sim_common.setup_record_paths(here, record_id)
    refuse_existing(snapshot_path(paths[1], record_id, label) for label in labels)
    return paths


def write_new(path, text):
    """Create an evidence file; an existing one is refused and left alone."""
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("x") as stream:
            stream.write(text)
    except FileExistsError as err:
        raise cr.HarnessError(f"{path} already exists; sim/ is append-only") from err


def record_link(target, records_dir):
    """A repo-relative path as a link from a record in `records_dir`."""
    return Path(os.path.relpath(cr.REPO_ROOT / target, records_dir)).as_posix()


def md_links(links):
    return [f"- [{k}]({record_link(v, HERE / 'records')})" for k, v in links.items()]


def write_study_record(record_paths, snapshots, record, md_text, runner):
    """Publish the raw evidence, then write the append-only record pair and
    one netlist snapshot per labeled group. `md_text` is the rendered record
    without its closing line; the append-only notice for `runner` closes it."""
    md_text = md_text.rstrip("\n") + "\n" + sim_common.append_only_notice(runner) + "\n"
    _, snapshots_dir, corners_dir, record_md, record_json, _ = record_paths
    files = [(snapshot_path(snapshots_dir, record["record_id"], label), "\n".join(body) + "\n")
             for label, body in snapshots]
    files += [(record_json, json.dumps(record, indent=2, sort_keys=True, allow_nan=False) + "\n"),
              (record_md, md_text)]
    refuse_existing(path for path, _ in files)
    sim_common.publish_run_evidence(corners_dir)
    for path, text in files:
        write_new(path, text)
    print(f"\nrecord  : {record_md.relative_to(sim_common.REPO_DIR)}")
    print(f"overall : {'PASS' if record['overall_pass'] else 'FAIL'}")
    return 0 if record["overall_pass"] else 2


def preflight():
    pin = cr.load_pin()
    pdk = sim_common.check_pdk_and_ngspice(pin, False, require_ngspice=False)
    return pin, pdk


def spiceinit():
    return cr.SPICEINIT_FILE.read_text()
