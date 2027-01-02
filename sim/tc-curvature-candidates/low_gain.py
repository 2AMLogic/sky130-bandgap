"""The `low-gain` variant of `renull-divider` (issue #956), as card edits.

`body()` rewrites the exact device and parameter cards of a pinned netlist
snapshot; it never edits `design/`. The same edit applies to every snapshot
that carries the `bandgap_core` subcircuit (TC, PSRR and startup benches).

The amplifier offset reaches the output through about 1 + K, K = R2/R1. K is
set by the PTAT voltage it has to multiply, so a larger emitter-area ratio
lowers the gain at the same zero-slope point:

- Q2 grows from 8 to Q2_UNITS `W3p40L3p40` units. Q1 keeps its eight small
  units, which dominate the pair's mismatch in the PDK model.
- R1 grows from 7 to 12 units, slightly more than the PTAT voltage does, which
  keeps the peak supply current below `renull-divider`.
- R2 is re-nulled in the chained resistor model (coarse + fine units).
- The output divider of `renull-divider` is redrawn with narrow units, which
  pays for the larger Q2. Every divider unit is identical.
"""

import sys
from pathlib import Path

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "bin"))

import res_array_common  # noqa: E402

Q2_UNITS = 24
N_R1 = 12
R2_COARSE = 66
R2_FINE = 22
COARSE_UM = 5.0
FINE_UM = 0.5
DIV_W_UM = 0.35
DIV_L_UM = 6.0
DIV_TOP = 4
DIV_BOTTOM = 75
CORE_SEED_V = 1.268
STOCK_PARAMS = {"n_pnp_ptat": "8", "n_r1": "7", "n_r2": "51", "n_r2_fine": "20"}
# Cards whose VOUT terminal is the core's own output node.
CORE_OUTPUT_CARDS = ("XMPOUT VOUT GDRV VDD VDD ", "XR2A R2A_HD2 VOUT VSS ", "XR2B R2B_HD2 VOUT VSS ")
LAST_CARD = "XQ2 VSS VSS VBQ sky130_fd_pr__pnp_05v5_W3p40L3p40 m='n_pnp_ptat' mult='n_pnp_ptat'"


def divider_lines(top=DIV_TOP, bottom=DIV_BOTTOM, width=DIV_W_UM, length=DIV_L_UM):
    """`top` + `bottom` identical series units; the tap between them is VOUT."""
    return [
        *res_array_common.chain_lines("DIVT", "VCORE", "VOUT", [length] * top, "VSS", width),
        *res_array_common.chain_lines("DIVB", "VOUT", "VSS", [length] * bottom, "VSS", width),
    ]


def head_counts():
    """Replica counts behind each head-chain drop (`n_r1_ov`, `n_r2_ov`)."""
    r2 = R2_COARSE + R2_FINE - 1
    return {"r1": N_R1 - 1, "r2a": r2, "r2b": r2}


def body(base, *, q2=Q2_UNITS, n_r1=N_R1, r2=(R2_COARSE, R2_FINE), divider=(DIV_TOP, DIV_BOTTOM)):
    """Edit one snapshot body."""
    coarse, fine = r2
    new = {"n_pnp_ptat": q2, "n_r1": n_r1, "n_r2": coarse + fine * FINE_UM / COARSE_UM, "n_r2_fine": fine}
    edits = {f".param {k}={v}": f".param {k}={new[k]:g}" for k, v in STOCK_PARAMS.items()}
    out, hit, in_core = [], [], False
    for line in base:
        if line.startswith(".subckt "):
            in_core = line.split()[1] == "bandgap_core"
        if in_core and line in edits:
            hit.append(line)
            line = edits[line]
        elif in_core and line.startswith(CORE_OUTPUT_CARDS):
            hit.append(next(c for c in CORE_OUTPUT_CARDS if line.startswith(c)))
            line = line.replace(" VOUT ", " VCORE ", 1)
        out.append(line)
        if in_core and line == LAST_CARD:
            hit.append(line)
            out += ["* issue #956 output scaling: identical narrow units", *divider_lines(*divider),
                    f".nodeset v(VCORE)={CORE_SEED_V}"]
    if sorted(hit) != sorted([*edits, *CORE_OUTPUT_CARDS, LAST_CARD]):
        raise ValueError(f"snapshot cards do not match the stock core: {hit}")
    return out
