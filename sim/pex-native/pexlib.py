#!/usr/bin/env python3
"""Shared helpers for the native `klt pex` pilot (issue #335).

Pilot bench: the output-voltage-TC bench (spec rows 1a/1b) on the composed,
injector-inclusive cell. Three jobs live here so `measure_command.py`,
`check_inputs.py` and the tests share one implementation:

* `compose_reference()` -- the SCHEMATIC reference netlist, flattened to the
  extracted cell's own pin list (`klt pex` compares the reference's pins with
  the extracted cell's, so a 4-pin reference cannot be compared with the
  15-pin routed cell). Nets the layout labels for LVS visibility (D1 D2 FL FH
  NE NG PN TAIL VA VB VBQ) are nets of the same name in the flat schematic.
* `check_reference()` / `check_matrix()` -- the input checks the pilot refuses
  to run without (pin list/order, the injector the cell's pins declare
  present, full corner matrix).
* `dut_body()` -- the DUT body (testbench, 4-pin wrapper, routed cell) handed
  to `sim/bin/corner-run.py::build_deck()` and `sim/bin/batch_sim.py`'s
  `build_groups()`, which own the preamble, analyses and measurement `let`s.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parent.parent
DESIGN_NETLIST_DIR = REPO_ROOT / "design" / "netlist"
EXPERIMENT_JSON = REPO_ROOT / "sim" / "output-voltage-tc" / "experiment.json"

sys.path.insert(0, str(REPO_ROOT / "scripts" / "ci"))
sys.path.insert(0, str(REPO_ROOT / "sim" / "bin"))

# Re-exported on purpose: `pexlib.sha256_text` / `pexlib.sha256_file` is how
# `compose_reference.py` and `grade_deltas.py` already reach them.
from content_hash import sha256_file, sha256_text  # noqa: E402, F401
import post_layout_spice  # noqa: E402

TOP = "bandgap_core_routed"
#: The four pins the testbench instantiates `bandgap_core` through.
EXPOSED = ("VOUT", "GDRV", "VDD", "VSS")
#: Endpoints of R1, R2A and R2B in the extracted resistor network.
RESISTOR_LEG_PINS = ("VOUT", "VA", "VB", "VBQ")
#: Pin list/order `klt pex` extracts for the composed routed cell. Since
#: DR-022 (issue #315) the layout promotes the level flag's `FH` and `FL`
#: beside the thirteen pins of the six-device cell: record
#: `20261215-084825-6bf2f3db`'s own extraction declares this order.
ROUTED_PORTS = (
    "D1", "D2", "FH", "FL", "GDRV", "NE", "NG", "PN", "TAIL", "VA", "VB", "VBQ", "VDD", "VOUT", "VSS",
)
#: Declared PVT matrix of the pilot bench (process x supply; temperature is
#: swept inside the deck). Must equal the experiment manifest's matrix.
PROCESSES = ("tt", "ss", "ff", "sf", "fs")
SUPPLIES = (2.97, 3.3, 3.63)
#: The startup injector's device cards in the xschem dialect of the composed
#: reference, for the original six-device cell. Which inventory a given
#: compare must find is chosen per cell by `check_reference`
#: (`post_layout_spice.injector_inventory`), never by this constant alone.
INJECTOR_DEVICES = post_layout_spice.injector_cards(
    post_layout_spice.INJECTOR_DEVICES_ORIGINAL, "X"
)


class PexNativeError(RuntimeError):
    """An input check failed; the pilot must not produce evidence."""


def corner_ids() -> list[str]:
    """Declared-matrix corner ids, via the canonical `sim_common.corner_id`."""
    sim_bin = str(REPO_ROOT / "sim" / "bin")
    if sim_bin not in sys.path:
        sys.path.insert(0, sim_bin)
    import sim_common

    return [sim_common.corner_id(p, 27.0, v) for p in PROCESSES for v in SUPPLIES]


# --------------------------------------------------------------------------
# reference composition
# --------------------------------------------------------------------------


def _join_continuations(text: str) -> list[str]:
    out: list[str] = []
    for ln in text.splitlines():
        if ln.startswith("+") and out:
            out[-1] += " " + ln[1:].strip()
        else:
            out.append(ln)
    return out


def _devices_and_params(lines: list[str]) -> tuple[list[str], list[str]]:
    devs, params = [], []
    for ln in lines:
        s = ln.strip()
        if re.match(r"^\.param\b", s, re.I):
            params.append(s)
        elif re.match(r"^[XRCEMQ]", s):
            devs.append(s)
    return devs, params


def _remap(card: str, mapping: dict[str, str]) -> str:
    """Rename nodes of an `X...` card whose node list ends at the first token
    that is a subckt/model name (starts with `sky130_` or is not a node)."""
    toks = card.split()
    name, rest = toks[0], toks[1:]
    nodes = []
    i = 0
    while i < len(rest) and not rest[i].startswith("sky130_"):
        nodes.append(rest[i])
        i += 1
    tail = rest[i:]
    return " ".join([name] + [mapping.get(n, n) for n in nodes] + tail)


def compose_reference(design_dir: Path = DESIGN_NETLIST_DIR) -> str:
    """Flat schematic reference `.subckt bandgap_core_routed <ROUTED_PORTS>`:
    core + error amp + startup injector, device-level, same pins as the
    routed layout. Deterministic for a given set of design netlists."""
    core_text = (design_dir / "bandgap_core.spice").read_text()
    inj_text = (design_dir / "startup_injector.spice").read_text()

    m = re.search(r"^\.subckt error_amp\b.*?^\.ends\b", core_text, re.S | re.M | re.I)
    if not m:
        raise PexNativeError("design/netlist/bandgap_core.spice has no embedded .subckt error_amp")
    amp_block = m.group(0)
    core_top = core_text[: m.start()]

    core_devs, core_params = _devices_and_params(_join_continuations(core_top))
    amp_devs, amp_params = _devices_and_params(_join_continuations(amp_block))
    inj_devs, inj_params = _devices_and_params(_join_continuations(inj_text))

    # XAMP VB VA GDRV TAIL VDD VSS error_amp  <->  VINP VINN AOUT ITAIL VDD VSS
    xamp = [d for d in core_devs if d.startswith("XAMP ")]
    if len(xamp) != 1:
        raise PexNativeError("expected exactly one XAMP card in design/netlist/bandgap_core.spice")
    core_devs = [d for d in core_devs if not d.startswith("XAMP ")]
    xt = xamp[0].split()
    actual = xt[1:7]
    amp_map = dict(zip(("VINP", "VINN", "AOUT", "ITAIL", "VDD", "VSS"), actual))
    inj_map = {"VSENSE": "VOUT"}  # injector senses the output (reference.spice: MMNS gate = VOUT)

    flat = list(core_devs)
    flat += [_remap(d, amp_map) for d in amp_devs]
    flat += [_remap(d, inj_map) for d in inj_devs]
    names = [d.split()[0] for d in flat]
    dup = sorted({n for n in names if names.count(n) > 1})
    if dup:
        raise PexNativeError(f"device name collision composing the reference: {dup}")

    seen, params = set(), []
    for p in core_params + amp_params + inj_params:
        if p not in seen:
            seen.add(p)
            params.append(p)
    header = [
        "* sim/pex-native schematic reference -- GENERATED by compose_reference.py, do not edit.",
        "* Flat, device-level composed cell (core + error_amp + startup_injector) with the",
        f"* routed layout's {len(ROUTED_PORTS)}-pin list, so `klt pex` compares like with like (issue #335).",
        f"* inputs: {', '.join(f'design/netlist/{n}.spice' for n in ('bandgap_core', 'startup_injector'))}",
    ]
    body = [f".subckt {TOP} {' '.join(ROUTED_PORTS)}"] + flat + [f".ends {TOP}", ""]
    return "\n".join(header + params + body)


# --------------------------------------------------------------------------
# input checks
# --------------------------------------------------------------------------


def pinned_reference(digest: str) -> Path:
    """Resolve the immutable schematic bytes named by a layout or PEX record."""
    if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise PexNativeError(f"invalid reference SHA-256: {digest!r}")
    path = HERE / "reference" / f"{digest}.spice"
    if not path.is_file() or sha256_file(path) != digest:
        raise PexNativeError(f"missing or corrupt reference snapshot: {path}")
    return path


def layout_reference(gds: Path) -> Path:
    digest = sha256_file(gds)
    pins = json.loads((HERE / "reference" / "gds-references.json").read_text())
    if digest not in pins:
        raise PexNativeError(f"no schematic reference bound to GDS {gds.name} (SHA-256 {digest})")
    return pinned_reference(pins[digest])


def record_reference(record: Path) -> Path:
    inputs = json.loads((record / "inputs.json").read_text())
    return pinned_reference(inputs.get("reference_sha256"))


def parse_ports(text: str, name: str) -> tuple[str, ...]:
    try:
        return post_layout_spice.parse_subckt_ports(text, name)
    except post_layout_spice.PostLayoutError as exc:
        raise PexNativeError(str(exc)) from exc


def check_reference(reference_text: str, extracted_text: str) -> None:
    """Raise `PexNativeError` unless the schematic reference can be compared
    with the extracted cell: identical pin list in identical order, and the
    startup injector the cell draws is present in the reference.

    Which injector the cell draws is read off the extracted header's own
    promoted pins (issue #315): a cell promoting the level flag `FL`/`FH`
    must find DR-022's eleven devices in the reference, any other the
    original six. The pins are compared first, so a reference that dropped
    a DR-022 device AND its flag ports is refused as a pin mismatch, and one
    that kept the ports but lost a device card is refused here -- the
    inventory is never inferred from which optional cards the reference
    still carries."""
    ref_ports = parse_ports(reference_text, TOP)
    ext_ports = parse_ports(extracted_text, TOP)
    if tuple(p.upper() for p in ref_ports) != tuple(p.upper() for p in ext_ports):
        raise PexNativeError(
            "reference/extracted pin mismatch: reference declares "
            f"{' '.join(ref_ports)} but the extracted cell declares {' '.join(ext_ports)} "
            "(pin list AND order must match; bare-core vs composed-cell compares different circuits)"
        )
    try:
        devices = post_layout_spice.injector_inventory(ext_ports)
    except post_layout_spice.PostLayoutError as exc:
        raise PexNativeError(str(exc)) from exc
    cards = {ln.split()[0].upper() for ln in _join_continuations(reference_text)
             if ln.strip() and not ln.lstrip().startswith(("*", "."))}
    missing = [d for d in post_layout_spice.injector_cards(devices, "X") if d not in cards]
    if missing:
        raise PexNativeError(
            f"reference lacks the startup injector (missing device cards {missing} of the "
            f"{len(devices)} the extracted cell's pins require); the extracted "
            "cell draws it, so a bare-core reference is a different circuit"
        )
    if not {"NE", "NG"} <= {p.upper() for p in ext_ports}:
        raise PexNativeError("extracted cell does not promote the injector nets NE/NG: injector not drawn")


def check_matrix(measurement_doc: dict, expected: list[str] | None = None) -> None:
    """Raise unless `measurement_doc` (the `{"corners": [...]}` document a
    measure command prints) carries every declared corner exactly once, each
    with at least one measurement entry (an errored corner must be present
    with status "error", never dropped)."""
    expected = expected or corner_ids()
    got = [c.get("corner_id") for c in measurement_doc.get("corners", [])]
    dups = sorted({g for g in got if got.count(g) > 1})
    missing = [e for e in expected if e not in got]
    extra = [g for g in got if g not in expected]
    if missing or dups or extra:
        raise PexNativeError(
            f"incomplete corner matrix: {len(got)} of {len(expected)} corners; "
            f"missing={missing} duplicate={dups} unexpected={extra}"
        )
    for c in measurement_doc["corners"]:
        if not c.get("measurements"):
            raise PexNativeError(f"corner {c.get('corner_id')} has no measurement entries")


# --------------------------------------------------------------------------
# DUT body
# --------------------------------------------------------------------------


def side_block(side: str, text: str) -> str:
    """Flat `.subckt bandgap_core_routed` block (plus, for the schematic side,
    the `.param` lines it needs) from the netlist klt pex hands us."""
    if side == "extracted":
        n_generic = sum(
            1 for line in text.splitlines() if post_layout_spice.GENERIC_X_RES_RE.match(line.strip())
        )
        translated, counts = post_layout_spice.translate_extracted_netlist(text)
        if n_generic and n_generic != counts["res"]:
            raise PexNativeError(
                f"resistor translation coverage mismatch: generic X cards {n_generic}, translated {counts['res']}"
            )
        return post_layout_spice.extract_subckt_block(translated, TOP)
    if side == "schematic":
        params = [ln for ln in text.splitlines() if ln.lstrip().lower().startswith(".param")]
        return "\n".join(params + [post_layout_spice.extract_subckt_block(text, TOP)])
    raise PexNativeError(f"unknown KLT_PEX_SIDE {side!r}")


_TB_BODY = """V1 VDD 0 'vsup'
.save i(v1)
XBG VREF GDRV VDD 0 bandgap_core
.nodeset v(vref)=1.2 v(gdrv)=2.2
"""


def wrapper(core_ports: tuple[str, ...]) -> str:
    return post_layout_spice.build_core_wrapper(
        core_subckt=TOP, core_port_order=core_ports, exposed=EXPOSED
    )


def dut_body(core_block: str) -> list[str]:
    """DUT body for `sim/bin/corner-run.py::build_deck()` (local probe; pass
    it as `+ [""]`, since `.control` follows directly) and
    `sim/bin/batch_sim.py::build_groups()` (fleet; `netlist_text()` closes the
    file itself): the testbench and `core_block` (a flat
    `.subckt bandgap_core_routed`) behind the 4-pin wrapper."""
    return [_TB_BODY, wrapper(parse_ports(core_block, TOP)), core_block]
