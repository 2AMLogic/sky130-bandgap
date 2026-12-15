#!/usr/bin/env python3
"""layout/bin/hv_control_break.py -- size every shape of one GDS layer.

Writes a copy of a GDS with each shape on `<layer>/<datatype>` sized by a
fixed amount, and reports what changed as JSON. Exists for the routed
flow's HV DRC step (issue #620, re-derived for issue #315): the deck's
negative control is the raw injector NMOS block, and it only proves the HV
group executed if that block actually violates `hvdifftap.22`. At
`klayout-tools==0.10.0` the generator draws the block's 75/20 `hvi` marker
exactly 0.18 um past its tap -- at the rule's limit, so no marker -- where
the 0.8.0 build the control was written against drew it 0.03 um short. The
control handed to the deck is therefore this script's output: the raw
block with its `hvi` marker shrunk, which is the enclosure defect the
legality overlay exists to prevent.

Shelled out from `hv_legality.py` via `layout_common.run_venv_script` with
the layout venv's interpreter for the same reason `gds_layer_boxes.py` and
`met2_drc.py` are: the flow scripts are stdlib-only by convention and only
the venv has `klayout.db`.

Run standalone:

    layout/.venv/bin/python layout/bin/hv_control_break.py <in.gds> \
        <out.gds> --layer 75 --datatype 20 --size-um -0.05 [-o out.json]

Exits 0 on success, 1 on error (unreadable input, or no shape on the
layer, which would make the control meaningless). Requires `klayout` --
i.e. the layout venv, not the bare system interpreter the rest of the flow
runs under.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import klayout.db as db


def break_layer(
    layout: db.Layout, layer: int, datatype: int, size_um: float
) -> list[dict[str, object]]:
    """Size every shape on `layer/datatype` in place, cell by cell.

    Returns one row per cell that carries a shape on the layer: the shape
    count and the merged bbox before and after, in um. Texts on the layer
    are kept as they are -- only geometry is sized.
    """
    index = layout.find_layer(layer, datatype)
    if index is None:
        return []
    size_dbu = int(round(size_um / layout.dbu))
    rows: list[dict[str, object]] = []
    for cell in layout.each_cell():
        shapes = cell.shapes(index)
        texts = [shape.text for shape in shapes.each() if shape.is_text()]
        region = db.Region()
        for shape in shapes.each():
            if not shape.is_text():
                region.insert(shape.polygon)
        if region.is_empty() and not texts:
            continue
        count = region.count()
        dbu = layout.dbu

        def um(box: db.Box) -> list[float] | None:
            return None if box.empty() else [
                box.left * dbu, box.bottom * dbu, box.right * dbu, box.top * dbu
            ]

        before = um(region.bbox())
        region = region.sized(size_dbu)
        after = um(region.bbox())
        shapes.clear()
        shapes.insert(region)
        for text in texts:
            shapes.insert(text)
        rows.append(
            {
                "cell": cell.name,
                "shapes": count,
                "bbox_before_um": before,
                "bbox_after_um": after,
            }
        )
    return rows


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("gds_in", type=Path)
    parser.add_argument("gds_out", type=Path)
    parser.add_argument("--layer", type=int, required=True)
    parser.add_argument("--datatype", type=int, required=True)
    parser.add_argument("--size-um", type=float, required=True)
    parser.add_argument("-o", "--output", type=Path)
    args = parser.parse_args(argv)

    layout = db.Layout()
    layout.read(str(args.gds_in))
    rows = break_layer(layout, args.layer, args.datatype, args.size_um)
    shape_count = sum(int(row["shapes"]) for row in rows)
    if shape_count == 0:
        print(
            f"hv_control_break.py: {args.gds_in} carries no shape on "
            f"{args.layer}/{args.datatype}: the derived control would be "
            "the unmodified input",
            file=sys.stderr,
        )
        return 1
    args.gds_out.parent.mkdir(parents=True, exist_ok=True)
    layout.write(str(args.gds_out))
    payload = {
        "schema_version": 1,
        "checker": "layout/bin/hv_control_break.py",
        "input": str(args.gds_in),
        "output": str(args.gds_out),
        "layer": [args.layer, args.datatype],
        "size_um": args.size_um,
        "shape_count": shape_count,
        "cells": rows,
    }
    text = json.dumps(payload, indent=2) + "\n"
    if args.output:
        args.output.write_text(text)
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
