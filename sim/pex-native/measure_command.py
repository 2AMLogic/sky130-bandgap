#!/usr/bin/env python3
"""`klt pex --measure-command` hook for the native pex pilot (issue #335).

klt pex runs this twice (reference side, extracted side) with the netlist path
as the LAST argv element and `$KLT_PEX_SIDE` = `schematic` | `extracted`, and
reads a measurement document from stdout:
    {"corners": [{"corner_id": ..., "measurements": [{"name","value","status"}]}]}

Bench: output-voltage-tc (manifest sim/output-voltage-tc/experiment.json), the
declared 5 process x 3 supply matrix, temperature swept inside the deck. The
deck, the batch request and the limit grading all come from sim/bin's canonical
harness (`corner-run.py`, `sim_common.run_ngspice`, `batch_sim.build_groups`),
so nothing here restates what those already define.

Execution (host rule: corner grids go to the batch fleet, never a local loop):
  * default / `PEX_NATIVE_BACKEND=batch`: one `klt sim --backend batch` request
    per supply through sim/bin/batch_sim.py; a failed submit exits non-zero and
    is never retried locally.
  * `PEX_NATIVE_BACKEND=local` runs ONE corner only (`PEX_NATIVE_CORNERS`,
    e.g. `tt:3.30`) -- a debug probe. Its output is a partial matrix on
    purpose; `check_inputs.py` refuses it as evidence.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "bin"))
import pexlib  # noqa: E402
import post_layout_spice  # noqa: E402
import sim_common  # noqa: E402

cr = sim_common.load_corner_run()
LOCAL_TIMEOUT_S = 1800


def side_block(side: str, text: str) -> str:
    """Flat `.subckt bandgap_core_routed` block (plus, for the schematic side,
    the `.param` lines it needs) from the netlist klt pex hands us."""
    if side == "extracted":
        n_generic = sum(
            1 for line in text.splitlines() if post_layout_spice.GENERIC_X_RES_RE.match(line.strip())
        )
        translated, counts = post_layout_spice.translate_extracted_netlist(text)
        if n_generic and n_generic != counts["res"]:
            raise pexlib.PexNativeError(
                f"resistor translation coverage mismatch: generic X cards {n_generic}, translated {counts['res']}"
            )
        return post_layout_spice.extract_subckt_block(translated, pexlib.TOP)
    if side == "schematic":
        params = [ln for ln in text.splitlines() if ln.lstrip().lower().startswith(".param")]
        return "\n".join(params + [post_layout_spice.extract_subckt_block(text, pexlib.TOP)])
    raise pexlib.PexNativeError(f"unknown KLT_PEX_SIDE {side!r}")


def parse_corners(spec: str | None) -> list[tuple[str, float]]:
    if not spec:
        return [(p, v) for p in pexlib.PROCESSES for v in pexlib.SUPPLIES]
    out = []
    for item in spec.split(","):
        p, v = item.split(":")
        out.append((p.strip(), float(v)))
    return out


def measure_local(exp, block: str, corner: tuple[str, float], pdk, workdir: Path) -> tuple[dict[str, float], int]:
    process, supply = corner
    workdir.mkdir(parents=True, exist_ok=True)
    deck = cr.build_deck(exp, pdk, cr.Corner(process, 27.0, supply), pexlib.dut_body(block) + [""])
    log, rc, timed_out = sim_common.run_ngspice(workdir, "deck", deck, LOCAL_TIMEOUT_S)
    (workdir / "ngspice.log").write_text(log)
    if timed_out:
        raise pexlib.PexNativeError(f"ngspice timed out after {LOCAL_TIMEOUT_S} s")
    return cr.parse_measurements(log), rc


def doc_corner(exp, cid: str, values: dict, error: str | None = None) -> dict:
    checks, _ = cr.evaluate_measurements(exp, values)
    # klt pex requires status in pass|fail|error: graded against the manifest's
    # own (ratified) limits; the schematic-vs-extracted delta is klt's job.
    meas = [
        {"name": c["name"], "value": c["value"],
         "status": "error" if c["value"] is None else ("pass" if c["pass"] else "fail")}
        for c in checks
    ]
    out = {"corner_id": cid, "measurements": meas}
    if error:
        out["error"] = error
    return out


def measure_batch(exp, block: str, corners, pdk, workdir: Path) -> list[dict]:
    import batch_sim

    pin = {**pdk.pin, "variant": pdk.variant}  # request must name the resolved variant (PDK override)
    spiceinit = cr.SPICEINIT_FILE.read_text()
    wait = float(os.environ.get("PEX_NATIVE_CAPACITY_WAIT_S", "600"))
    matrix = [
        cr.Corner(p, 27.0, supply)
        for supply in sorted({s for _p, s in corners})
        for p, s in corners
        if s == supply
    ]
    groups = batch_sim.build_groups(
        exp, pin, matrix, pexlib.dut_body(block), spiceinit, workdir,
        batch_sim.DEFAULT_BATCH_TIMEOUT_S, capacity_wait_s=wait,
        runner_version_check="warn", poll_interval_s=30.0,
    )
    outcomes = batch_sim.collect(groups)  # BatchError on any failure; never local
    out = []
    for o in outcomes:
        jobs = (o.report.get("environment") or {}).get("remote") or {}
        print(f"batch group {o.group.describe()}: job {jobs.get('job_id')}", file=sys.stderr)
        for kc in o.report["corners"]:
            values = {batch_sim.plain_name(m["name"], o.group.request): m["value"]
                      for m in kc.get("measurements") or [] if m.get("value") is not None}
            err = None if values else json.dumps(kc.get("diagnostics") or [])
            out.append(doc_corner(exp, sim_common.corner_id(kc["process"], 27.0, o.group.supply_v), values, err))
    return out


def main(argv: list[str]) -> int:
    if not argv:
        raise pexlib.PexNativeError("missing netlist path argument")
    flags, netlist = argv[:-1], Path(argv[-1])
    unknown = [f for f in flags if f != "--allow-pdk-mismatch"]
    if unknown:
        raise pexlib.PexNativeError(f"unknown measure_command flag(s): {unknown!r}")
    allow_mismatch = (
        "--allow-pdk-mismatch" in flags
        or os.environ.get("PEX_NATIVE_ALLOW_PDK_MISMATCH", "").strip().lower()
        in ("1", "true", "yes")
    )
    side = os.environ.get("KLT_PEX_SIDE", "")
    backend = os.environ.get("PEX_NATIVE_BACKEND", "batch")
    if backend not in ("batch", "local"):
        raise pexlib.PexNativeError(f"PEX_NATIVE_BACKEND must be batch|local, got {backend!r}")
    pdk = sim_common.check_pdk_and_ngspice(
        cr.load_pin(), allow_mismatch, require_ngspice=(backend == "local")
    )
    exp = cr.load_experiment(pexlib.EXPERIMENT_JSON.parent)
    text = netlist.read_text()
    block = side_block(side, text)
    corners = parse_corners(os.environ.get("PEX_NATIVE_CORNERS"))
    work = Path(os.environ.get("KLT_PEX_ARTIFACTS_DIR") or tempfile.mkdtemp(prefix="pex-native-")) / f"measure-{side}"
    if backend == "local":
        if len(corners) != 1:
            raise pexlib.PexNativeError(
                "PEX_NATIVE_BACKEND=local runs exactly one corner (set PEX_NATIVE_CORNERS=tt:3.30); "
                "a corner grid must go to the batch fleet")
        values, rc = measure_local(exp, block, corners[0], pdk, work)
        cs = [doc_corner(exp, sim_common.corner_id(corners[0][0], 27.0, corners[0][1]), values,
                         None if rc == 0 else f"ngspice exit {rc}")]
    else:
        cs = measure_batch(exp, block, corners, pdk, work)
    print(json.dumps({"corners": cs}, indent=2))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except Exception as exc:  # noqa: BLE001 -- surface as non-zero, never a partial doc
        print(f"measure_command: {type(exc).__name__}: {exc}", file=sys.stderr)
        sys.exit(1)
