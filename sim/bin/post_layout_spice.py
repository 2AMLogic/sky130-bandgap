#!/usr/bin/env python3
"""The pure extracted-SPICE text layer for the post-layout (extracted-netlist)
benches (issue #16): `translate_extracted_netlist()` (generic LVS
device-class cards -> simulatable sky130 vendor models), the MOS-flavour
wrapper gate (`bound_mos_wrapper_census()`, `check_parasitics_mos_flavour()`,
issue #621) and the `.subckt` slicing/wrapping helpers
(`extract_subckt_block()`, `parse_subckt_ports()`, `build_core_wrapper()`,
`strip_schematic_subckts()`) -- moved verbatim out of
`sim/bin/post_layout_common.py` (issue #816) together with `PostLayoutError`,
which that module re-exports so the class stays one object across all three
post-layout modules. The per-device-class rationale (why `klt extract`'s
placeholder model names are not simulatable, why the PDK-bound resistor and
PNP cards pass through unchanged while the MOS cards are rewritten, and the
ngspice/sky130 unit-suffix quirk the translation works around) is
`post_layout_common.py`'s module docstring, points 2 and 3, where the whole
three-step recipe is laid out; the two references to "the module docstring"
below mean that one.

This is the leaf of a one-way, three-tier layering -- nothing here imports
either of the other two:

    post_layout_spice  <-  post_layout_common  <-  post_layout_runner

The only imports are stdlib (`re`, `sys`, `pathlib`) and the shared
MOS-flavour census and scorer in `scripts/ci/mos_flavour.py` (issue #727) --
no `json`, `shutil`, `subprocess`, `tempfile`, `content_hash` or `sim_common`
-- so a consumer that needs only the SPICE text transforms or the flavour
gate (`sim/pex-native/measure_command.py`,
`scripts/ci/tests/test_mos_flavour.py`) no longer loads layout-record
resolution, artifact-store GDS fetching or `klt extract --parasitics`
snapshot management to reach them. `sim/tests/test_post_layout_batch.py`'s
`ModuleBoundaryTest` pins the boundary with a fresh-interpreter import.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts" / "ci"))
from mos_flavour import check_mos_flavour, raw_mos_card_counts  # noqa: E402


class PostLayoutError(RuntimeError):
    """A problem the operator has to fix; never produces a record."""


# --------------------------------------------------------------------------
# device-class translation (generic LVS placeholders -> simulatable vendor models)
# --------------------------------------------------------------------------

_MOS_GEOMETRY_UNIT_RE = re.compile(
    r"(?<!\S)((?:L|W|AS|AD|PS|PD)\s*=\s*[+-]?(?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?)[UP]\b",
    re.I,
)
_M_RE = re.compile(r"^(M\$\S+)\s+(\S+)\s+(\S+)\s+(\S+)\s+(\S+)\s+(nfet|pfet)\s+(.*)$")
_Q_RE = re.compile(r"^(Q\$\S+)\s+(\S+)\s+(\S+)\s+(\S+)\s+pnp\s+AE=([0-9.]+)P.*$")
# Trailing device parameters after the model name are OPTIONAL and ignored.
# They have to be: KLayout 0.30.10 wrote `R$n <a> <b> <bulk> <value>
# res_high_po` and 0.30.12 writes `... res_high_po L=5U W=1U`, and this
# pattern was anchored on `res_high_po$`. Against the newer writer it matched
# nothing at all, so every resistor fell through untranslated and
# `run_post_layout_experiment`'s own translation-coverage guard aborted the
# run (`translated ... res=0, extraction reports ... res_high_po=145`) --
# which is the guard doing its job, but it stopped every post-layout bench in
# the suite from running at all. The geometry is not needed either way: the
# translated card is a plain ngspice resistor stated at the extracted
# `<value>` in ohms, so L/W carry no information the value does not already
# carry. Reproduced on the unmodified pre-issue-#285 layout record, i.e. this
# is an environment/KLayout-version brittleness, not a layout change.
_R_RE = re.compile(
    r"^(R\$\S+)\s+(\S+)\s+(\S+)\s+(\S+)\s+([0-9.]+)\s+res_high_po\b.*$"
)

# klt 0.8.0 (issue #540) emits the SAME resistor as a subcircuit-style card
# with an `X` prefix and the value moved into a NAMED parameter, after the
# device-class name rather than before it:
#
#   klt 0.5.0:  R$98 <a> <b> <bulk> 2003.841367 res_high_po L=5U W=1U
#   klt 0.8.0:  X$98 <a> <b> <bulk> res_high_po r=2003.841367 L=5U W=1U
#
# `_R_RE` matches neither prefix nor parameter shape there, so against a
# 0.8.0 extraction all 145 resistors fell through untranslated and
# `build_extracted_body`'s coverage guard aborted the run (`translated ...
# res=0, extraction reports ... res_high_po=145`) -- the guard working, but
# it blocks the bench entirely. This is the THIRD resistor card shape this
# translator has had to absorb (see `_R_RE`'s own 0.30.10-vs-0.30.12 note):
# the extracted netlist's per-device card syntax is not a stable contract
# across klt releases, filed generically as the tool gap
# 2AMLogic/klayout-tools#5741.
#
# The native PEX hook counts generic X cards with this matcher. Its
# attribution probes use the captured instance suffix, terminals and value.
#
# The dialect tests read the unbound klt 0.5.0 and 0.8.0 snapshots directly
# and require identical device resistor cards after translation. The `R$`
# and `X$` prefixes keep the two patterns mutually exclusive.
# Device-instance numbers are unique across classes, so renaming `X$98` to
# `R$98` cannot collide with the `X$`-prefixed MOS/PNP cards this function
# emits. The dropped bulk terminal and the discarded L/W are the same
# deliberate simplifications `_R_RE` documents, for the same reason.
GENERIC_X_RES_RE = re.compile(
    r"^X(\$\S+)\s+(\S+)\s+(\S+)\s+(\S+)\s+res_high_po\s+r=([0-9.eE+-]+)\b.*$"
)

# --------------------------------------------------------------------------
# PDK-BOUND cards (issue #614): `klt extract --parasitics --pdk <variant>`
# binds each device to its PDK subcircuit instead of a generic class card,
# so the resistor rewrite above is retired for these netlists -- the bound
# card IS the vendor model, with its bulk terminal and drawn geometry, and
# it carries the model's own temperature behaviour (the fixed `R` card the
# legacy translation emits is temperature-flat, which made the extracted
# side's vref_min/vref_max/box-TC observables not like-for-like against the
# schematic side; sim/pex-native/README.md's "Resistor value and temperature
# behaviour" table measured the split: the model moves +5.2 % / -2.4 % over
# -40..125 C while the card stayed flat). Bound dialects (klt 0.8.0):
#
#   X$98 <a> <b> <bulk> sky130_fd_pr__res_high_po l=5 w=1
#   X$74 <c> <b> <e> sky130_fd_pr__pnp_05v5_W0p68L0p68 | ..._W3p40L3p40
#   X$1  <d> <g> <s> <b> sky130_fd_pr__nfet_01v8 L=20 W=8 AS=3.36 ...
#
# Resistors and PNPs pass through UNCHANGED (counted, so the coverage guard
# still holds). MOS cards are the one class still rewritten: the binding
# keys the MOS flavour off the drawn `hvi` marker layer (75/20), and this
# design's routed GDS draws none, so klt binds every MOS to the thin-oxide
# `_01v8` pair while the design's own schematics instantiate the 5 V
# `g5v0d10v5` pair for all 73 devices (the layout-record finding is filed as
# its own issue; the binding has no flavour override, filed generically at
# 2AMLogic/klayout-tools). Simulating the bound `_01v8` cards as-is would
# swap the extracted side's transistors to a different oxide flavour than
# the schematic side's, a far larger like-for-like artefact than the one
# this issue removes -- so per the issue's step 4 the MOS class keeps the
# local translation. A marked device already has the intended model. Both
# dialects preserve geometry and explicit parameters. Missing nrd/nrs take
# this design's `0.29/w` convention (the PDK wrapper defaults to `0.14/w`).
#
# The `l=`/`w=` parameter names (lowercase, no unit suffix) are the
# convention `sky130_fd_pr__res_high_po`'s own `.subckt` declares; the
# PDK's model library sets `.option scale=1.0u` globally
# (continuous/models_global.spice), so the bare micrometre numbers resolve
# exactly as the schematic's `W=1 L=5` calls do -- verified by probe at the
# 0.8.0 pin: 1955.24 / 2003.84 / 2108.60 ohm at -40 / 27 / 125 C, tt,
# against 2003.843 ohm extracted at 27 C.
_X_BOUND_RES_RE = re.compile(
    r"^(X\$\S+)\s+(\S+)\s+(\S+)\s+(\S+)\s+sky130_fd_pr__res_high_po\s+"
    r"l=([0-9.]+)\s+w=([0-9.]+)\s*$"
)
#: The two fixed PNP macros are whitelisted by name: a bound netlist whose
#: PNP picked any other macro must fail the coverage guard, not pass an
#: unknown subckt silently on to ngspice.
_X_BOUND_PNP_RE = re.compile(
    r"^(X\$\S+)\s+(\S+)\s+(\S+)\s+(\S+)\s+"
    r"sky130_fd_pr__pnp_05v5_W(?:0p68L0p68|3p40L3p40)\s*$"
)
_X_BOUND_M_RE = re.compile(
    r"^(X\$\S+)\s+(\S+)\s+(\S+)\s+(\S+)\s+(\S+)\s+"
    r"sky130_fd_pr__(nfet|pfet)_(?:01v8|g5v0d10v5)\s+(.*)$"
)

# Boundary between the two PNP unit sizes this design draws (0.4624 um^2
# small/CTAT vs 11.56 um^2 large/PTAT) -- see post_layout_common's module
# docstring point 2.
_PNP_AE_SMALL_LARGE_BOUNDARY_UM2 = 1.0

# design/bandgap_core.sch's / design/error_amp.sch's own nrd=nrs=0.29/W_um
# diffusion-series-resistance convention (reproduced by inspection of every
# XM* line in both schematics: 0.03625 @ W=8, 0.0145 @ W=20, 0.048333 @ W=6,
# 0.0096667 @ W=30 all solve k=0.29 exactly).
_NRD_NRS_K = 0.29


# --------------------------------------------------------------------------
# the startup injector's device inventory (issue #315)
# --------------------------------------------------------------------------
# Two input checks enumerate the devices `design/startup_injector.sch`
# instantiates, each in the card dialect of the netlist it reads: the
# post-layout startup benches check the LVS reference
# (`post_layout_common.require_layout_draws_injector`, `MMPC1` / `QQS` in
# layout/bandgap-core/reference.spice) and the native-pex pilot checks the
# schematic reference (`pexlib.check_reference`, `XMPC1` / `XQS` in the
# xschem netlists). They used to carry two hand-kept lists, so the same
# device was entered twice and the two could drift. The inventory lives here
# once, under the bare name each card carries before its prefix, and each
# check renders it in its own dialect (`injector_cards`).

#: The card-class prefix `layout/bandgap-core/reference.spice` gives each
#: device class (`MMPC1` is the `M` card of `MPC1`, `QQS` the `Q` card of `QS`).
INJECTOR_DEVICE_CLASS_PREFIX = {"mos": "M", "pnp": "Q"}

#: The six devices issue #285 drew into the composed cell, in the card order
#: `layout/bandgap-core/reference.spice` states them.
INJECTOR_DEVICES_ORIGINAL = (
    ("MPC1", "mos"),
    ("MPC2", "mos"),
    ("MNS", "mos"),
    ("QS", "pnp"),
    ("MNI", "mos"),
    ("MNC", "mos"),
)
#: The five devices DR-022's `mpc2_vs_flag` added (issue #315): the MFL/MFI
#: ratioed inverter, the MFP/MFN restoring inverter and the MNF clamp.
INJECTOR_DEVICES_DR022 = (
    ("MFL", "mos"),
    ("MFI", "mos"),
    ("MFP", "mos"),
    ("MFN", "mos"),
    ("MNF", "mos"),
)
#: The level flag's two nets. The composed cell promotes both to top-level
#: pins when it draws the DR-022 devices, and to neither when it does not.
LEVEL_FLAG_PINS = ("FL", "FH")


def injector_inventory(promoted_pins) -> tuple[tuple[str, str], ...]:
    """The injector devices a cell promoting `promoted_pins` must state.

    The caller hands in the pins the LAYOUT side already selected -- the
    record's own `extract.json` for the post-layout guard, the extracted
    header for the pex check -- never the reference's cards: choosing by
    which optional cards happen to be present would let a partial DR-022
    reference fall back to the six-device check. A cell promoting both
    `LEVEL_FLAG_PINS` must state all eleven devices; one promoting neither
    must state the original six. Promoting exactly one of the two is a
    malformed cell and is refused rather than graded against either list.
    """
    promoted = {pin.upper() for pin in promoted_pins}
    level_flag = set(LEVEL_FLAG_PINS) & promoted
    if level_flag == set(LEVEL_FLAG_PINS):
        return INJECTOR_DEVICES_ORIGINAL + INJECTOR_DEVICES_DR022
    if level_flag:
        raise PostLayoutError(
            f"a cell promoting only {sorted(level_flag)} of the level-flag nets "
            f"{list(LEVEL_FLAG_PINS)} is malformed: the DR-022 level flag promotes both or neither"
        )
    return INJECTOR_DEVICES_ORIGINAL


def injector_cards(devices, wrapper: str | None = None) -> tuple[str, ...]:
    """The card names `devices` takes in one netlist dialect.

    `wrapper` is the subcircuit-wrapper prefix every card of that dialect
    carries (the xschem netlists instantiate each device as `XMPC1`, `XQS`):
    `injector_cards(devices, "X")`. `None` renders the bare card-class
    dialect of `layout/bandgap-core/reference.spice` (`MMPC1`, `QQS`).
    """
    if wrapper is not None:
        return tuple(f"{wrapper}{name}" for name, _cls in devices)
    return tuple(INJECTOR_DEVICE_CLASS_PREFIX[cls] + name for name, cls in devices)


def join_continuations(text: str) -> list[str]:
    """Join SPICE '+' continuation lines to the preceding card."""
    joined: list[str] = []
    for line in text.splitlines():
        stripped = line.lstrip()
        if stripped.startswith("+") and joined:
            joined[-1] += " " + stripped[1:].strip()
        else:
            joined.append(line)
    return joined


def translate_extracted_netlist(text: str) -> tuple[str, dict[str, int]]:
    """Translate `klt extract --parasitics`'s generic device-class SPICE
    into a directly ngspice-simulatable netlist against the pinned sky130
    PDK. See post_layout_common's module docstring (point 2) for the full
    rationale per device class.

    Returns (translated_text, counts) where counts tallies how many of each
    device class were translated (a bound card that passes through unchanged
    counts the same as a legacy card that is rewritten) -- callers should
    assert this against the layout record's own documented device_counts as
    a translation-coverage guard (a class this function doesn't recognize is
    left untouched and will fail loudly at ngspice load time, but a SILENT
    undercount would not).
    """
    out: list[str] = []
    counts = {"mos": 0, "pnp": 0, "res": 0}
    for ln in join_continuations(text):
        s = ln.strip()

        m = _M_RE.match(s) or _X_BOUND_M_RE.match(s)
        if m:
            name, d, g, src, b, cls, rest = m.groups()
            model = f"sky130_fd_pr__{cls}_g5v0d10v5"
            geometry = _MOS_GEOMETRY_UNIT_RE.sub(r"\1", rest)
            supplied = dict(re.findall(r"(?<!\S)(\w+)\s*=\s*(\S+)", geometry.lower()))
            defaults = {}
            if "nrd" not in supplied or "nrs" not in supplied:
                squares = _NRD_NRS_K / float(supplied.get("w", "1"))
                defaults.update(nrd=f"{squares:.6f}", nrs=f"{squares:.6f}")
            defaults.update(nf=1, mult=1, sa=0, sb=0, sd=0)
            missing = [f"{key}={value}" for key, value in defaults.items() if key not in supplied]
            out.append(" ".join([f"X{name[1:]} {d} {g} {src} {b} {model}", geometry, *missing]))
            counts["mos"] += 1
            continue

        m = _Q_RE.match(s)
        if m:
            name, c, b, e, ae = m.groups()
            ae_um2 = float(ae)
            model = (
                "sky130_fd_pr__pnp_05v5_W0p68L0p68"
                if ae_um2 < _PNP_AE_SMALL_LARGE_BOUNDARY_UM2
                else "sky130_fd_pr__pnp_05v5_W3p40L3p40"
            )
            out.append(f"X{name[1:]} {c} {b} {e} {model} m=1")
            counts["pnp"] += 1
            continue

        m = _X_BOUND_PNP_RE.match(s)
        if m:
            out.append(s)
            counts["pnp"] += 1
            continue

        m = _R_RE.match(s)
        if m:
            name, a, b, _bulk, val = m.groups()
            out.append(f"{name} {a} {b} {val}")
            counts["res"] += 1
            continue

        m = GENERIC_X_RES_RE.match(s)
        if m:
            name, a, b, _bulk, val = m.groups()
            out.append(f"R{name} {a} {b} {val}")
            counts["res"] += 1
            continue

        m = _X_BOUND_RES_RE.match(s)
        if m:
            out.append(s)
            counts["res"] += 1
            continue

        out.append(ln)

    result = "\n".join(out)
    result = re.sub(r"\bvsubs\b", "VSS", result)
    return result, counts


# --------------------------------------------------------------------------
# Raw-card census of an extracted netlist (issue #613): the per-class device
# count and parasitic card totals a `klt pex --extract-only` report does not
# carry, read from klt's own per-card `* device instance` annotation
# --------------------------------------------------------------------------

# `* device instance $1 r0 *1 181.085,65.12 nfet` precedes every drawn device
# card and names its class; the parasitic cards the same writer emits end at
# the placeholder coordinate instead (`* device instance cc_VA_VB r0 *1 0,0`).
_DEVICE_INSTANCE_RE = re.compile(
    r"^\* device instance \S+ \S+ \S+ \S+\s+(?P<device_class>[A-Za-z_][\w.]*)\s*$"
)
_PARASITIC_CARD_RE = re.compile(r"^[RC]\S+")


def spice_device_class_census(netlist_text: str) -> dict[str, int]:
    """Per-class count of the drawn device cards in a klt-written SPICE
    netlist, keyed by the class `klt extract`'s own `device_counts` uses
    (nfet/pfet/pnp/res_high_po on this cell).

    Read from the writer's `* device instance ... <class>` annotations, not
    from the cards, so it stays independent of
    `translate_extracted_netlist`'s card recognition -- the coverage guard
    in `build_extracted_body` compares the two.
    """
    counts: dict[str, int] = {}
    for line in netlist_text.splitlines():
        m = _DEVICE_INSTANCE_RE.match(line.strip())
        if m:
            key = m.group("device_class")
            counts[key] = counts.get(key, 0) + 1
    return counts


def spice_parasitic_card_census(netlist_text: str) -> dict[str, int]:
    """Count the `R` and `C` cards of a klt-written SPICE netlist (the
    `r_count` / `c_count` `klt extract --parasitics` reports in its JSON)."""
    counts = {"r_count": 0, "c_count": 0}
    for line in join_continuations(netlist_text):
        if _PARASITIC_CARD_RE.match(line.strip()):
            counts["r_count" if line.lstrip()[0] == "R" else "c_count"] += 1
    return counts


# --------------------------------------------------------------------------
# MOS flavour gate (issue #621): the PDK-bound extraction itself must bind
# the thick-oxide wrappers, BEFORE any local translation runs
# --------------------------------------------------------------------------


def bound_mos_wrapper_census(netlist_text: str) -> dict[str, int]:
    """Count subckt-wrapper `X` cards per `sky130_fd_pr__*fet*` model name.

    The layout gate's own census (issue #620), shared through
    `scripts/ci/mos_flavour.py` (issue #727) so the two gates can never
    parse a card differently, applied to the parasitics snapshot the
    benches simulate: resistors (`res_high_po`) and PNPs never contain
    `fet`, so the count is a MOS-only census by construction.
    """
    return raw_mos_card_counts(netlist_text)


def check_parasitics_mos_flavour(
    pex_text: str, expected: dict[str, int], record_id: str
) -> dict:
    """Gate the snapshot's raw MOS wrapper binding against the record's
    geometry-derived flavour counts, before `translate_extracted_netlist`
    rewrites a single MOS card (issue #621).

    `expected` is the record's own `flavour.json` `expected` block -- the
    finger counts #620 derived from `reference.spice`'s `m=` per polarity
    and confirmed on the raw PDK-bound extraction of this very GDS. The
    parasitics snapshot is extracted from the same GDS with the same
    `--pdk` binding, so its census must agree. Both halves of the check
    catch a SINGLE wrong card: one thin-oxide card among otherwise-correct
    devices leaves its polarity one short (caught by the exact-count
    comparison) even when the total MOS count still agrees, and adds one
    unexpected model to the census. A simulation-only model substitution
    cannot establish the oxide flavour -- the extraction must.

    The scoring is the layout gate's own `check_mos_flavour`
    (`scripts/ci/mos_flavour.py`, issue #727); this wrapper adds the
    record-scoped `PostLayoutError` an unclean verdict raises.
    """
    result = check_mos_flavour(pex_text, expected)
    if not result["clean"]:
        detail = f"expected {expected}, observed {result['observed']}"
        if result["unexpected_mos_models"]:
            detail += (
                f", unexpected wrapper models {result['unexpected_mos_models']}"
            )
        raise PostLayoutError(
            f"layout record {record_id}: the PDK-bound parasitics snapshot's MOS "
            f"wrapper binding does not agree with the record's geometry-derived "
            f"flavour counts (flavour.json): {detail}. A single wrong-flavour card "
            "fails even when the total MOS count agrees, and a simulation-only "
            "model substitution cannot establish the oxide flavour (issue #621) -- "
            "the extraction itself must bind the thick-oxide wrappers"
        )
    return result


# --------------------------------------------------------------------------
# subcircuit slicing & wrapping
# --------------------------------------------------------------------------


def extract_subckt_block(text: str, name: str) -> str:
    """Pull out one `.SUBCKT <name> ... .ENDS <name>` block (case-insensitive)."""
    m = re.search(
        rf"(\.SUBCKT\s+{re.escape(name)}\b.*?\.ENDS\s+{re.escape(name)})",
        text,
        re.S | re.I,
    )
    if not m:
        raise PostLayoutError(f"no .SUBCKT {name} ... .ENDS block found")
    return m.group(1)


def parse_subckt_ports(text: str, name: str) -> tuple[str, ...]:
    """Parse the actual, as-extracted `.SUBCKT <name> <port> <port> ...`
    header's port list, in declaration order.

    `klt extract --parasitics` does not always promote the same top-level
    pin set `klt extract`'s plain (non-parasitics) pass does: a wider
    `ROUTE_WIDTH_UM` layout has been observed to additionally promote the
    synthesized substrate net (`vsubs`) to an explicit 12th `.SUBCKT` port
    that the plain-extraction 11-pin set (`D1 D2 GDRV PN TAIL VA VB VBQ VDD
    VOUT VSS`) does not carry -- see
    `spec/decision-records/DR-008-psrr-post-layout-margin-proposal.md`'s
    harness-fragility side finding. A caller that hardcodes the 11-pin order
    (`build_core_wrapper`'s previous default) silently mis-binds `XCORE`'s
    positional node list against a 12-port header in that case (ngspice then
    fails to resolve the call, reporting an "unknown subckt" style error
    instead of the real PSRR numbers) -- parsing the header actually written
    by this run's own extraction avoids assuming a fixed pin count.

    Ports may repeat (e.g. the promoted `vsubs` port, after
    `translate_extracted_netlist`'s blanket `vsubs` -> `VSS` text
    substitution, becomes a second literal `VSS` entry) -- this returns the
    header exactly as declared, duplicates included: `X<inst> <nodes...>
    <subckt>` binds a call to a `.SUBCKT` by POSITION, so a caller must
    supply as many actual nodes as the header lists, in the same positions,
    not a de-duplicated set.
    """
    for line in join_continuations(text):
        fields = line.split()
        if len(fields) > 2 and fields[0].lower() == ".subckt" and fields[1].lower() == name.lower():
            return tuple(fields[2:])
    raise PostLayoutError(f"no .SUBCKT {name} header line found to parse ports from")


def build_core_wrapper(
    core_subckt: str = "bandgap_core_routed",
    *,
    core_port_order: tuple[str, ...],
    exposed: tuple[str, ...] = ("VOUT", "GDRV", "VDD", "VSS"),
) -> str:
    """`.subckt bandgap_core VOUT GDRV VDD VSS ... .ends` wrapping the
    extracted, translated `bandgap_core_routed` netlist.

    `design/bandgap_core.sym` (and therefore every existing
    `sim/*/testbench/*.sch` that instantiates it) exposes exactly 4 pins:
    VOUT, GDRV, VDD, VSS (see `design/bandgap_core.sym`'s own header
    comment: "Pin order below is the order xschem emits into @pinlist").
    The routed layout promotes those 4 plus internal nodes it labels for
    LVS visibility (INTERNAL_NODE_LABEL_NOTE,
    `layout/bandgap-core/reports/LATEST/record.md`) that the schematic
    never exposes past `design/bandgap_core.sch`'s own boundary -- 7 of
    them (D1, D2, PN, TAIL, VA, VB, VBQ) in the first routed generation,
    and more since (NE/NG with the startup injector, FH/FL with the DR-022
    level flag). This wrapper maps the 4 real external pins through and
    gives every other port a fresh, wrapper-local internal net name -- SPICE
    subckt scoping makes them genuinely internal to this one instance, byte
    for byte the same electrical topology `design/bandgap_core.sch` already
    keeps internal to its own `XAMP` call.

    `core_port_order` is REQUIRED and keyword-only: the tuple
    `parse_subckt_ports` read from THIS run's own extracted `.SUBCKT`
    header, declaration order and repeated names included. It has no
    default on purpose. The former 11-pin fallback let a caller bind 11
    positional nodes to a header with another port count or order (DR-008
    records the failed run that caused,
    `spec/decision-records/DR-008-psrr-post-layout-margin-proposal.md`),
    and it described a layout generation the promoted pins have since
    left. A caller that omits it fails at the call with `TypeError` instead
    of writing an `XCORE` call ngspice cannot resolve. This function itself
    is agnostic to the exact count/order: it maps every port not in
    `exposed` to `<port>_INT` and calls `XCORE` positionally against
    however many (and whichever) ports `core_port_order` lists, duplicates
    included.
    """
    unexposed = [p for p in core_port_order if p not in exposed]
    port_map = {p: p for p in exposed}
    port_map.update({p: f"{p}_INT" for p in unexposed})
    call_ports = " ".join(port_map[p] for p in core_port_order)
    exposed_ordered = [p for p in ("VOUT", "GDRV", "VDD", "VSS") if p in exposed]
    return (
        f".subckt bandgap_core {' '.join(exposed_ordered)}\n"
        f"XCORE {call_ports} {core_subckt}\n"
        f".ends bandgap_core\n"
    )


def strip_schematic_subckts(body_text: str, names: tuple[str, ...]) -> str:
    """Remove xschem-emitted `.subckt <name> ... .ends` blocks (with their
    `* expanding ... symbol: design/<name>.sym` header) from a netlisted
    testbench body, so a translated-layout replacement can be appended
    instead.

    The header's `.*?` gap between `expanding` and `symbol:` MUST stay tight
    (whitespace only, not DOTALL-wildcard) -- a testbench that netlists a
    THIRD schematic-level `.sym` whose own `* expanding ... symbol: ...`
    header sits between two names being stripped (e.g. the mixed-provenance
    startup benches, which also netlist `design/startup_injector.sym`
    unmodified alongside `bandgap_core`/`error_amp`) would otherwise let a
    lazy wildcard gap match starting at that THIRD header and swallow every-
    thing up to the target name's real header, deleting the third subckt's
    block as collateral damage. Reproduced and root-caused while wiring
    `sim/startup-stability-post-layout/`, issue #16: after stripping
    `bandgap_core` alone, the leftmost remaining `* expanding` line in the
    text was `design/startup_injector.sym`'s, and the old
    `\\* expanding.*?symbol:...design/error_amp\\.sym` pattern happily bound
    its start there instead of at `error_amp`'s own header, deleting the
    entire `startup_injector` block in the process. Anchoring the gap to
    `\\s+` (the fixed `* expanding   symbol:  design/<name>.sym` spacing
    xschem actually emits) makes the header match name-specific instead of
    "the nearest earlier expanding-header, whichever symbol it names".
    """
    text = body_text
    for name in names:
        pattern = (
            rf"\n\* expanding\s+symbol:\s*design/{re.escape(name)}\.sym\b.*?"
            rf"\n\.subckt\s+{re.escape(name)}\b.*?\n\.ends\n"
        )
        new_text, n = re.subn(pattern, "\n", text, flags=re.S | re.I)
        if n == 0:
            raise PostLayoutError(f"no .subckt {name} ... .ends block found to strip")
        text = new_text
    return text
