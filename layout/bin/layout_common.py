#!/usr/bin/env python3
"""Shared helpers for the `layout/bin/gen_bandgap_*.py` CLI scripts.

`gen_bandgap_routed.py` (issue #62) drives `klt` as a subprocess and composes
block placements. Mirrors `sim/bin/sim_common.py`'s role for the `sim/`
scripts (issue #169, after five prior `loom:hermit` dedupe rounds on that
module: #153, #154, #160, #162, #163):

    run_klt_json()   runs `klt <args> --format json` and parses the stdout
                     envelope, tolerating a caller-supplied set of "still
                     carries a payload" exit codes (e.g. `klt drc`'s 3)
    klt_gen()        runs `klt gen <generator>` for one BLOCKS entry and
                     writes its report alongside the generated GDS
    write_synthetic_gen_report()
                     writes the hand-written `schema_version: 1`
                     `generator_report` this repo declares for a cell no
                     `klt gen` generator produced -- a drawn overlay, or the
                     routed inner cell the outer guard-ring pass places
                     (issue #804, deduped out of `met1_bus.py`,
                     `hv_legality.py` and `gen_bandgap_routed.py`)
    klt_draw_overlay()
                     writes one overlay's `klt draw` params, runs `klt draw`
                     and declares the zero-area report above for it (issue
                     #804, deduped out of `met1_bus.py` and `hv_legality.py`)
    run_venv_script()
                     runs one `layout/bin/<script>` under the layout venv's
                     `klayout.db` interpreter and parses its `-o` JSON report
                     (issue #804; moved here from `routed_gates.py` by issue
                     #860 so `routed_gates.run_met2_drc()` and
                     `hv_legality.run_supply_erc()` share it with no edge
                     between them)
    git()            runs one `git -C <repo_root> <args>` and returns its
                     stripped stdout (issue #253, deduped out of
                     `gen_bandgap_routed.py` and `render-record.py`)
    klt_version()    runs `klt --version` and returns its stripped stdout
                     (issue #257, deduped out of `render-record.py` and
                     `routed_record.py`)
    git_repo_state() returns the (sha, branch, dirty) tuple used to stamp
                     record.md provenance (issue #263, deduped out of
                     `render-record.py` and `routed_record.py`)
    r2_leg_length()  drawn vs. specified length of one R2 divider leg (issue
                     #91; moved here from `gen_bandgap_routed.py` by issue
                     #781 together with the sizing constants it reads, so
                     `BLOCKS` and `routed_record.py` state them once)
    klt_requirements_pin(repo_root)
                     returns the `klayout-tools` requirement line of
                     `layout/requirements.txt` in either form the pin has
                     taken (`==<version>` or `@ git+...`), or "" (issue #758,
                     deduped out of `measure_combine_devices_determinism.py`
                     and `measure_fixed_offset_variants.py`, whose inline
                     copies only knew the `@` form and went silently empty
                     when #448 moved the pin to PyPI)
    require_file(path, what, prog=...)
                     the CLI input guard: returns `path` when it is a file,
                     else raises SystemExit "<prog>: <what> not found: <path>"
                     (issue #758, deduped out of the same two harnesses'
                     `_require()`)
    MOS_HALVES        which `diff_pair` port family is which schematic
                      transistor, per MOS block -- the one half-binding
                      declaration the combs, the routes and the record all
                      read (issue #818, moved here from `bus_routing.py`
                      together with `trim_tap_port()`: neither has any
                      routing in it, and `routed_record.py` had been
                      loading the whole router for these two names)
    trim_tap_port()   the `res_trim` port that selects a DR-002 trim code on
                      one divider leg (issue #91; moved here from
                      `bus_routing.py` by issue #818 for the same reason)

`place_blocks()` is intentionally NOT here -- it lives in
`gen_bandgap_routed.py` itself, which needs an `align` parameter
(`top`/`bottom`/`center`) for `bjt_array`'s north-facing ports (issue #169's
scope note; `gen_bandgap_floorplan.py`, the #15 flow this module used to also
serve, was removed in issue #215 as superseded by the routed flow).
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any, Sequence


def run_klt_json(klt: str, *args: str, allow_exit: tuple[int, ...] = (0,)) -> dict[str, Any]:
    """Run one `klt <args> --format json` and parse its stdout envelope.

    `allow_exit` lists the exit codes that still carry a full payload on
    stdout -- `klt drc`'s 3 ("ran clean but found violations") and
    `klt gen-compose`'s 3 ("partial success: unrouted_nets[] non-empty") both
    do, and both are results this flow records rather than crashes. The
    default `(0,)` raises on any nonzero exit, matching
    `subprocess.run(..., check=True)`'s behavior (only the exception type
    differs: `RuntimeError` with `stderr` attached, instead of
    `subprocess.CalledProcessError`).
    """
    result = subprocess.run(
        [klt, *args, "--format", "json"],
        check=False,
        capture_output=True,
        text=True,
    )
    if result.returncode not in allow_exit:
        raise RuntimeError(
            f"klt {' '.join(args)} exited {result.returncode}:\n{result.stderr}"
        )
    return json.loads(result.stdout)


def klt_gen(klt: str, pdk: str, out_dir: Path, block: dict[str, Any]) -> dict[str, Any]:
    cell_name = block["id"]
    gds_path = out_dir / f"{cell_name}.gds"
    report = run_klt_json(
        klt,
        "gen",
        block["generator"],
        "--pdk",
        pdk,
        "--cell-name",
        cell_name,
        "--params",
        json.dumps(block["params"]),
        "-o",
        str(gds_path),
    )
    (out_dir / f"{cell_name}.gen.json").write_text(json.dumps(report, indent=2) + "\n")
    return report


#: The degenerate (zero-area) bbox every overlay `generator_report` declares
#: on purpose: `klt gen-compose` treats each placed block's reported bbox as
#: a routing obstacle, so an overlay spanning the whole floorplan with a
#: real bbox would veto every remaining inter-block route. The overlay's
#: geometry is still copied into the composed cell in full -- only the
#: router's obstacle test ever reads the bbox.
ZERO_BBOX_UM = {"x0": 0.0, "y0": 0.0, "x1": 0.0, "y1": 0.0}


def write_synthetic_gen_report(
    out_dir: Path,
    *,
    generator: str,
    cell_name: str,
    gds_path: str,
    pdk: dict[str, Any],
    bbox_um: dict[str, float] | None = None,
    notes: Sequence[str] = (),
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Write the `schema_version: 1` `generator_report` `<cell>.gen.json`.

    For a cell no `klt gen` generator produced -- a `klt draw` overlay, or
    the routed inner cell -- so `klt gen-compose` can place it like any
    other block. `gds_path` is recorded verbatim (an overlay passes its own
    resolved path; the inner cell passes the path `gen-compose` just
    reported). `bbox_um` of `None` declares `ZERO_BBOX_UM`; the inner cell
    passes its real composed bbox, which the ring pass sizes against.
    `notes` fill `drc_hints.notes`; `extra` are appended as further
    top-level keys after the envelope's own, in the caller's order.
    """
    report: dict[str, Any] = {
        "schema_version": 1,
        "generator": generator,
        "cell_name": cell_name,
        "gds_path": gds_path,
        "pdk": pdk,
        "bbox_um": dict(ZERO_BBOX_UM) if bbox_um is None else bbox_um,
        "device_count": 0,
        "ports": [],
        "drc_hints": {
            "min_spacing_um": None,
            "matched_group_id": None,
            "snapped_to_grid": False,
            "notes": list(notes),
        },
        "warnings": [],
    }
    if extra:
        report.update(extra)
    (out_dir / f"{cell_name}.gen.json").write_text(json.dumps(report, indent=2) + "\n")
    return report


def klt_draw_overlay(
    klt: str,
    out_dir: Path,
    *,
    cell_name: str,
    pdk: dict[str, Any],
    shapes: list[dict[str, Any]],
    labels: list[dict[str, Any]],
    note: str,
    extra: dict[str, Any] | None = None,
    save_draw_report: bool = False,
) -> dict[str, Any]:
    """Draw one overlay cell with `klt draw` and declare its report.

    Writes `<cell>.draw.json` (`{"shapes": ..., "labels": ...}`), runs
    `klt draw` into `<cell>.gds`, optionally persists the draw response as
    `<cell>.draw.report.json`, and declares the zero-area
    `generator_report` (`write_synthetic_gen_report`) that lets
    `gen-compose` place the overlay without treating the whole floorplan
    as a routing obstacle. Returns that report; `extra` becomes its
    caller-specific top-level keys.
    """
    params_path = out_dir / f"{cell_name}.draw.json"
    params_path.write_text(
        json.dumps({"shapes": shapes, "labels": labels}, indent=2) + "\n"
    )
    gds_path = out_dir / f"{cell_name}.gds"
    draw_report = run_klt_json(
        klt,
        "draw",
        "--params",
        str(params_path),
        "--cell-name",
        cell_name,
        "-o",
        str(gds_path),
    )
    if save_draw_report:
        (out_dir / f"{cell_name}.draw.report.json").write_text(
            json.dumps(draw_report, indent=2) + "\n"
        )
    return write_synthetic_gen_report(
        out_dir,
        generator="draw",
        cell_name=cell_name,
        gds_path=str(gds_path.resolve()),
        pdk=pdk,
        notes=(note,),
        extra=extra,
    )


def run_venv_script(
    klt: str,
    script_name: str,
    *args: str,
    out_path: Path,
    allow_exit: tuple[int, ...] = (0,),
) -> dict[str, Any]:
    """Run one `layout/bin/<script_name>` under the layout venv's `klayout.db`.

    Shelled out rather than imported because the flow modules are deliberately
    stdlib-only (they drive `klt` as a subprocess and never import
    `klayout.db`), while `met2_drc.py` and `gds_layer_boxes.py` need it.
    The interpreter is taken from the same venv the `--klt` executable
    lives in, which is where `layout/bin/setup-venv.sh` puts both; a
    non-venv `klt` on `PATH` falls back to the interpreter running this
    flow. The script writes its JSON report to `out_path` (`-o`) and that
    file is what gets parsed; `allow_exit` lists the exit codes that still
    wrote one (`met2_drc.py`'s 3 is "ran, found violations").
    """
    python = Path(klt).with_name("python")
    if not python.exists():  # pragma: no cover -- non-venv klt on PATH
        python = Path(sys.executable)
    result = subprocess.run(
        [
            str(python),
            str(Path(__file__).resolve().parent / script_name),
            *args,
            "-o",
            str(out_path),
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    if result.returncode not in allow_exit:
        raise RuntimeError(
            f"{script_name} failed ({result.returncode}):\n{result.stderr}"
        )
    return json.loads(out_path.read_text())


def git(repo_root: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo_root), *args],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def git_repo_state(repo_root: Path) -> tuple[str, str, bool]:
    sha = git(repo_root, "rev-parse", "HEAD")
    branch = git(repo_root, "rev-parse", "--abbrev-ref", "HEAD")
    dirty = git(repo_root, "status", "--porcelain") != ""
    return sha, branch, dirty


def klt_version(klt: str) -> str:
    return subprocess.run(
        [klt, "--version"], check=True, capture_output=True, text=True
    ).stdout.strip()


#: A requirements line for `klayout-tools` itself: the package name followed
#: by a version operator, a PEP 508 `@` direct reference, an extras list, a
#: marker, or end of line -- so `klayout-tools-extra==1.0` is not mistaken
#: for the pin.
_KLT_REQUIREMENT = re.compile(r"^klayout-tools(?=$|[=<>!~@;\[\s])")


def klt_requirements_pin(repo_root: Path) -> str:
    """The `klayout-tools` requirement line of `layout/requirements.txt`.

    Both forms the pin has taken are matched -- the PEP 440 release
    specifier `klayout-tools==<version>` (issue #448) and the PEP 508 direct
    reference `klayout-tools @ git+...@<sha>` it replaced -- on non-comment
    lines, so a bump in either direction keeps the `klt_pin` provenance
    field truthful. Returns the last matching line, stripped, or "" when the
    file is missing or names no `klayout-tools` requirement.
    """
    requirements = repo_root / "layout" / "requirements.txt"
    if not requirements.is_file():
        return ""
    pin = ""
    for line in requirements.read_text().splitlines():
        stripped = line.strip()
        if _KLT_REQUIREMENT.match(stripped):
            pin = stripped
    return pin


def require_file(path: Path, what: str, *, prog: str) -> Path:
    if not path.is_file():
        raise SystemExit(f"{prog}: {what} not found: {path}")
    return path


# ---------------------------------------------------------------------------
# Constants and scoring shared by gen_bandgap_routed.py, bus_routing.py,
# intra_block_bussing.py, inter_block_routing.py and routed_record.py
# (issue #384). They live here so those modules form an acyclic import
# graph: each imports from this one, never from each other in a loop --
# layout_common <- {bandgap_blocks, hv_legality, routed_gates, routed_record,
# bus_routing <- intra_block_bussing <- inter_block_routing} <- gen_bandgap_routed,
# strictly layered since issue #781 removed the last back-edge and issue
# #818 moved MOS_HALVES/trim_tap_port here so routed_record.py no longer
# imports the router (layout/tests/test_import_graph.py keeps it so).
# ---------------------------------------------------------------------------
# ---------------------------------------------------------------------------
MET1_BUS_NOTE = (
    "Every intra-block bus and every inter-block net in this cell is drawn "
    "by this repo with `klt draw`, on met1 over mcon -- see "
    "layout/bin/met1_bus.py. That started as the only option: sky130's "
    "generator/router layer-role table exposed exactly one routing metal "
    "role (`metal` -> li1 67/20), the same layer every generator draws its "
    "device pads on, so `klt gen-compose` could not express a bus at all "
    "(klayout-tools#433; its fix #439 made the failure visible rather than "
    "expressible). klayout-tools#454 (merged via #468) has since added "
    "`metal2`/`via1` roles with via-drop bussing, and #508 (merged via "
    "#511) a third `metal3`/`via2` level, so the router *can* now plan "
    "wires above the pad layer. This flow has not moved its bussing onto "
    "them (its own met2 escape plane is hand-drawn too, "
    "layout/generator-notes.md#met2-escape-note): the "
    "bussing here is a planar lane assignment derived from each block's own "
    "reported geometry (layout/generator-notes.md#mos-comb-note), and "
    "swapping it for router-planned "
    "routing is a rework to be measured on its own, not a parameter change "
    "to be slipped into an increment that is already changing the device "
    "topology. Hand-placing what a router could plan remains the residual "
    "gap."
)

RING_MARGIN_UM = 8.0  # clearance between the composed content and the outer ring

#: Held at 7, unchanged by issue #99/#108's n_r2 resize: DR-003's closure
#: deliberately left n_r1 fixed so the resize corrects K = R2/R1 without
#: raising the branch current (and therefore the hot-corner headroom the
#: ff/2.97V, fs/2.97V regulation-collapse margin depends on). See
#: layout/generator-notes.md#res-resize-note.
N_R1 = 7
#: The R2 divider leg's **drawn** decomposition (issue #91, re-transcribed
#: to the resized sizing by issue #108, then re-partitioned by issue #112
#: when the fine unit's drawn length halved). The schematic states one
#: length per leg -- `L = r_lseg*n_r2 + r_lseg_trim*n_r2_trim` = 5*50 +
#: 0.5*0 = 250 um at DR-002's untrimmed code 0 (n_r2=50 since issue #99/
#: PR #105; r_lseg_trim halved 1 -> 0.5 by issue #106/PR #111, see
#: layout/generator-notes.md#res-trim-lsb-note) -- and the layout has to
#: reproduce *that* number
#: while still offering DR-002's downward-only trim codes. It does so by
#: splitting the 250 um, not by adding to it: 48 coarse 5 um units
#: (240 um) in `res_r2` plus 20 fine 0.5 um units (10 um) in `res_trim`.
#: Joining the leg's low node at the far end of the fine chain is then
#: exactly 250 um = code 0, and every tap short of that end *subtracts*
#: 0.5 um per skipped unit -- the only direction DR-002 permits.
#:
#: Before issue #91 the coarse leg was drawn at the full pre-resize count
#: (54 units, 270 um) and the fine ladder was wired in series *after* it,
#: so the drawn leg was 286 um and every tap moved it further up: trim
#: code +16, which DR-002 rejects outright. See RES_TRIM_LENGTH_NOTE.
#:
#: 48/20 is the coarse count DR-002's revision forces to hold the leg
#: fixed at 250 um: `N_R2_TRIM_UNITS` stays 20 (the revision re-partitions
#: the fixed leg length between coarse and fine segments; it does not
#: touch the fine ladder's unit *count*, so all 20 units -- and DR-002's
#: certified 0..-16 downward range -- are still reachable), so
#: `N_R2_COARSE` has to absorb the 0.5 um/unit reduction across all 20
#: units (10 um) to keep `5*N_R2_COARSE + 0.5*20 == 250`: 46 -> 48. See
#: layout/generator-notes.md#res-resize-note for why the leg length
#: itself moved (issue #99) and
#: layout/generator-notes.md#res-trim-lsb-note for why the fine unit
#: length itself halved
#: (issue #106).
#: 48 -> 49 by issue #178 (n_r2 50 -> 51 re-centres the untrimmed VREF
#: inside DR-005's ratified +/-2 % window once the schematic itself models
#: the chained array's per-instance head resistance -- see
#: design/bandgap_core.sch's CHAINED-ARRAY MODEL / SIZING blocks and
#: RES_HEAD_SIZING_NOTE). The fine ladder's unit count is untouched, so
#: `5*49 + 0.5*20 == 255 == 5*51` still holds the leg at the specified
#: length and DR-002's certified 0..-16 downward range is still reachable.
N_R2_COARSE = 49
N_R2_TRIM_UNITS = 20

# The unit lengths behind those two counts, the schematic-side constants the
# R2 leg-length check compares them with, and the error amp's MCC finger
# count -- all transcribed from design/bandgap_core.sch's and
# design/error_amp.sch's own parameter blocks. Moved here from
# gen_bandgap_routed.py by issue #781 for the same reason as
# N_R1/N_R2_COARSE/N_R2_TRIM_UNITS above: `bandgap_blocks.BLOCKS` draws them and
# routed_record.py states them, so neither module may import the other.
R_LSEG_UM = 5.0
#: Fine trim-unit body length (um), design/bandgap_core.sch's
#: `r_lseg_trim=0.5` (halved 1 -> 0.5 by issue #106/PR #111 to restore
#: DR-002's chained-topology LSB comfort bound; see
#: layout/generator-notes.md#res-trim-lsb-note).
R_LSEG_TRIM_UM = 0.5
#: DR-002's **certified** downward code range (0..-16, per leg). The drawn
#: ladder can express 0..-20 -- codes -17..-20 are drawn metal but outside
#: the range spec/decision-records/DR-002-trim-network-scoping.md certifies,
#: and :func:`trim_tap_ladder` (routed_record.py) marks them as such rather
#: than offering them as valid.
N_R2_TRIM_CODES = 16
#: The specified side of the same comparison, transcribed verbatim from
#: design/bandgap_core.sch's CORE_PARAMS so :func:`r2_leg_length` can state
#: both sides from one place. Deliberately kept as its own constants rather
#: than folded into the drawn ones above: the whole point of the check is
#: that the drawn decomposition and the specified length are independent
#: statements that must agree.
SCH_R_LSEG_UM = 5.0  # .param r_lseg=5
#: 54 -> 50 by issue #99/PR #105 (DR-003's closure); 50 -> 51 by issue #178
#: (chained-array model + DR-005 re-centring); see
#: layout/generator-notes.md#res-resize-note and RES_HEAD_SIZING_NOTE
#: (routed_record.py).
SCH_N_R2 = 51  # .param n_r2=51
#: 1 -> 0.5 by issue #106/PR #111 (DR-002's chained-LSB revision); see
#: layout/generator-notes.md#res-trim-lsb-note.
SCH_R_LSEG_TRIM_UM = 0.5  # .param r_lseg_trim=0.5
SCH_N_R2_TRIM = 0  # .param n_r2_trim=0 (DR-002's untrimmed code)
#: The per-leg length design/bandgap_core.sch specifies, in um (250.0 since
#: the issue #99/#108 resize -- unchanged by issue #112's r_lseg_trim
#: halving, since SCH_N_R2_TRIM=0 makes the trim term a no-op here; was
#: 270.0 before #99/#108).
R2_LEG_SPEC_UM = SCH_R_LSEG_UM * SCH_N_R2 + SCH_R_LSEG_TRIM_UM * SCH_N_R2_TRIM
#: MCC, the error amp's Miller compensation cap (design/error_amp.sch,
#: `.param amp_m_cc=16`) -- a `pfet_g5v0d10v5` wired D=S=B=VDD, G=GDRV, so it
#: sits in inversion and behaves as a ~21 pF MOS capacitor at every PVT
#: corner (design/error_amp.sch's own MCC comment block). See
#: layout/generator-notes.md#mcc-mim-infeasible-note for why this is drawn
#: as the MOS cap the schematic states rather than a `cap_mim` overlay. The
#: `amp_cc` BLOCKS entry (bandgap_blocks.py) draws it and the record's
#: terminal-census line (routed_record.py) counts it, hence here (issue #781).
AMP_M_CC = 16

#: The `klt gen` `mos_array`/`diff_pair` thick-oxide marker name on sky130.
#: Draws the 75/20 `hvi` voltage-class marker (plus the implant/npc shapes
#: the flavour needs) over each unit device; `drc_hints.voltage_flavor`
#: echoes it back and `voltage_flavor_mark_present` confirms the marker
#: landed. Both pinned-klt PCells support it (verified against klt 0.8.0).
MOS_VOLTAGE_FLAVOUR = "hvi"


# ---------------------------------------------------------------------------
# Schematic-to-port declarations: which layout port a schematic terminal
# is. `bus_routing.py` (the combs that draw MOS_HALVES' fingers),
# `inter_block_routing.py` (INTER_BLOCK_MET1's trim taps) and
# `routed_record.py` (the trim ladder and the MOS census) all read them, so
# they sit at the bottom layer with the sizing constants above. Issue #818
# moved them here from `bus_routing.py`, which `routed_record.py` had been
# importing in full to reach them.
# ---------------------------------------------------------------------------
#: Which `diff_pair` port family is which schematic transistor, and how that
#: generator's S/D naming maps onto the schematic's. Both halves of a pair are
#: geometrically interchangeable, so this binding is a *declaration* -- but it
#: has to be made once and obeyed everywhere, or two nodes end up on one
#: transistor (layout/generator-notes.md#mos-half-note).
#:
#: `drain_suffix` records the second half of the mapping. `klt gen`'s
#: `diff_pair` reports `_S` on the west edge and `_D` on the east edge of each
#: finger; a MOSFET's source and drain are physically the same construction,
#: so which one the schematic calls the drain is again this flow's choice.
#: The pfet blocks sit above their loads and the nfet blocks below theirs, so
#: taking the pfet drain on the east pad and the nfet drain on the west pad is
#: what makes each inter-block hop a short one. Every net below states the
#: schematic terminal it wants; these two tables turn that into a port name.
MOS_HALVES: dict[str, dict[str, Any]] = {
    "core_mirror": {
        "drain_suffix": "_D",
        "source_suffix": "_S",
        "devices": {"MPOUT": "M1", "MPAMP": "M2"},
    },
    "amp_input_pair": {
        "drain_suffix": "_D",
        "source_suffix": "_S",
        "devices": {"MP1": "Q2", "MP2": "Q1"},
    },
    "amp_nload": {
        "drain_suffix": "_S",
        "source_suffix": "_D",
        "devices": {"MN1": "M1", "MN2": "M2"},
    },
    "amp_pmirr": {
        "drain_suffix": "_D",
        "source_suffix": "_S",
        "devices": {"MP3": "M1", "MP4": "M2"},
    },
    "amp_nmirr": {
        "drain_suffix": "_S",
        "source_suffix": "_D",
        "devices": {"MN4": "M1", "MN3": "M2"},
    },
    "amp_cc": {
        # Both "devices" here are wired to the exact same nets (VDD on
        # both drain and source, GDRV on gate) -- MCC is one schematic
        # device, not two, and `combine_devices` is what folds the two
        # mult=AMP_M_CC//2 groups back into the schematic's single m=16
        # device (layout/generator-notes.md#mcc-mim-infeasible-note). The
        # drain/source suffix choice is arbitrary here (both terminals land
        # on VDD either way) -- kept consistent with the other "W"-spine PMOS blocks.
        "drain_suffix": "_D",
        "source_suffix": "_S",
        "devices": {"MCC_A": "M1", "MCC_B": "M2"},
    },
    # design/startup_injector.sch's MPC1/MPC2 (issue #285) used to be the
    # `su_ref` entry here, and the one whose halves were NOT interchangeable
    # even electrically (MPC1's source is GDRV and MPC2's is NC1, so binding
    # them the wrong way round draws the two-high stack upside down -- a
    # topology error DRC and the drawn-short check are both blind to, which
    # is exactly what layout/generator-notes.md#mos-half-note exists for).
    # Since issue #315 `su_ref` is a `mos_array` (three contacted units:
    # U0 MPC1, U1 MPC2, U2 MFL), so it has no port *families* to bind; the
    # same not-interchangeable warning applies to its unit indices instead,
    # and INTER_BLOCK_MET1's `mos_unit(..., unit=k)` terminals are where it
    # is obeyed.
}


def trim_tap_port(leg: int, code: int) -> str:
    """The `res_trim` port that selects DR-002 trim `code` (<= 0) on `leg`.

    The fine ladder is the last :data:`N_R2_TRIM_UNITS` um of the divider
    leg, not an addition to it (issue #91), so code 0 is the tap that puts
    *all* the fine units in circuit -- the far end of that leg's chain -- and
    code -k is the tap k units short of it. :func:`bus_res_series`
    interdigitates the two legs by segment index (even = leg 0, odd = leg 1,
    per layout/matching-plan.md Section 3), so chain position `j` of leg `l`
    is segment `2*j + l` and its `_B` terminal has `j + 1` fine units behind
    it. `code = -N_R2_TRIM_UNITS` is the chain's head, i.e. the
    `TRIM_A`/`TRIM_B` junction with `res_r2`, which bypasses the fine units
    entirely.

    Returns a port *name*; callers that need it to exist validate it against
    the block's own reported ports (:func:`trim_tap_ladder`).
    """
    if code > 0 or code < -N_R2_TRIM_UNITS:
        raise ValueError(
            f"trim code {code:+d} is outside the drawn ladder's "
            f"0..-{N_R2_TRIM_UNITS} range"
        )
    j = N_R2_TRIM_UNITS + code - 1
    return f"R{leg}_A" if j < 0 else f"R{2 * j + leg}_B"


def r2_leg_length() -> dict[str, Any]:
    """Drawn vs. specified length of one R2 divider leg, in um.

    `klt lvs` can only report a resistor's *value*, and only once the two
    sides pair at all -- which took until issue #62's eighteenth increment
    (INTERNAL_NODE_LABEL_NOTE). This states the same fact in the units the
    schematic actually specifies, unconditionally and from the flow's own
    constants, so it appears in every record whether or not the comparer
    reaches these devices: a future regression in either constant shows up
    here immediately instead of hiding behind an unpaired device.

    `drawn_um` is what the layout puts in series between `VOUT` and `VA`
    (resp. `VB`) **at DR-002 code 0**: the `res_r2` coarse leg plus the whole
    `res_trim` fine leg, because code 0 is the tap at the far end of the fine
    chain (see INTER_BLOCK_MET1's `TRIM_A`/`VA` entries and
    :func:`trim_tap_port`). `spec_um` is design/bandgap_core.sch's own
    `L = r_lseg*n_r2 + r_lseg_trim*n_r2_trim` at that same code.

    The two sides are independent statements -- the drawn constants describe
    a coarse/fine decomposition, the specified one a single length -- so
    `matches` is a real comparison, not a tautology: any change to the fold,
    the unit length or either count moves `drawn_um` alone.
    """
    coarse_um = R_LSEG_UM * N_R2_COARSE
    trim_um = R_LSEG_TRIM_UM * N_R2_TRIM_UNITS
    drawn_um = coarse_um + trim_um
    spec_um = SCH_R_LSEG_UM * SCH_N_R2 + SCH_R_LSEG_TRIM_UM * SCH_N_R2_TRIM
    delta_um = drawn_um - spec_um
    return {
        "coarse_um": coarse_um,
        "trim_um": trim_um,
        "drawn_um": drawn_um,
        "spec_um": spec_um,
        "delta_um": delta_um,
        # The trim code the drawn metal option actually selects, in DR-002's
        # own units. Positive is the direction DR-002 rejects outright.
        "effective_trim_code": round(delta_um / SCH_R_LSEG_TRIM_UM),
        "matches": abs(delta_um) < 1e-9,
    }


#: The bar criterion 1 is measured against: every node of
#: design/bandgap_core.sch (+ design/error_amp.sch) that joins devices living
#: in *different* layout blocks, with the set of blocks the schematic says it
#: must reach. This is deliberately independent of CORE_NETS -- scoring
#: "9/9 declared nets routed" measures the flow against its own declaration,
#: which is not what issue #62 asks for. `hops` names the CORE_NETS entries
#: that carry this node's label; a node counts as fully drawn only when the
#: blocks those routed hops actually touch cover `blocks`.
SCHEMATIC_INTER_BLOCK_NETS: list[dict[str, Any]] = [
    {
        "net": "VA",
        "blocks": ["pnp_ctat", "res_trim", "amp_input_pair"],
        "hops": ["VA"],
        "schematic": "Q1 emitter + R2A low end (which the layout splits into "
        "ladder + DR-002 trim taps, so the low end sits on res_trim) + MP2 "
        "gate (amp VINN)",
    },
    {
        "net": "VB",
        "blocks": ["res_trim", "res_r1", "amp_input_pair"],
        "hops": ["VB"],
        "schematic": "R2B low end (through the trim taps) + R1 head + MP1 "
        "gate (amp VINP)",
    },
    {
        "net": "TRIM",
        "blocks": ["res_r2", "res_trim"],
        "hops": ["TRIM_A", "TRIM_B"],
        "schematic": "layout-internal split of both R2 legs into ladder + "
        "DR-002 trim taps (one device per leg in the schematic)",
    },
    {
        "net": "VBQ",
        "blocks": ["res_r1", "pnp_ptat"],
        "hops": ["VBQ"],
        "schematic": "R1 tail + Q2 emitter",
    },
    {
        "net": "VOUT",
        "blocks": ["core_mirror", "res_r2", "su_sense", "su_clamp", "su_ref",
                   "su_flag_in"],
        "hops": ["VOUT"],
        "schematic": "MPOUT drain + both R2A/R2B tops (the reference "
        "output) + the startup injector's VSENSE input (MNS/MNC/MPC2/MFI "
        "gates)",
    },
    {
        "net": "GDRV",
        "blocks": ["core_mirror", "amp_pmirr", "amp_nmirr", "amp_cc",
                   "su_ref", "su_inj", "su_clamp"],
        "hops": ["GDRV"],
        "schematic": "amp output (MP4/MN3 drains) + MPOUT/MPAMP gates + "
        "MCC's gate + the startup injector's MPC1 source, MNI drain and "
        "MNC source -- one node in the schematic and, since the "
        "gate-contact gap closed, one drawn node in the layout too",
    },
    {
        "net": "NG",
        "blocks": ["su_ref", "su_sense", "su_inj", "su_nf"],
        "hops": ["NG"],
        "schematic": "MPC2 drain + MNS drain + MNI gate + MNF drain "
        "(design/startup_injector.sch)",
    },
    {
        "net": "NE",
        "blocks": ["su_sense", "pnp_su"],
        "hops": ["NE"],
        "schematic": "MNS source + QS emitter (design/startup_injector.sch)",
    },
    {
        "net": "FL",
        "blocks": ["su_ref", "su_flag_in", "su_flag_inv", "su_flag_restore"],
        "hops": ["FL"],
        "schematic": "MFL drain over MFI drain, and the MFP/MFN gates -- the "
        "level flag's ratioed-inverter output (DR-022, "
        "design/startup_injector.sch)",
    },
    {
        "net": "FH",
        "blocks": ["su_flag_restore", "su_flag_inv", "su_nf"],
        "hops": ["FH"],
        "schematic": "MFP drain over MFN drain, and the MNF gate -- the "
        "restored level flag (DR-022, design/startup_injector.sch)",
    },
    {
        "net": "TAIL",
        "blocks": ["core_mirror", "amp_input_pair"],
        "hops": ["TAIL"],
        "schematic": "MPAMP drain + MP1/MP2 common source",
    },
    {
        "net": "D1",
        "blocks": ["amp_input_pair", "amp_nload", "amp_nmirr"],
        "hops": ["D1"],
        "schematic": "MP1 drain + MN1 diode + MN3 gate",
    },
    {
        "net": "D2",
        "blocks": ["amp_input_pair", "amp_nload", "amp_nmirr"],
        "hops": ["D2"],
        "schematic": "MP2 drain + MN2 diode + MN4 gate",
    },
    {
        "net": "PN",
        "blocks": ["amp_nmirr", "amp_pmirr"],
        "hops": ["PN"],
        "schematic": "MN4 drain + MP3 diode + MP4 gate",
    },
    {
        "net": "VDD",
        "blocks": ["core_mirror", "amp_input_pair", "amp_pmirr", "amp_cc",
                   "su_ref", "su_clamp", "su_flag_restore"],
        "hops": ["VDD"],
        "schematic": "supply trunk: MPOUT/MPAMP sources + MP1/MP2 well side "
        "+ MP3/MP4 sources + MCC drain/source + the startup injector's "
        "MPC1/MPC2/MFL n-well tap, MFL and MFP sources and MFP's n-well "
        "tap, and MNC drain",
    },
    {
        "net": "VSS",
        "blocks": ["amp_nload", "amp_nmirr", "pnp_ctat", "pnp_ptat",
                   "su_inj", "pnp_su", "su_ref", "su_flag_in", "su_flag_inv",
                   "su_nf"],
        "hops": ["VSS"],
        "schematic": "ground trunk: MN1-MN4 sources + both PNPs' base ties "
        "+ the startup injector's MNI/MFI/MFN/MNF sources, MFL's gate and "
        "QS's base tie. "
        "The three resistor blocks' res_high_po bulk terminals "
        "(design/bandgap_core.sch r2ab/r2bb/r1b) are on this node in the "
        "schematic too, and now resolve to the same real drawn `VSS` net "
        "the rest of this row does (SUBSTRATE_NET_NOTE) -- but not through "
        "a pad this router can target: `res_array` draws no bulk-terminal "
        "pad inside those three blocks for metal to land on, so they stay "
        "uncounted as routing targets here even though the correspondence "
        "itself is no longer in question",
    },
]


def schematic_net_coverage(routes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Score each schematic inter-block node against the met1 metal actually
    drawn for it.

    `status` is "drawn" only when the drawn nets carrying that node touch
    every block the schematic says the node reaches; "partial" when some but
    not all are joined; "labelled only" when no metal is drawn for it at all
    (the node exists in the layout solely as a promoted pin label).

    Scored against design/bandgap_core.sch's own node list, never against
    this flow's own routing declaration -- a net this flow simply forgot to
    declare has to show up here as a miss.
    """
    # Credit is per *hop*, not per net, and only for blocks that end up in one
    # connected piece of metal. A net whose chain breaks in the middle leaves
    # two disjoint pieces; counting its whole block list would claim
    # connectivity that is not drawn, and counting nothing (what this function
    # did before) throws away the piece that *is*. Union-find over the routed
    # hops, then keep the largest component, states exactly what is joined.
    parent: dict[tuple[str, str], tuple[str, str]] = {}

    def find(key: tuple[str, str]) -> tuple[str, str]:
        parent.setdefault(key, key)
        while parent[key] != key:
            parent[key] = parent[parent[key]]
            key = parent[key]
        return key

    def union(a: tuple[str, str], b: tuple[str, str]) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[ra] = rb

    endpoint_block: dict[tuple[str, str], str] = {}
    for route in routes:
        net = route["net"]
        for hop in route.get("hops", []):
            ends = []
            for side in ("from", "to"):
                name = hop.get(side)
                if not name:
                    continue
                block = name.split(".")[0].split(":")[0]
                key = (net, name)
                endpoint_block[key] = block
                find(key)
                ends.append(key)
            if hop.get("routed") and len(ends) == 2:
                union(ends[0], ends[1])

    components: dict[tuple[str, str], set[str]] = {}
    for key, block in endpoint_block.items():
        components.setdefault(find(key), set()).add(block)
    touched: dict[str, set[str]] = {}
    for root, blocks in components.items():
        net = root[0]
        if len(blocks) > len(touched.get(net, set())):
            touched[net] = blocks
    rows = []
    for spec in SCHEMATIC_INTER_BLOCK_NETS:
        want = set(spec["blocks"])
        have: set[str] = set()
        for hop in spec["hops"]:
            have |= touched.get(hop, set())
        joined = want & have
        if joined >= want:
            status = "drawn"
        elif len(joined) >= 2:
            status = "partial"
        else:
            status = "labelled only"
        rows.append(
            {
                "net": spec["net"],
                "schematic": spec["schematic"],
                "blocks": spec["blocks"],
                "joined": sorted(joined),
                "missing": sorted(want - joined),
                "status": status,
            }
        )
    return rows
