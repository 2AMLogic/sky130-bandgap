#!/usr/bin/env python3
"""Unit coverage for the routed layout record renderer (issue #731).

`layout/bin/routed_record.py` renders the flavour table in `record.md` from
`mos_flavour.HVI_MOS_MODELS` (`scripts/ci/mos_flavour.py`), the single
definition of the polarity-to-5 V-wrapper mapping the layout flavour gate
scores against (issue #727). The generator `gen_bandgap_routed.py` imports
the renderer (`from routed_record import render_record`), so the renderer
must never import the generator back: that reverse edge would be circular,
and `layout/tests/test_import_graph.py` pins it. These tests therefore patch
`mos_flavour.HVI_MOS_MODELS` directly instead of reaching the table through
`gen_bandgap_routed`, which is imported here only for its `BLOCKS` fixture.

These tests exercise `render_record()` directly with stubbed environment
lookups (`git_repo_state`, `klt_version`) and no PDK or `klt` install:

* With the unpatched mapping, the header and both polarity rows render with
  the expected wrapper names, expected/observed finger counts, and zero
  default for a missing observation.
* Patching `mos_flavour.HVI_MOS_MODELS` with stand-in model names and
  alternate ordering/entry count proves the renderer iterates the shared
  mapping in order rather than a literal copy.

Standard library only (`unittest`), matching every other test under
`layout/tests/`. Run directly, or via:

    npm run test:unit
    python3 -m unittest layout.tests.test_routed_record
"""

from __future__ import annotations

import argparse
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "layout" / "bin"))
sys.path.insert(0, str(REPO_ROOT / "scripts" / "ci"))

import bus_routing  # noqa: E402
import gen_bandgap_routed  # noqa: E402
import layout_common  # noqa: E402
import mos_flavour  # noqa: E402
import routed_record  # noqa: E402


def _minimal_reports() -> dict[str, dict[str, Any]]:
    """Minimal block-report payload satisfying `trim_tap_ladder()`."""
    ports = [
        {"name": bus_routing.trim_tap_port(leg, -k)}
        for k in range(layout_common.N_R2_TRIM_UNITS + 1)
        for leg in (0, 1)
    ]
    return {"res_trim": {"ports": ports}}


class TestRoutedRecordFlavourTable(unittest.TestCase):
    """The routed record's flavour table must come from `HVI_MOS_MODELS`."""

    HEADER = "| polarity | 5 V wrapper card | expected fingers | observed |"
    SEPARATOR = "| --- | --- | --- | --- |"

    def _render_flavour_table(self, flavour: dict[str, Any]) -> list[str]:
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            args = argparse.Namespace(
                record_id="unit-test-record",
                repo_root=REPO_ROOT,
            )
            with (
                mock.patch.object(
                    routed_record,
                    "git_repo_state",
                    return_value=("0" * 40, "main", False),
                ),
                mock.patch.object(
                    routed_record,
                    "klt_version",
                    return_value="0.8.0",
                ),
            ):
                result = routed_record.render_record(
                    args=args,
                    cell="bandgap_core_routed",
                    klt="klt-not-required",
                    out_dir=out_dir,
                    compose={"bbox_um": {"x0": 0.0, "y0": 0.0, "x1": 100.0, "y1": 100.0}},
                    drc={"status": "clean", "violation_count": 0},
                    met2_drc={"status": "clean", "violation_count": 0},
                    extract={"device_count": 0, "device_counts": {}, "pin_count": 0},
                    lvs={"status": "match", "mismatch_count": 0},
                    lvs_combined={"status": "match", "combine_devices": True, "mismatch_count": 0},
                    lvs_plain={"status": "match", "combine_devices": False, "mismatch_count": 0},
                    inner_compose={"pins": []},
                    met1_routes=[],
                    met1_conflicts=[],
                    met1_components={},
                    met1_split_routed={},
                    merged_pin_names=[],
                    reports=_minimal_reports(),
                    bus_summary={},
                    flavour=flavour,
                    blocks=gen_bandgap_routed.BLOCKS,
                )
            self.assertEqual((out_dir / "record.md").read_text(), result.text)

        lines = result.text.splitlines()
        start = lines.index(self.HEADER)
        table: list[str] = []
        for line in lines[start:]:
            if not line.startswith("|"):
                break
            table.append(line)
        return table

    def test_default_mapping_renders_expected_header_and_rows(self) -> None:
        table = self._render_flavour_table(
            {
                "clean": True,
                "expected": {"nfet": 19, "pfet": 53},
                "observed": {"nfet": 19, "pfet": 53},
                "unexpected_mos_models": {},
            }
        )
        self.assertEqual(
            table,
            [
                self.HEADER,
                self.SEPARATOR,
                "| nfet | `sky130_fd_pr__nfet_g5v0d10v5` | 19 | 19 |",
                "| pfet | `sky130_fd_pr__pfet_g5v0d10v5` | 53 | 53 |",
            ],
        )

        missing_obs_table = self._render_flavour_table(
            {
                "clean": False,
                "expected": {"nfet": 19, "pfet": 53},
                "observed": {"nfet": 19},
                "unexpected_mos_models": {},
            }
        )
        self.assertEqual(
            missing_obs_table,
            [
                self.HEADER,
                self.SEPARATOR,
                "| nfet | `sky130_fd_pr__nfet_g5v0d10v5` | 19 | 19 |",
                "| pfet | `sky130_fd_pr__pfet_g5v0d10v5` | 53 | 0 |",
            ],
        )

    def test_flavour_table_reads_model_names_from_hvi_mos_models(self) -> None:
        with mock.patch.dict(
            mos_flavour.HVI_MOS_MODELS,
            {
                "nfet": "standin_nfet_wrapper",
                "pfet": "standin_pfet_wrapper",
            },
            clear=True,
        ):
            table = self._render_flavour_table(
                {
                    "clean": False,
                    "expected": {"nfet": 19, "pfet": 53},
                    "observed": {"nfet": 17},
                    "unexpected_mos_models": {},
                }
            )
        self.assertEqual(
            table,
            [
                self.HEADER,
                self.SEPARATOR,
                "| nfet | `standin_nfet_wrapper` | 19 | 17 |",
                "| pfet | `standin_pfet_wrapper` | 53 | 0 |",
            ],
        )

    def test_flavour_table_emits_rows_in_mapping_order(self) -> None:
        with mock.patch.dict(
            mos_flavour.HVI_MOS_MODELS,
            {
                "pfet": "standin_pfet_first",
                "nfet": "standin_nfet_second",
                "hv_extra": "standin_extra_third",
            },
            clear=True,
        ):
            table = self._render_flavour_table(
                {
                    "clean": False,
                    "expected": {"pfet": 53, "nfet": 19, "hv_extra": 4},
                    "observed": {"pfet": 53, "hv_extra": 2},
                    "unexpected_mos_models": {},
                }
            )
        self.assertEqual(
            table,
            [
                self.HEADER,
                self.SEPARATOR,
                "| pfet | `standin_pfet_first` | 53 | 53 |",
                "| nfet | `standin_nfet_second` | 19 | 0 |",
                "| hv_extra | `standin_extra_third` | 4 | 2 |",
            ],
        )


if __name__ == "__main__":
    unittest.main()
