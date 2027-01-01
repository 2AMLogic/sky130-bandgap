"""The large-unit 1:8 PNP pair candidate of issue #1030, as card edits.

`body()` rewrites the exact device and parameter cards of a pinned netlist
snapshot; it never edits `design/`. The same edit applies to every snapshot
that carries the `bandgap_core` subcircuit (TC, PSRR and startup benches).

- Q1 becomes one `sky130_fd_pr__pnp_05v5_W3p40L3p40`; Q2 keeps its eight.
- `n_r2` is re-nulled to 63 coarse-equivalent units per leg (`n_r1` stays 7).
- The core's own output node is renamed VCORE inside the subcircuit and a
  divider of identical 1 x 5 um `res_high_po` units, each separately
  contacted, scales it onto the VOUT pin: DIV_TOP units from VCORE to VOUT
  and DIV_BOTTOM units from VOUT to VSS. Every bench therefore measures the
  scaled output with the network connected, and its current is in V1.
"""

import sys
from pathlib import Path

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "bin"))

import res_array_common  # noqa: E402

LARGE = "sky130_fd_pr__pnp_05v5_W3p40L3p40"
Q1_STOCK = "XQ1 VSS VSS VA sky130_fd_pr__pnp_05v5_W0p68L0p68 m='n_pnp_ctat' mult='n_pnp_ctat'"
Q1_LARGE = f"XQ1 VSS VSS VA {LARGE} m=1 mult=1"
Q2 = f"XQ2 VSS VSS VBQ {LARGE} m='n_pnp_ptat' mult='n_pnp_ptat'"
N_R2_STOCK = ".param n_r2=51"
N_R1 = 7
N_R2 = 63
UNIT_UM = 5.0
DIV_TOP = 4
DIV_BOTTOM = 140
# Cards whose VOUT terminal is the core's own output node.
CORE_OUTPUT_CARDS = ("XMPOUT VOUT GDRV VDD VDD ", "XR2A R2A_HD2 VOUT VSS ", "XR2B R2B_HD2 VOUT VSS ")


def divider_lines(top=DIV_TOP, bottom=DIV_BOTTOM):
    """`top` + `bottom` series house units; the tap between them is VOUT."""
    return [
        "* issue #1030 output scaling: identical separately-contacted units",
        *res_array_common.chain_lines("DIVT", "VCORE", "VOUT", [UNIT_UM] * top, "VSS"),
        *res_array_common.chain_lines("DIVB", "VOUT", "VSS", [UNIT_UM] * bottom, "VSS"),
    ]


def body(base, *, large_q1=True, n_r2=N_R2, divider=(DIV_TOP, DIV_BOTTOM)):
    """Edit one snapshot body. `divider=None` leaves the output unscaled."""
    out, seen = [], {"q1": 0, "n_r2": 0, "q2": 0, "core": 0}
    in_core = False
    for line in base:
        if line.startswith(".subckt "):
            in_core = line.split()[1] == "bandgap_core"
        if in_core and line == Q1_STOCK:
            seen["q1"] += 1
            line = Q1_LARGE if large_q1 else line
        elif in_core and line == N_R2_STOCK:
            seen["n_r2"] += 1
            line = f".param n_r2={n_r2:g}"
        elif in_core and divider and line.startswith(CORE_OUTPUT_CARDS):
            seen["core"] += 1
            line = line.replace(" VOUT ", " VCORE ", 1)
        out.append(line)
        if in_core and line == Q2:
            seen["q2"] += 1
            if divider:
                out += divider_lines(*divider)
    want = {"q1": 1, "n_r2": 1, "q2": 1, "core": 3 if divider else 0}
    if seen != want:
        raise ValueError(f"snapshot cards do not match the stock core: {seen} != {want}")
    return out
