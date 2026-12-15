#!/usr/bin/env python3
"""How far would vref_27 move if VB's resistor-to-resistor segment carried the geometry R? (issue #573)

Copies the r2 record's extracted.spice in memory (the record is never written),
replaces `RVB_seg8` (the ladder segment between VB's two resistor terminals
VB__t8/VB__t9, the only DC-carrying one -- the other VB terminals are pfet
gates) by each given value, and runs attribute_delta's tt/27C/3.30V probe:
one sequential local `ngspice -b` per value, no grid.

  python3 -I sim/pex-native/geometry_probe.py 95 399
"""
import re
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import attribute_delta as ad  # noqa: E402
import pexlib  # noqa: E402

RECORD = HERE / "records" / "20261115-distributed-rc-r2"


def probe(text: str, label: str, pdk) -> dict:
    return ad.probe_block(pexlib.side_block("extracted", text), pdk, Path(tempfile.mkdtemp(prefix=f"geo-{label}-")), label)


def main(vals: list[str]) -> int:
    pdk = ad.resolve_pdk()
    schem = ad.probe_block(pexlib.side_block("schematic", pexlib.record_reference(RECORD).read_text()), pdk,
                           Path(tempfile.mkdtemp(prefix="geo-schem-")), "schematic")
    v_s = schem["VREF"]
    text = (RECORD / "extracted.spice").read_text()
    print(f"schematic VREF {v_s:.6f} V")
    for v in [None] + vals:
        t = text if v is None else re.sub(r"^(RVB_seg8 \S+ \S+ )\S+", rf"\g<1>{v}", text, flags=re.M)
        assert v is None or t != text
        r = probe(t, str(v), pdk)
        print(f"RVB_seg8={'998.987 (record)' if v is None else v} ohm: VREF {r['VREF']:.6f} V, "
              f"delta {1e3 * (r['VREF'] - v_s):+.3f} mV")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
