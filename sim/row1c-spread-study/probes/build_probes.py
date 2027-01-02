#!/usr/bin/env python3
"""Rebuild the probe netlists of issue #956 from committed snapshots.

Writes, next to this script, `netlist_injector.cir` (the low-gain core with
the stock November startup injector, the circuit of the 45-corner injector
record) and `netlist_bare.cir` (the same core without it), each with the
3.30 V request header `sim/bin/batch_sim.py` writes. Run from any directory;
`netlist_*.cir` are not committed (see `.gitignore`).
"""

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import row1c_common as c  # noqa: E402

HEADER = ["* issue #956 probe netlist; the header is sim/bin/batch_sim.py netlist_text() at 3.30 V",
          ".param vsup=3.3", ".option wnflag=1", ".option reltol=1e-6", ".option vntol=1e-9", ".option abstol=1e-15"]

for name, body in (("injector", c.rl.variant_body("key-corners", "low-gain")), ("bare", c.low_gain_body(22))):
    out = HERE / f"netlist_{name}.cir"
    out.write_text("\n".join(HEADER + body) + "\n")
    print(out.name, len(body), "lines")
