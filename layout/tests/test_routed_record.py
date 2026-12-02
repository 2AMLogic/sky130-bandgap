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

import gen_bandgap_routed  # noqa: E402
import layout_common  # noqa: E402
import mos_flavour  # noqa: E402
import routed_record  # noqa: E402


def _minimal_reports() -> dict[str, dict[str, Any]]:
    """Minimal block-report payload satisfying `trim_tap_ladder()`."""
    ports = [
        {"name": layout_common.trim_tap_port(leg, -k)}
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


GOLDEN_DIR = Path(__file__).resolve().parent / "golden"


def _render_full_record(variant: str) -> routed_record.RecordResult:
    """Render `record.md` for the 'full' (every optional section) or 'min' fixture."""
    full = variant == "full"
    hop = {"met2": True, "from": "A.p", "to": "B.q", "via1_drops": [[1.5, 2.5], [3, 4]], "points": [1, 2, 3]}
    routes = [
        {"net": "N1", "routed": True, "terminals": ["a.x", "b.y"], "schematic": "N1", "hops": [hop, {"from": "c", "to": "d"}]},
        {"net": "N2", "routed": not full, "terminals": ["a.z"], "schematic": "N2"},
    ] if full else []
    kw: dict[str, Any] = dict(  # noqa: C408
        cell="bandgap_core_routed", klt="k",
        compose={"bbox_um": {"x0": 0.0, "y0": 0.0, "x1": 100.0, "y1": 100.5 if full else 100.0}},
        drc={"status": "clean" if not full else "dirty", "violation_count": 2 if full else 0,
             "violations": [f"v{i}" for i in range(3)],
             "coverage": {"layers_in_stream_without_rules": ["68/44"] if full else []},
             "provenance": {"klayout_version": "0.29"}},
        met2_drc={"status": "clean", "violation_count": 0, "counts": {"via1_cuts": 3, "met2_polygons": 4}},
        extract={"device_count": 5, "device_counts": {"pnp": 1, "nfet": 2, "pfet": 1, "res_high_po": 3} if full else {}, "pin_count": 4 if full else 0, "dummy_devices_dropped": 7},
        lvs={"status": "match" if not full else "mismatch", "mismatch_count": 1,
             "counts": {"nets": {"layout": 1, "reference": 2, "matched": 1}, "devices": {"layout": 3, "reference": 3, "matched": 2}, "pins": {}},
             "mismatches": [{"category": "c", "severity": "error"}, {"category": "c", "severity": "error"}, {"category": "d", "severity": "warning"}]},
        lvs_combined={"status": "error" if full else "match", "combine_devices": True, "mismatch_count": 0, "error": "boom"},
        lvs_plain={"status": "match", "combine_devices": False, "mismatch_count": 0},
        inner_compose={"pins": [{"net": "VDD", "block": "b", "port": "p", "labelled": True}, {"net": "X", "block": "b", "port": "q"}] if full else []},
        met1_routes=routes,
        met1_conflicts=[1] if full else [],
        met1_components={"N1": 2, "N2": 1} if full else {},
        met1_split_routed={"N1": 2} if full else {},
        merged_pin_names=["A|B"] if full else [],
        reports=_minimal_reports(),
        bus_summary={"_components": {}, "res_r2": {"kind": "res_series", "legs": 2, "links": [1, 2]},
                     "amp": {"kind": "mos_comb", "nets": [{"net": "D", "pads": 4, "gate_contacts": 2, "spine_side": "left"}, {"net": "S", "pads": 2, "gate_contacts": 0, "spine_side": "right"}]},
                     "pnp": {"kind": "bjt", "nets": [{"net": "E", "pads": 8, "columns": 2}]}} if full else {},
        gds_digest="abc" if full else "",
        blocks=gen_bandgap_routed.BLOCKS,
    )
    if full:
        kw.update(
            flavour={"clean": True, "expected": {"nfet": 19, "pfet": 53}, "observed": {"nfet": 19, "pfet": 52}, "unexpected_mos_models": {"x": 1}},
            hv_drc={"clean": True, "status": "clean", "hv_violation_count": 0, "hv_categories_declared_count": 5, "non_hv_violation_count": 9,
                    "deck": {"source": "/p/a.drc", "source_sha256": "a"*64, "feol_copy_sha256": "b"*64},
                    "control": {"passed": True, "block": "nfet", "required_categories": ["hvi", "npc"]}, "hv_violations": {}},
            erc={"clean": False, "gds_sha256": "c"*64, "well_box_count": {"VDD": 3, "VSS": 2},
                 "supply": {"passed": True, "erc_status": "ok", "finding_count": 0, "exit": 0},
                 "negative_control": {"passed": False, "erc_status": "x", "finding_count": 1, "exit": 1, "reasons": ["r1", "r2"]}},
            amp_census={"clean": False},
        )
    with tempfile.TemporaryDirectory() as t, \
         mock.patch.object(routed_record, "git_repo_state", return_value=("0"*40, "main", full)), \
         mock.patch.object(routed_record, "klt_version", return_value="0.8.0"):
        r = routed_record.render_record(args=argparse.Namespace(record_id="rid", repo_root=REPO_ROOT), out_dir=Path(t), **kw)
        assert (Path(t)/"record.md").read_text() == r.text
    return r


class TestRenderRecordGolden(unittest.TestCase):
    """`record.md` is byte-identical to the committed goldens (issue #833).

    The goldens were captured from `render_record()` before it was split into
    per-section helpers. 'full' exercises every optional section (flavour,
    HV DRC, ERC, amp census, met2 hops, every bus kind, failure branches);
    'min' is the all-defaults path.
    """

    def _check(self, variant: str) -> None:
        golden = (GOLDEN_DIR / f"routed_record_{variant}.md").read_text()
        self.assertEqual(_render_full_record(variant).text, golden)

    def test_full_fixture_matches_golden(self) -> None:
        self._check("full")

    def test_minimal_fixture_matches_golden(self) -> None:
        self._check("min")


if __name__ == "__main__":
    unittest.main()
