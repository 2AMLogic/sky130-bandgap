#!/usr/bin/env python3
"""Offline unit coverage for the shared `klt` wrappers issue #804 deduped.

Until #804 the routed flow hand-rolled the same three blocks in up to three
places each: the synthetic `schema_version: 1` `generator_report` envelope
plus its `klt draw` call (`met1_bus.Met1Bus.emit`,
`hv_legality.build_hv_fixup_overlay`, `gen_bandgap_routed.main()` step 4),
the layout-venv `klayout.db` shell-out (`routed_gates.run_met2_drc` and
`hv_legality.run_supply_erc`) and the explicit `klt gen-compose` request
(`gen_bandgap_routed.compose_inner` and step 5's outer guard-ring pass).
Each copy agreed with the others by inspection only. They are now four
helpers -- `layout_common.write_synthetic_gen_report()`,
`klt_draw_overlay()` and `run_venv_script()` (moved to `layout_common` by
issue #860), and `gen_bandgap_routed.run_explicit_compose()` -- and this
file pins each one's
contract directly, with the external processes stubbed: no `klt` install, no
PDK, no `klayout.db`.

What is contract-worthy, and therefore pinned here byte-for-byte:

* every file name the flow stages or commits (`<cell>.draw.json`,
  `<cell>.draw.report.json`, `<cell>.gen.json`, `<cell>.summary.json`,
  `compose[.inner].request.json`, `compose[.inner].json`, `met2-drc.json`,
  `nwell-boxes.json`) -- the committed records and `klt gen-compose`'s own
  request contract name them;
* every JSON key, value **and key order** -- `json.dumps(indent=2)` writes
  insertion order, so a reordered envelope is a different file;
* the exact argv handed `klt` and the venv interpreter, and the exit codes
  each wrapper tolerates (`klt gen-compose`'s and `met2_drc.py`'s 3 are
  recorded results, not crashes);
* the overlay report's **zero-area** bbox, the one thing that keeps
  `gen-compose`'s router from treating the whole floorplan as an obstacle;
* the hooks the existing tests patch: `klt_draw_overlay` runs `klt` through
  `layout_common.run_klt_json`, `run_explicit_compose` through
  `gen_bandgap_routed.run_klt_json`.

Standard library only (`unittest`), matching every other test under
`layout/tests/`. Run directly, or via:

    npm run test:unit
    python3 -m unittest discover --start-directory layout/tests
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "layout" / "bin"))

import erc_supply_record  # noqa: E402  -- local leaf module, for the gate's TIES
import gen_bandgap_routed  # noqa: E402  -- resolved from layout/bin, above
import hv_legality  # noqa: E402
import layout_common  # noqa: E402
import met1_bus  # noqa: E402
import routed_gates  # noqa: E402

sys.path.insert(0, str(REPO_ROOT / "scripts" / "ci"))
from content_hash import sha256_file_tagged  # noqa: E402  -- repo-owned helper

PDK_INFO = {"name": "sky130A", "variant": "sky130A", "version": "open_pdks c6d73a35"}
#: The envelope's own keys, in the order every synthetic report writes them;
#: a caller's `extra` keys follow.
ENVELOPE_KEYS = [
    "schema_version",
    "generator",
    "cell_name",
    "gds_path",
    "pdk",
    "bbox_um",
    "device_count",
    "ports",
    "drc_hints",
    "warnings",
]


def _read(path: Path):
    return json.loads(path.read_text())


class _KltStub:
    """Stands in for `run_klt_json`: records each call, answers from `answers`."""

    def __init__(self, answers: dict[str, dict] | None = None) -> None:
        self.answers = answers or {}
        self.calls: list[dict] = []

    def __call__(self, klt, *args, allow_exit=(0,)):
        self.calls.append({"klt": klt, "args": list(args), "allow_exit": list(allow_exit)})
        return self.answers[args[0]]


class _ProcessStub:
    """Stands in for `subprocess.run` for the venv scripts and `klt erc`.

    Records every argv. A venv-script argv (it carries `-o`) gets `payload`
    written to that path when the exit code still produced one (0, or 3 for
    a "ran, found violations" script); a `klt erc` argv gets `erc_payload`
    -- or `erc_negative_payload` for the swapped-net control -- on stdout,
    which is where `klt ... --format json` reports.
    """

    def __init__(
        self,
        *,
        returncode=0,
        stderr="",
        payload=None,
        erc_payload=None,
        erc_negative_payload=None,
        script_stdout="",
    ):
        self.returncode = returncode
        self.stderr = stderr
        self.payload = payload
        self.erc_payload = erc_payload
        self.erc_negative_payload = erc_negative_payload or erc_payload
        self.script_stdout = script_stdout
        self.argvs: list[list[str]] = []
        self.kwargs: list[dict] = []

    def __call__(self, argv, **kwargs):
        argv = [str(a) for a in argv]
        self.argvs.append(argv)
        self.kwargs.append(kwargs)
        stdout = self.script_stdout
        if "-o" in argv:
            if self.payload is not None and self.returncode in (0, 3):
                Path(argv[argv.index("-o") + 1]).write_text(json.dumps(self.payload) + "\n")
        else:
            payload = self.erc_payload
            if any("negative-control" in arg for arg in argv):
                payload = self.erc_negative_payload
            stdout = json.dumps(payload)
        return subprocess.CompletedProcess(argv, self.returncode, stdout, self.stderr)


# ---------------------------------------------------------------------------
# layout_common.write_synthetic_gen_report()
# ---------------------------------------------------------------------------
class TestWriteSyntheticGenReport(unittest.TestCase):
    """The hand-written `generator_report` envelope, shared by the two drawn
    overlays and the routed inner cell.
    """

    def _write(self, out_dir: Path, **overrides):
        params = {
            "generator": "draw",
            "cell_name": "probe_cell",
            "gds_path": "/abs/probe_cell.gds",
            "pdk": PDK_INFO,
        }
        params.update(overrides)
        return layout_common.write_synthetic_gen_report(out_dir, **params)

    def test_envelope_defaults_to_the_zero_area_bbox_and_no_notes(self) -> None:
        """With nothing but the identity fields the report is the bare
        envelope: the degenerate bbox (an overlay must not veto routes), no
        devices, no ports, empty `drc_hints.notes` -- and the written file
        is `<cell>.gen.json`, parsed back equal to the return value."""
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            report = self._write(out_dir)
            path = out_dir / "probe_cell.gen.json"
            self.assertTrue(path.is_file())
            self.assertEqual(_read(path), report)
        self.assertEqual(
            report,
            {
                "schema_version": 1,
                "generator": "draw",
                "cell_name": "probe_cell",
                "gds_path": "/abs/probe_cell.gds",
                "pdk": PDK_INFO,
                "bbox_um": {"x0": 0.0, "y0": 0.0, "x1": 0.0, "y1": 0.0},
                "device_count": 0,
                "ports": [],
                "drc_hints": {
                    "min_spacing_um": None,
                    "matched_group_id": None,
                    "snapped_to_grid": False,
                    "notes": [],
                },
                "warnings": [],
            },
        )
        self.assertEqual(list(report), ENVELOPE_KEYS)

    def test_extra_keys_follow_the_envelope_in_caller_order(self) -> None:
        """`json.dumps(indent=2)` writes insertion order, so the bus overlay's
        six counters and the HV overlay's `shape_count`/`blocks` must land
        after `warnings` and in the order the caller listed them -- the order
        the committed `.gen.json` records carry."""
        with tempfile.TemporaryDirectory() as tmp:
            report = self._write(
                Path(tmp),
                notes=("one", "two"),
                extra={"z_last": 1, "a_first": 2, "m_middle": 3},
            )
        self.assertEqual(list(report), ENVELOPE_KEYS + ["z_last", "a_first", "m_middle"])
        self.assertEqual(report["drc_hints"]["notes"], ["one", "two"])

    def test_the_zero_bbox_default_is_a_fresh_copy_per_report(self) -> None:
        """`bbox_um` defaults to `ZERO_BBOX_UM`, but by value: a caller
        editing its returned report must not drag every later overlay's bbox
        along with it."""
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            first = self._write(out_dir, cell_name="a")
            first["bbox_um"]["x1"] = 99.0
            second = self._write(out_dir, cell_name="b")
        self.assertEqual(second["bbox_um"], layout_common.ZERO_BBOX_UM)
        self.assertEqual(layout_common.ZERO_BBOX_UM["x1"], 0.0)

    def test_a_real_bbox_and_verbatim_gds_path_record_the_inner_cell(self) -> None:
        """The one caller with a real bbox: `main()` step 4 declares the
        routed inner cell for the outer guard-ring pass, which sizes the ring
        against that bbox. The path is recorded exactly as `gen-compose`
        reported it -- no re-resolution -- and `generator` names the composer."""
        compose = {
            "cell_name": "bandgap_core_routed_inner",
            "gds_path": "/abs/rel/../bandgap_core_routed_inner.gds",
            "pdk": PDK_INFO,
            "bbox_um": {"x0": 0.0, "y0": 0.0, "x1": 292.1, "y1": 205.44},
        }
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            report = layout_common.write_synthetic_gen_report(
                out_dir,
                generator="gen-compose",
                cell_name=compose["cell_name"],
                gds_path=compose["gds_path"],
                pdk=compose["pdk"],
                bbox_um=compose["bbox_um"],
            )
            written = _read(out_dir / "bandgap_core_routed_inner.gen.json")
        self.assertEqual(written, report)
        self.assertEqual(report["generator"], "gen-compose")
        self.assertEqual(report["bbox_um"], compose["bbox_um"])
        self.assertEqual(report["gds_path"], compose["gds_path"])
        self.assertEqual(report["ports"], [])


# ---------------------------------------------------------------------------
# layout_common.klt_draw_overlay()
# ---------------------------------------------------------------------------
class TestKltDrawOverlay(unittest.TestCase):
    """The `klt draw` wrapper both overlays go through."""

    SHAPES = [
        {"layer": [68, 20], "rect_um": [0.0, 0.0, 5.0, 0.17]},
        {"layer": [67, 44], "rect_um": [1.0, -0.065, 1.17, 0.105]},
    ]
    LABELS = [{"layer": [68, 5], "text": "VDD", "at_um": [2.5, 0.085]}]

    def _draw(self, out_dir: Path, stub: _KltStub, **overrides):
        params = {
            "cell_name": "probe_overlay",
            "pdk": PDK_INFO,
            "shapes": self.SHAPES,
            "labels": self.LABELS,
            "note": "probe note",
        }
        params.update(overrides)
        with mock.patch.object(layout_common, "run_klt_json", stub):
            return layout_common.klt_draw_overlay("klt-bin", out_dir, **params)

    def test_params_file_klt_invocation_and_report(self) -> None:
        """Writes `<cell>.draw.json` as `{"shapes", "labels"}`, hands `klt
        draw` exactly that file plus `--cell-name` and `-o <cell>.gds` with
        only exit 0 accepted, and declares the zero-area report with the
        resolved GDS path, the note under `drc_hints.notes`, and any `extra`
        keys after the envelope."""
        stub = _KltStub({"draw": {"schema": "stub.draw/1", "cell_name": "probe_overlay"}})
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            report = self._draw(out_dir, stub, extra={"shape_count": 2})
            self.assertEqual(
                _read(out_dir / "probe_overlay.draw.json"),
                {"shapes": self.SHAPES, "labels": self.LABELS},
            )
            self.assertFalse((out_dir / "probe_overlay.draw.report.json").exists())
            self.assertEqual(_read(out_dir / "probe_overlay.gen.json"), report)
            gds = out_dir / "probe_overlay.gds"
        self.assertEqual(
            stub.calls,
            [
                {
                    "klt": "klt-bin",
                    "args": [
                        "draw",
                        "--params",
                        str(out_dir / "probe_overlay.draw.json"),
                        "--cell-name",
                        "probe_overlay",
                        "-o",
                        str(gds),
                    ],
                    "allow_exit": [0],
                }
            ],
        )
        self.assertEqual(report["generator"], "draw")
        self.assertEqual(report["gds_path"], str(gds.resolve()))
        self.assertEqual(report["pdk"], PDK_INFO)
        self.assertEqual(report["bbox_um"], {"x0": 0.0, "y0": 0.0, "x1": 0.0, "y1": 0.0})
        self.assertEqual(report["drc_hints"]["notes"], ["probe note"])
        self.assertEqual(report["shape_count"], 2)
        self.assertEqual(list(report), ENVELOPE_KEYS + ["shape_count"])

    def test_save_draw_report_persists_the_draw_response(self) -> None:
        """The bus overlay is the one caller that keeps `klt draw`'s own
        response (`<cell>.draw.report.json`, a committed record); the HV
        overlay is not, and the default stays off."""
        response = {"schema": "stub.draw/1", "cell_name": "probe_overlay", "shapes": 2}
        stub = _KltStub({"draw": response})
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            self._draw(out_dir, stub, save_draw_report=True)
            self.assertEqual(_read(out_dir / "probe_overlay.draw.report.json"), response)
            self.assertEqual(len(stub.calls), 1)

    def test_bus_emit_keeps_its_draw_report_and_counters(self) -> None:
        """`met1_bus.Met1Bus.emit()` delegates here with `save_draw_report`
        on and its six plane counters as `extra`; each counter must still
        read its own accumulator (the two-plane split is issue #93)."""
        bus = met1_bus.Met1Bus()
        bus.net("VSS").hseg(0.0, 5.0, 0.0)
        bus.via(0.0, 0.0)
        bus.net("VDD").hseg(0.0, 5.0, 2.0)
        bus.label("VDD", 2.5, 2.0)
        bus.net("TAIL").vseg(1.0, 0.0, 3.0)
        bus.via1(1.0, 3.0)
        bus.hseg2(1.0, 4.0, 3.0)
        stub = _KltStub({"draw": {"schema": "stub.draw/1"}})
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            with mock.patch.object(layout_common, "run_klt_json", stub):
                report = bus.emit("klt-bin", out_dir, "bandgap_core_bus", PDK_INFO, "note")
            self.assertEqual(
                _read(out_dir / "bandgap_core_bus.draw.json"),
                {"shapes": bus.shapes, "labels": bus.labels},
            )
            self.assertTrue((out_dir / "bandgap_core_bus.draw.report.json").is_file())
            self.assertEqual(_read(out_dir / "bandgap_core_bus.gen.json"), report)
        self.assertEqual(
            list(report),
            ENVELOPE_KEYS
            + [
                "met1_via_count",
                "met1_wire_count",
                "met1_label_count",
                "via1_count",
                "met2_rect_count",
                "met2_wire_count",
            ],
        )
        self.assertEqual(report["met1_via_count"], bus.via_count)
        self.assertEqual(report["met1_wire_count"], bus.wire_count)
        self.assertEqual(report["met1_label_count"], len(bus.labels))
        self.assertEqual(report["via1_count"], bus.via1_count)
        self.assertEqual(report["met2_rect_count"], len(bus.met2_rects))
        self.assertEqual(report["met2_wire_count"], bus.met2_wire_count)
        self.assertEqual(report["met1_via_count"], 1)
        self.assertEqual(report["met1_label_count"], 1)
        self.assertEqual(report["via1_count"], 1)
        self.assertEqual(report["met2_wire_count"], 1)
        self.assertEqual(report["bbox_um"], {"x0": 0.0, "y0": 0.0, "x1": 0.0, "y1": 0.0})
        self.assertEqual(stub.calls[0]["args"][:2], ["draw", "--params"])

    def test_hv_fixup_delegate_writes_no_draw_report(self) -> None:
        """`hv_legality.build_hv_fixup_overlay()` delegates with
        `save_draw_report` off: the three files it stages are the params,
        the report (`shape_count` + the per-block `blocks` summary as
        `extra`) and `<cell>.summary.json`; the `klt draw` call resolves
        through `layout_common.run_klt_json`."""
        blocks = [
            {"id": "amp_pmirr", "generator": "mos_array", "row": 0,
             "params": {"flavor": "pfet", "voltage_flavor": "hvi"}},
            {"id": "amp_nmirr", "generator": "mos_array", "row": 0,
             "params": {"flavor": "nfet", "voltage_flavor": "hvi"}},
            {"id": "res_r1", "generator": "res_array", "row": 1, "params": {}},
        ]
        reports = {
            b["id"]: {
                "bbox_um": {"x0": 0.37, "y0": 0.21, "x1": 12.34, "y1": 9.87},
                "ports": [
                    {"name": f"{b['id']}_G", "x_um": 1.23, "y_um": 4.56},
                    {"name": f"{b['id']}_D", "x_um": 7.89, "y_um": 0.21},
                ],
            }
            for b in blocks
        }
        origins = {"amp_pmirr": {"x": 3.3, "y": 40.1}, "amp_nmirr": {"x": 15.7, "y": 40.1},
                   "res_r1": {"x": 20.0, "y": 0.0}}
        stub = _KltStub({"draw": {"schema": "stub.draw/1"}})
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            with mock.patch.object(layout_common, "run_klt_json", stub):
                report = hv_legality.build_hv_fixup_overlay(
                    "klt-bin", out_dir, PDK_INFO, reports, origins, blocks
                )
            cell = "bandgap_core_hv_fixup"
            params = _read(out_dir / f"{cell}.draw.json")
            summary = _read(out_dir / f"{cell}.summary.json")
            self.assertFalse((out_dir / f"{cell}.draw.report.json").exists())
            self.assertEqual(_read(out_dir / f"{cell}.gen.json"), report)
        self.assertEqual(params["labels"], [])
        self.assertEqual(report["shape_count"], len(params["shapes"]))
        self.assertEqual(report["blocks"], summary)
        self.assertEqual([entry["block"] for entry in summary], ["amp_pmirr", "amp_nmirr"])
        self.assertEqual(report["drc_hints"]["notes"], ["thick-oxide legality overlay (issue #620)"])
        self.assertEqual(report["bbox_um"], {"x0": 0.0, "y0": 0.0, "x1": 0.0, "y1": 0.0})
        self.assertEqual(list(report), ENVELOPE_KEYS + ["shape_count", "blocks"])
        self.assertEqual(len(stub.calls), 1)
        self.assertEqual(
            stub.calls[0]["args"],
            [
                "draw", "--params", str(out_dir / f"{cell}.draw.json"),
                "--cell-name", cell, "-o", str(out_dir / f"{cell}.gds"),
            ],
        )


# ---------------------------------------------------------------------------
# layout_common.run_venv_script()
# ---------------------------------------------------------------------------
class TestRunVenvScript(unittest.TestCase):
    """The layout-venv `klayout.db` shell-out behind
    `routed_gates.run_met2_drc()` and `hv_legality.run_supply_erc()`.
    """

    PAYLOAD = {"schema": "stub/1", "shapes": [{"bbox_um": [0, 0, 1, 1]}]}

    def _run(self, klt: str, out_dir: Path, stub: _ProcessStub, **overrides):
        params = {"out_path": out_dir / "probe.json"}
        params.update(overrides)
        with mock.patch.object(subprocess, "run", stub):
            return layout_common.run_venv_script(klt, "gds_layer_boxes.py", "in.gds", "--layer", "64", **params)

    def test_runs_the_script_from_the_klt_venv_interpreter(self) -> None:
        """The interpreter is the `python` next to the `--klt` executable
        (where `setup-venv.sh` puts both), the script is this module's own
        sibling by absolute path, the positional args follow in order and
        `-o <out_path>` closes the argv; the parsed output file is the
        return value."""
        stub = _ProcessStub(payload=self.PAYLOAD)
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            venv = out_dir / "venv" / "bin"
            venv.mkdir(parents=True)
            (venv / "klt").write_text("#!/bin/sh\n")
            (venv / "python").write_text("#!/bin/sh\n")
            result = self._run(str(venv / "klt"), out_dir, stub)
            self.assertEqual(_read(out_dir / "probe.json"), self.PAYLOAD)
        self.assertEqual(result, self.PAYLOAD)
        self.assertEqual(stub.argvs, [[
            str(venv / "python"),
            str(REPO_ROOT / "layout" / "bin" / "gds_layer_boxes.py"),
            "in.gds", "--layer", "64", "-o", str(out_dir / "probe.json"),
        ]])
        self.assertEqual(len(stub.kwargs), 1)
        self.assertIs(stub.kwargs[0]["check"], False)
        self.assertTrue(stub.kwargs[0]["capture_output"])
        self.assertIs(stub.kwargs[0]["text"], True)

    def test_falls_back_to_the_running_interpreter_without_a_venv(self) -> None:
        """A `klt` on `PATH` with no sibling `python` must not crash the
        lookup: the interpreter running the flow is used instead."""
        stub = _ProcessStub(payload=self.PAYLOAD)
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            (out_dir / "klt").write_text("#!/bin/sh\n")  # a klt without a python beside it
            self._run(str(out_dir / "klt"), out_dir, stub)
        self.assertEqual(stub.argvs[0][0], sys.executable)

    def test_allow_exit_enforced_with_runtime_error_naming_script_and_exit(self) -> None:
        """Only the listed exit codes pass. Anything else raises
        `RuntimeError` carrying the script name, the exit code and the
        script's stderr -- and the output file is never consulted."""
        stub = _ProcessStub(returncode=1, stderr="Traceback: boom", payload=self.PAYLOAD)
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            with self.assertRaises(RuntimeError) as caught:
                self._run("klt", out_dir, stub)
            self.assertFalse((out_dir / "probe.json").exists())
        self.assertEqual(
            str(caught.exception),
            "gds_layer_boxes.py failed (1):\nTraceback: boom",
        )

    def test_listed_exit_code_passes_and_unlisted_one_raises(self) -> None:
        """`allow_exit=(0, 3)` admits 3 -- `met2_drc.py`'s "ran, found
        violations" still wrote its report -- while the default `(0,)`
        rejects the same code."""
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            self.assertEqual(self._run("klt", out_dir, _ProcessStub(returncode=3, payload=self.PAYLOAD), allow_exit=(0, 3)), self.PAYLOAD)
            (out_dir / "probe.json").unlink()
            with self.assertRaises(RuntimeError) as caught:
                self._run("klt", out_dir, _ProcessStub(returncode=3, payload=self.PAYLOAD))
        self.assertEqual(str(caught.exception), "gds_layer_boxes.py failed (3):\n")

    def test_output_is_parsed_from_the_file_not_stdout(self) -> None:
        """The return value is the `-o` file's JSON; whatever the script
        printed to stdout is not consulted."""
        stub = _ProcessStub(payload=self.PAYLOAD, script_stdout=json.dumps({"not": "the report"}))
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(self._run("klt", Path(tmp), stub), self.PAYLOAD)

    def test_met2_drc_runner_passes_gds_top_and_tolerates_exit_3(self) -> None:
        """`run_met2_drc()` is the `(0, 3)` caller: `<gds> --top <top>` in
        that order, `met2-drc.json` in `out_dir`, exit 3 returned as a
        result and exit 1 raised as `met2_drc.py failed (1)`."""
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            gds = out_dir / "bandgap_core_routed.gds"
            gds.write_bytes(b"GDS")
            found = {"status": "violations", "violations": [1]}
            stub3 = _ProcessStub(returncode=3, payload=found)
            with mock.patch.object(subprocess, "run", stub3):
                self.assertEqual(
                    routed_gates.run_met2_drc("klt", gds, "bandgap_core_routed", out_dir),
                    found,
                )
            self.assertEqual(_read(out_dir / "met2-drc.json"), found)
            stub1 = _ProcessStub(returncode=1, stderr="klayout.db: no")
            with mock.patch.object(subprocess, "run", stub1):
                with self.assertRaises(RuntimeError) as caught:
                    routed_gates.run_met2_drc("klt", gds, "bandgap_core_routed", out_dir)
            argv = stub3.argvs[0]
        self.assertEqual(argv, [
            sys.executable,
            str(REPO_ROOT / "layout" / "bin" / "met2_drc.py"),
            str(gds), "--top", "bandgap_core_routed", "-o", str(out_dir / "met2-drc.json"),
        ])
        self.assertEqual(str(caught.exception), "met2_drc.py failed (1):\nklayout.db: no")

    def test_supply_erc_runner_reads_well_boxes_from_the_venv_script(self) -> None:
        """`run_supply_erc()` is the strict caller: the boxes come from
        `gds_layer_boxes.py` on layer 64/20 via the shared shell-out (exit 0
        only), are classified per block centre, and the two re-derived specs
        plus the verdict land in `out_dir` as before."""
        blocks = [
            {"id": "amp_pmirr", "generator": "mos_array", "row": 0,
             "params": {"flavor": "pfet", "voltage_flavor": "hvi"}},
            {"id": "pnp_ptat", "generator": "bjt_array", "row": 1, "params": {}},
        ]
        reports = {
            "amp_pmirr": {"bbox_um": {"x0": 0.0, "y0": 0.0, "x1": 10.0, "y1": 10.0}},
            "pnp_ptat": {"bbox_um": {"x0": 0.0, "y0": 0.0, "x1": 6.0, "y1": 4.0}},
        }
        origins = {"amp_pmirr": {"x": 0.0, "y": 40.0}, "pnp_ptat": {"x": 20.0, "y": 0.0}}
        boxes = [
            {"bbox_um": [-1.0, 39.0, 11.0, 51.0]},   # contains amp_pmirr's centre (5, 45)
            {"bbox_um": [19.0, -1.0, 27.0, 5.0]},    # contains pnp_ptat's centre (23, 2)
        ]
        # `klt erc` answers that satisfy erc_supply_record's own gates: the
        # GDS hash the supply report must declare, both supplies and both
        # ties recorded as checked, and -- for the swapped-net control -- one
        # `erc.missing_tie` finding per well shape.
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            gds = out_dir / "bandgap_core_routed.gds"
            gds.write_bytes(b"GDS")
            erc_payload = {
                "erc_status": "pass",
                "erc_finding_count": 0,
                "provenance": {"input": {"content_hash": sha256_file_tagged(gds)}},
                "erc_coverage": {
                    "checked": [f'erc.net_connectivity:["{n}"]' for n in erc_supply_record.SUPPLIES]
                    + [f'erc.missing_tie:["{t}"]' for t in erc_supply_record.TIES],
                    "skipped": [],
                },
                "erc_findings": [],
            }
            negative_payload = {
                "erc_status": "fail",
                "erc_finding_count": len(boxes),
                "erc_findings": [
                    {"rule": "erc.missing_tie", "description": f"well {i}"} for i in range(len(boxes))
                ],
            }
            stub = _ProcessStub(
                payload={"schema_version": 1, "shapes": boxes},
                erc_payload=erc_payload,
                erc_negative_payload=negative_payload,
            )
            with mock.patch.object(subprocess, "run", stub):
                verdict = hv_legality.run_supply_erc(
                    "klt", str(gds), out_dir, REPO_ROOT, reports, origins, blocks
                )
                self.assertTrue((out_dir / "nwell-boxes.json").is_file())
                self.assertTrue((out_dir / "erc-supply-spec.this-gds.json").is_file())
                self.assertTrue(
                    (out_dir / "erc-nwell-tie-spec.negative-control.this-gds.json").is_file()
                )
                self.assertEqual(_read(out_dir / "erc-verdict.json"), verdict)
                self.assertEqual(_read(out_dir / "erc.json"), erc_payload)
                self.assertEqual(_read(out_dir / "erc.negative-control.json"), negative_payload)
                rederived = _read(out_dir / "erc-supply-spec.this-gds.json")
                self.assertEqual(
                    [tie["well_requires_boxes"] for tie in rederived["ties"]],
                    [[boxes[0]["bbox_um"]], [boxes[1]["bbox_um"]]],
                )
            script_argv = stub.argvs[0]
        self.assertEqual(script_argv, [
            sys.executable,
            str(REPO_ROOT / "layout" / "bin" / "gds_layer_boxes.py"),
            str(gds), "--layer", "64", "--datatype", "20", "-o", str(out_dir / "nwell-boxes.json"),
        ])
        self.assertEqual([argv[1] for argv in stub.argvs[1:]], ["erc", "erc"])
        self.assertEqual(verdict["well_boxes"], {"VDD": [boxes[0]["bbox_um"]], "VSS": [boxes[1]["bbox_um"]]})
        self.assertEqual(verdict["well_box_count"], {"VDD": 1, "VSS": 1})
        self.assertTrue(verdict["clean"], verdict)

    def test_supply_erc_runner_fails_closed_on_a_boxes_script_error(self) -> None:
        """A failing boxes script is a hard error before any spec is
        re-derived or any `klt erc` runs -- the tie boxes must describe this
        GDS or nothing is claimed."""
        stub = _ProcessStub(returncode=2, stderr="klayout.db: cannot read")
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            gds = out_dir / "bandgap_core_routed.gds"
            gds.write_bytes(b"GDS")
            with mock.patch.object(subprocess, "run", stub):
                with self.assertRaises(RuntimeError) as caught:
                    hv_legality.run_supply_erc("klt", str(gds), out_dir, REPO_ROOT, {}, {}, [])
            self.assertEqual(sorted(p.name for p in out_dir.iterdir()), [gds.name])
        self.assertEqual(len(stub.argvs), 1)
        self.assertEqual(str(caught.exception), "gds_layer_boxes.py failed (2):\nklayout.db: cannot read")


# ---------------------------------------------------------------------------
# gen_bandgap_routed.run_explicit_compose()
# ---------------------------------------------------------------------------
class TestRunExplicitCompose(unittest.TestCase):
    """The explicit-placement `klt gen-compose` request both compose passes
    serialize through one runner.
    """

    INNER = "bandgap_core_routed_inner"
    RING = "guard_ring_outer"
    ORIGINS = {INNER: {"x": 0.0, "y": 0.0}, RING: {"x": -10.0, "y": -10.5}}
    RESPONSE = {
        "schema": "stub.compose/1",
        "cell_name": "bandgap_core_routed",
        "gds_path": "/abs/bandgap_core_routed.gds",
        "pdk": PDK_INFO,
        "bbox_um": {"x0": 0.0, "y0": 0.0, "x1": 292.1, "y1": 205.44},
        "unrouted_nets": [],
    }

    def _compose(self, out_dir: Path, stub: _KltStub, **overrides):
        params = {
            "cell_name": "bandgap_core_routed",
            "block_ids": [self.INNER, self.RING],
            "origins": self.ORIGINS,
        }
        params.update(overrides)
        with mock.patch.object(gen_bandgap_routed, "run_klt_json", stub):
            return gen_bandgap_routed.run_explicit_compose(
                "klt-bin", out_dir, "sky130A", **params
            )

    def test_outer_guard_ring_request_is_pinned(self) -> None:
        """Step 5's request, exactly as the committed `compose.request.json`
        records carry it: schema, pdk variant, one `generator_report` per
        block (resolved, `<id>.gen.json`), explicit placement with the order
        and origins verbatim, and `options` -- and no `connectivity`, `pins`
        or `routing`, which only the inner pass declares. The response is
        written back as `compose.json` and returned."""
        stub = _KltStub({"gen-compose": self.RESPONSE})
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            returned = self._compose(out_dir, stub)
            request_path = out_dir / "compose.request.json"
            self.assertEqual(
                _read(request_path),
                {
                    "schema": "klt.gen_compose.request/1",
                    "pdk": {"variant": "sky130A"},
                    "blocks": [
                        {
                            "id": self.INNER,
                            "generator_report": str((out_dir / f"{self.INNER}.gen.json").resolve()),
                        },
                        {
                            "id": self.RING,
                            "generator_report": str((out_dir / f"{self.RING}.gen.json").resolve()),
                        },
                    ],
                    "placement": {
                        "strategy": "explicit",
                        "order": [self.INNER, self.RING],
                        "origins_um": self.ORIGINS,
                    },
                    "options": {
                        "cell_name": "bandgap_core_routed",
                        "output": str((out_dir / "bandgap_core_routed.gds").resolve()),
                    },
                },
            )
            self.assertEqual(_read(out_dir / "compose.json"), self.RESPONSE)
            self.assertFalse((out_dir / "compose.inner.request.json").exists())
        self.assertEqual(returned, self.RESPONSE)
        self.assertEqual(
            stub.calls,
            [{
                "klt": "klt-bin",
                "args": ["gen-compose", str(request_path)],
                "allow_exit": [0, 3],
            }],
        )

    def test_guard_ring_is_sized_and_centered_from_both_reported_boxes(self) -> None:
        inner = {
            "cell_name": self.INNER,
            "gds_path": "/abs/inner.gds",
            "pdk": PDK_INFO,
            "bbox_um": {"x0": -13.0, "y0": 5.0, "x1": 37.0, "y1": 25.0},
        }
        ring = {"bbox_um": {"x0": -1.0, "y0": -3.0, "x1": 69.0, "y1": 37.0}}
        stub = _KltStub({"gen-compose": self.RESPONSE})
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            with (
                mock.patch.object(gen_bandgap_routed, "klt_gen", return_value=ring) as gen,
                mock.patch.object(gen_bandgap_routed, "run_klt_json", stub),
            ):
                result = gen_bandgap_routed._compose_outer_with_guard_ring(
                    "klt-bin", out_dir, "sky130A", "bandgap_core_routed", self.INNER, inner
                )
            self.assertEqual(_read(out_dir / f"{self.INNER}.gen.json")["bbox_um"], inner["bbox_um"])
            gen.assert_called_once_with(
                "klt-bin",
                "sky130A",
                out_dir,
                {
                    "id": self.RING,
                    "generator": "guard_ring",
                    "params": {
                        "inner_width_um": 66.0,
                        "inner_height_um": 36.0,
                        "ring_width_um": 2.0,
                        "contacts_per_side": 8,
                        "add_well": False,
                    },
                },
            )
            self.assertEqual(
                _read(out_dir / "compose.request.json")["placement"],
                {
                    "strategy": "explicit",
                    "order": [self.INNER, self.RING],
                    "origins_um": {
                        self.INNER: {"x": 0.0, "y": 0.0},
                        self.RING: {"x": -22.0, "y": -2.0},
                    },
                },
            )
            self.assertEqual(result, self.RESPONSE)

    def test_tag_names_the_two_record_files(self) -> None:
        """`tag=".inner"` is the inner pass: `compose.inner.request.json` and
        `compose.inner.json`, leaving the untagged pair for the ring pass."""
        stub = _KltStub({"gen-compose": self.RESPONSE})
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            self._compose(out_dir, stub, tag=".inner")
            self.assertTrue((out_dir / "compose.inner.request.json").is_file())
            self.assertEqual(_read(out_dir / "compose.inner.json"), self.RESPONSE)
            self.assertFalse((out_dir / "compose.request.json").exists())
            self.assertFalse((out_dir / "compose.json").exists())

    def test_extra_request_keys_sit_between_placement_and_options(self) -> None:
        """`extra_request` is inserted after `placement` and before
        `options`, in the caller's order -- the layout the committed
        `compose.inner.request.json` records have, and the only place the
        request contract has room for pass-specific keys."""
        stub = _KltStub({"gen-compose": self.RESPONSE})
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            self._compose(
                out_dir, stub, tag=".inner", extra_request={"zeta": 1, "alpha": 2}
            )
            request = _read(out_dir / "compose.inner.request.json")
        self.assertEqual(
            list(request),
            ["schema", "pdk", "blocks", "placement", "zeta", "alpha", "options"],
        )

    def test_inner_pass_delegate_carries_the_met1_routing_keys(self) -> None:
        """`compose_inner()` is the tagged caller, with the three keys that
        make the inner pass what it is -- empty `connectivity`/`pins`, met1
        `routing` at the flow's own width -- in the order the committed
        inner requests carry them."""
        stub = _KltStub({"gen-compose": self.RESPONSE})
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            with mock.patch.object(gen_bandgap_routed, "run_klt_json", stub):
                returned = gen_bandgap_routed.compose_inner(
                    "klt-bin", out_dir, "sky130A", "probe_inner", ["blk_a", "blk_b"],
                    {"blk_a": {"x": 1.5, "y": 2.5}, "blk_b": {"x": 0.0, "y": 40.0}},
                )
            request = _read(out_dir / "compose.inner.request.json")
            self.assertEqual(_read(out_dir / "compose.inner.json"), self.RESPONSE)
        self.assertEqual(returned, self.RESPONSE)
        self.assertEqual(
            list(request),
            ["schema", "pdk", "blocks", "placement", "connectivity", "pins", "routing", "options"],
        )
        self.assertEqual(request["connectivity"], [])
        self.assertEqual(request["pins"], [])
        self.assertEqual(
            request["routing"],
            {"layer_role": "metal", "width_um": gen_bandgap_routed.ROUTE_WIDTH_UM},
        )
        self.assertEqual(request["placement"]["order"], ["blk_a", "blk_b"])
        self.assertEqual(stub.calls[0]["allow_exit"], [0, 3])

    def test_klt_is_run_through_the_generator_namespace(self) -> None:
        """The hook the existing `TestInnerComposeRequest` patches:
        `run_explicit_compose` resolves `run_klt_json` from
        `gen_bandgap_routed`'s namespace, not `layout_common`'s -- a stub
        there that would fail the test proves it is never reached."""
        stub = _KltStub({"gen-compose": self.RESPONSE})

        def forbidden(*args, **kwargs):
            raise AssertionError("layout_common.run_klt_json was called")

        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(layout_common, "run_klt_json", forbidden):
                returned = self._compose(Path(tmp), stub)
        self.assertEqual(returned, self.RESPONSE)
        self.assertEqual(len(stub.calls), 1)


class TestLvsPair(unittest.TestCase):
    CELL = "bandgap_core_routed"

    def _run_pair(self, out_dir, *responses):
        reference = out_dir / "schematic.spice"
        reference.write_text("* reference netlist\n")
        requests = []
        answers = iter(responses)

        def run(klt, command, path, *, allow_exit):
            self.assertEqual((klt, command, allow_exit), ("klt-bin", "lvs", (0, 3)))
            requests.append(_read(Path(path)))
            answer = next(answers)
            if isinstance(answer, RuntimeError):
                raise answer
            return answer.copy()

        with mock.patch.object(gen_bandgap_routed, "run_klt_json", run):
            combined, plain = gen_bandgap_routed._run_lvs_pair(
                "klt-bin", out_dir, self.CELL, reference
            )
        self.assertEqual((out_dir / "reference.spice").read_bytes(), reference.read_bytes())
        self.assertEqual(_read(out_dir / "lvs.combined.request.json"), requests[-2])
        self.assertEqual(_read(out_dir / "lvs.combined.json"), combined)
        self.assertEqual(_read(out_dir / "lvs.request.json"), requests[-1])
        self.assertEqual(_read(out_dir / "lvs.json"), plain)
        for request in requests:
            self.assertEqual(
                request["reference"], {"netlist": "reference.spice", "top": "bandgap_core"}
            )
            self.assertEqual(request["hints"], {"same_nets": []})
        comparisons = [
            (
                req["layout"],
                req["options"]["combine_devices"],
                req["options"].get("compare_parameters"),
            )
            for req in requests
        ]
        return combined, plain, comparisons

    def test_completed_combined_comparison_goes_straight_to_plain(self) -> None:
        for status in ("match", "mismatch"):
            with self.subTest(status=status), tempfile.TemporaryDirectory() as tmp:
                combined, plain, comparisons = self._run_pair(
                    Path(tmp), {"status": status}, {"status": "mismatch"}
                )
                self.assertEqual(
                    comparisons,
                    [
                        (
                            {
                                "netlist": f"{self.CELL}.extract.spice",
                                "top": self.CELL,
                                "deck": "sky130",
                            },
                            True,
                            {"res_high_po": ["L", "W"]},
                        ),
                        (
                            {"file": f"{self.CELL}.gds", "deck": "sky130", "top": self.CELL},
                            False,
                            None,
                        ),
                    ],
                )
                self.assertEqual(combined, {"status": status, "combine_devices": True})
                self.assertEqual(plain, {"status": "mismatch", "combine_devices": False})

    def test_combined_error_retries_inline_then_runs_plain(self) -> None:
        for error in ({"status": "error"}, RuntimeError("klt aborted")):
            with self.subTest(error=error), tempfile.TemporaryDirectory() as tmp:
                combined, plain, comparisons = self._run_pair(
                    Path(tmp),
                    error,
                    RuntimeError("klt exited 1:\ninline failed"),
                    {"status": "match"},
                )
                inline = {"file": f"{self.CELL}.gds", "deck": "sky130", "top": self.CELL}
                scope = {"res_high_po": ["L", "W"]}
                self.assertEqual(
                    comparisons,
                    [
                        (
                            {
                                "netlist": f"{self.CELL}.extract.spice",
                                "top": self.CELL,
                                "deck": "sky130",
                            },
                            True,
                            scope,
                        ),
                        (inline, True, scope),
                        (inline, False, None),
                    ],
                )
                self.assertEqual(
                    combined,
                    {
                        "status": "error",
                        "mismatch_count": None,
                        "error": "inline failed",
                        "combine_devices": True,
                    },
                )
                self.assertEqual(plain, {"status": "match", "combine_devices": False})


if __name__ == "__main__":
    unittest.main()
