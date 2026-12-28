#!/usr/bin/env python3
"""Parasitics-snapshot identity by extraction mode (issue #613).

A layout record now has more than one legitimate extraction: the historical
`klt extract --parasitics --pdk` star model, and the pinned wheel's
`klt pex --extract-only --resistance-graph --resistance-network`, which writes
each multi-terminal net's reduced terminal network in place of the star.
`resolve_parasitics_snapshot` keyed snapshots by layout record and PDK alone,
so a second extraction of the same GDS could never be reached by a bench.

These tests pin the extended identity -- layout record + PDK binding +
extractor mode at the pinned klt release -- against the three properties the
issue asks for: historical keys still resolve, graph mode selects the shared
qualified bytes, and a missing or mismatched graph-mode snapshot fails
explicitly instead of quietly falling back to the star.

No PDK, ngspice, `klt` or `uvx` is needed: every extraction is patched, and
the committed snapshots and pex records are read only.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
from unittest.mock import patch

SIM_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SIM_DIR / "bin"))
import post_layout_common as plc  # noqa: E402
import post_layout_runner as plr  # noqa: E402
import post_layout_spice as pls  # noqa: E402

REPO_ROOT = SIM_DIR.parent
RECORD_ID = "20261124-181030-d436ab4c"
PINNED_REV = json.loads((REPO_ROOT / "sim" / "pdk.json").read_text())["open_pdks_commit"]
COMMITTED_STAR = (
    SIM_DIR / "output-voltage-tc-post-layout" / "parasitics-snapshot" / f"{RECORD_ID}-pdk"
)
GRAPH_RECORD = SIM_DIR / "pex-native" / "records" / "20261211-resistance-network"
KLT_VERSION = "0.10.1"
GRAPH_KEY = f"{RECORD_ID}-pdk-klt{KLT_VERSION}-graph"

# A graph-mode snapshot summary in the shape run_klt_pex_resistance_network
# writes: the pex report verbatim plus the keys this repo adds.
SPICE_GRAPH = (
    ".SUBCKT bandgap_core_routed VOUT VA VB VBQ\n"
    "* device instance $1 r0 *1 1.0,1.0 nfet\n"
    "X$1 VSS D1 D2 VSS sky130_fd_pr__nfet_g5v0d10v5 L=20 W=8\n"
    "* device instance $98 r0 *1 2.0,2.0 res_high_po\n"
    "X$98 VOUT VA VSS sky130_fd_pr__res_high_po l=5 w=1\n"
    "R$1 VB__t1 VB__t2 12.5\n"
    "R$2 VB__t2 VB__t1 12.5\n"
    "C$1 VA VSS 1e-15\n"
    ".ENDS bandgap_core_routed\n"
)


def graph_report(
    klt_version: str = KLT_VERSION, *, vb_written="reduced", network=True, r_cut_ohm=None
):
    nets = [
        {"net": "\\$9", "network": {"written": "scalar", "resistor_count": None,
                                    "fallback_reason": None}},
        {"net": "VOUT", "network": {"written": "reduced", "resistor_count": 15,
                                    "fallback_reason": None}},
        {"net": "VA", "network": {"written": "reduced", "resistor_count": 136,
                                  "fallback_reason": None}},
        {"net": "VB", "network": {
            "written": vb_written, "resistor_count": 45 if vb_written == "reduced" else None,
            "fallback_reason": None if vb_written == "reduced" else "terminal_mismatch",
        }},
        {"net": "VBQ", "network": {"written": "reduced", "resistor_count": 36,
                                   "fallback_reason": None}},
    ]
    return {
        "status": "not_checked",
        "schema_version": 2,
        "extraction": {
            "netlist_sha256": hashlib.sha256(SPICE_GRAPH.encode()).hexdigest(),
            "deck": "sky130",
            "device_count": 2,
            "net_count": 5,
            "resistance_graph": {"r_cut_ohm": r_cut_ohm, "resistance_network": network, "nets": nets},
        },
        "provenance": {
            "input": {"content_hash": "sha256:" + hashlib.sha256(b"layout").hexdigest()},
            "klt_version": klt_version,
            "pdk": {"name": "sky130A", "version": f"open_pdks {PINNED_REV}"},
        },
    }


def write_snapshot(snap_dir: Path, summary: dict, spice: str = "* spice\n") -> None:
    snap_dir.mkdir(parents=True)
    (snap_dir / plc.PEX_SPICE_NAME).write_text(spice)
    (snap_dir / plc.PEX_JSON_NAME).write_text(json.dumps(summary))


def write_graph_snapshot(snap_dir: Path, report: dict) -> None:
    summary = dict(report)
    summary["extraction_mode"] = plc.EXTRACTION_MODE_GRAPH
    write_snapshot(snap_dir, summary, SPICE_GRAPH)


class ScratchTree:
    """A stand-in for sim/ holding only parasitics-snapshot directories, with
    the pinned klt release and the graph extractor under the test's control."""

    def __init__(self, testcase: unittest.TestCase):
        self.tmp = Path(testcase.enterContext(TemporaryDirectory()))
        self.gds = self.tmp / "layout.gds"
        self.gds.write_bytes(b"layout")
        self.local = self.tmp / "output-voltage-tc-post-layout" / "parasitics-snapshot"
        self.sibling = self.tmp / "psrr-dc-post-layout" / "parasitics-snapshot"
        testcase.enterContext(patch.object(plc, "SIM_DIR", self.tmp))
        testcase.enterContext(patch.object(plc, "REPO_ROOT", self.tmp))
        testcase.enterContext(patch.object(plc, "pinned_klt_version", lambda: KLT_VERSION))
        self.extract_graph = testcase.enterContext(
            patch.object(plc, "run_klt_pex_resistance_network")
        )
        self.extract_star = testcase.enterContext(
            patch.object(plc, "run_klt_extract_parasitics")
        )

    def resolve(self, mode=plc.EXTRACTION_MODE_GRAPH, local=None):
        return plc.resolve_parasitics_snapshot(
            self.local if local is None else local,
            self.gds,
            RECORD_ID,
            pdk_root="/test/pdks",
            pdk_variant="sky130A",
            pinned_variant="sky130A",
            pdk_commit=PINNED_REV,
            pinned_commit=PINNED_REV,
            extraction_mode=mode,
        )


class PinnedKltVersion(unittest.TestCase):
    def test_reads_the_release_pin_of_the_requirements_file(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "layout" / "bin").mkdir(parents=True)
            (root / "layout" / "requirements.txt").write_text(
                "# klayout-tools==0.9.9\nklayout-tools==0.10.1\n"
            )
            self.assertEqual(plc.pinned_klt_version(root), "0.10.1")

    def test_a_direct_reference_pin_names_no_release_version(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "layout" / "bin").mkdir(parents=True)
            (root / "layout" / "requirements.txt").write_text(
                "klayout-tools @ git+https://example.invalid/klt@0123abcd\n"
            )
            self.assertEqual(plc.pinned_klt_version(root), "")

    def test_the_committed_pin_is_a_release_pin_so_graph_mode_can_key_on_it(self):
        pin = (REPO_ROOT / "layout" / "requirements.txt").read_text()
        version = plc.pinned_klt_version(REPO_ROOT)
        self.assertTrue(version, "layout/requirements.txt must pin klayout-tools==<version>")
        self.assertIn(f"klayout-tools=={version}", pin)


class HistoricalKeysStillResolve(unittest.TestCase):
    """Star mode is the default and its key is untouched."""

    def test_the_default_mode_resolves_the_committed_star_snapshot(self):
        directory, summary, source = plc.resolve_parasitics_snapshot(
            SIM_DIR / "does-not-exist" / "parasitics-snapshot", Path("unused.gds"), RECORD_ID,
            pdk_variant="sky130A", pdk_commit=PINNED_REV,
        )
        self.assertEqual(directory, COMMITTED_STAR)
        self.assertTrue(source.startswith("reused:"))
        self.assertEqual(summary["provenance"]["pdk"]["name"], "sky130A")

    def test_an_unknown_mode_is_refused_before_any_lookup(self):
        with patch.object(plc, "run_klt_extract_parasitics") as star, patch.object(
            plc, "run_klt_pex_resistance_network"
        ) as graph:
            with self.assertRaises(TypeError):
                plc.resolve_parasitics_snapshot(
                    Path("/unused"), Path("x.gds"), "rid",
                    pdk_variant="sky130A", pdk_commit=PINNED_REV, extraction_mode="reduced",
                )
            star.assert_not_called()
            graph.assert_not_called()


class GraphModeSelectsTheSharedSnapshot(unittest.TestCase):
    def setUp(self):
        self.tree = ScratchTree(self)

    def test_graph_key_is_distinct_from_the_star_key_of_the_same_layout_record(self):
        # The committed star snapshot exists under the real sim/ tree; in the
        # scratch tree nothing exists, so graph mode must extract rather than
        # reach for a star snapshot of the same record.
        self.tree.extract_graph.return_value = (
            self.tree.local / GRAPH_KEY / plc.PEX_SPICE_NAME, graph_report(),
        )
        directory, _, source = self.tree.resolve()
        self.assertEqual((directory.name, source), (GRAPH_KEY, "extracted"))
        self.tree.extract_star.assert_not_called()
        self.tree.extract_graph.assert_called_once_with(
            self.tree.gds, self.tree.local / GRAPH_KEY, top=plc.PEX_TOP,
            pdk_variant="sky130A", pdk_root="/test/pdks", klt_version=KLT_VERSION, pdk_commit=PINNED_REV,
        )

    def test_star_mode_does_not_see_a_graph_snapshot_of_the_same_record(self):
        write_graph_snapshot(self.tree.local / GRAPH_KEY, graph_report())
        self.tree.extract_star.return_value = (
            self.tree.local / f"{RECORD_ID}-pdk" / plc.PEX_SPICE_NAME, {},
        )
        directory, _, _ = self.tree.resolve(plc.EXTRACTION_MODE_STAR)
        self.assertEqual(directory.name, f"{RECORD_ID}-pdk")

    def test_a_graph_snapshot_another_bench_committed_is_reused_in_place(self):
        write_graph_snapshot(self.tree.sibling / GRAPH_KEY, graph_report())
        directory, summary, source = self.tree.resolve()
        self.assertEqual(directory, self.tree.sibling / GRAPH_KEY)
        self.assertEqual(source, f"reused:psrr-dc-post-layout/parasitics-snapshot/{GRAPH_KEY}")
        self.assertEqual(summary["provenance"]["klt_version"], KLT_VERSION)
        self.tree.extract_graph.assert_not_called()

    def test_present_duplicates_resolve_in_the_same_order_for_both_benches(self):
        write_graph_snapshot(self.tree.local / GRAPH_KEY, graph_report())
        write_graph_snapshot(self.tree.sibling / GRAPH_KEY, graph_report())
        winner = min(self.tree.local, self.tree.sibling) / GRAPH_KEY
        for root in (self.tree.local, self.tree.sibling):
            directory, _, _ = self.tree.resolve(local=root)
            self.assertEqual(directory, winner)

    def test_a_pin_bump_moves_the_key_and_extracts_rather_than_reusing_the_old_wheel(self):
        write_graph_snapshot(self.tree.sibling / GRAPH_KEY, graph_report())
        with patch.object(plc, "pinned_klt_version", lambda: "0.11.0"):
            self.tree.extract_graph.return_value = (
                self.tree.local / f"{RECORD_ID}-pdk-klt0.11.0-graph" / plc.PEX_SPICE_NAME,
                graph_report("0.11.0"),
            )
            directory, _, source = self.tree.resolve()
        self.assertEqual(directory.name, f"{RECORD_ID}-pdk-klt0.11.0-graph")
        self.assertEqual(source, "extracted")
        self.assertEqual(self.tree.extract_graph.call_args.kwargs["klt_version"], "0.11.0")

    def test_every_bench_resolves_the_same_snapshot_dir_whatever_its_local_root(self):
        write_graph_snapshot(self.tree.sibling / GRAPH_KEY, graph_report())
        for bench in ("quiescent-current-post-layout", "startup-ramp-post-layout",
                      "startup-stability-post-layout"):
            directory, _, source = self.tree.resolve(
                local=self.tree.tmp / bench / "parasitics-snapshot"
            )
            self.assertEqual(directory, self.tree.sibling / GRAPH_KEY)
            self.assertTrue(source.startswith("reused:"))


class MismatchedGraphSnapshotFailsExplicitly(unittest.TestCase):
    def setUp(self):
        self.tree = ScratchTree(self)

    def assert_refused(self, *fragments):
        with self.assertRaises(plc.PostLayoutError) as caught:
            self.tree.resolve()
        message = str(caught.exception)
        self.assertIn(GRAPH_KEY, message)
        self.assertIn("append-only", message)
        for fragment in fragments:
            self.assertIn(fragment, message)
        self.tree.extract_graph.assert_not_called()
        self.tree.extract_star.assert_not_called()

    def test_a_star_snapshot_on_the_graph_key_is_refused_by_mode(self):
        star = graph_report()
        star["extraction_mode"] = plc.EXTRACTION_MODE_STAR
        star["extraction"]["resistance_graph"]["resistance_network"] = False
        write_snapshot(self.tree.local / GRAPH_KEY, star)
        self.assert_refused("extraction_mode='star'")

    def test_a_snapshot_of_another_klt_release_is_refused_by_version(self):
        write_graph_snapshot(self.tree.local / GRAPH_KEY, graph_report("0.10.0"))
        self.assert_refused("klt_version='0.10.0'")

    def test_a_report_without_the_network_written_is_refused(self):
        write_graph_snapshot(self.tree.local / GRAPH_KEY, graph_report(network=False))
        self.assert_refused()

    def test_a_snapshot_with_a_diagnostic_cut_override_is_refused(self):
        write_graph_snapshot(self.tree.local / GRAPH_KEY, graph_report(r_cut_ohm=1.0))
        self.assert_refused("r_cut_ohm")

    def test_a_snapshot_without_the_cut_setting_is_refused(self):
        report = graph_report()
        del report["extraction"]["resistance_graph"]["r_cut_ohm"]
        write_graph_snapshot(self.tree.sibling / GRAPH_KEY, report)
        self.assert_refused("r_cut_ohm")

    def test_a_legacy_star_on_a_resistor_leg_net_is_refused_naming_the_net(self):
        write_graph_snapshot(self.tree.local / GRAPH_KEY, graph_report(vb_written="legacy"))
        self.assert_refused("VB: terminal_mismatch")

    def test_a_snapshot_missing_a_resistor_leg_net_is_refused_naming_the_net(self):
        report = graph_report()
        report["extraction"]["resistance_graph"]["nets"] = [
            entry for entry in report["extraction"]["resistance_graph"]["nets"]
            if entry["net"] != "VBQ"
        ]
        write_graph_snapshot(self.tree.local / GRAPH_KEY, report)
        self.assert_refused("VBQ: no graph network reported")

    def test_both_benches_refuse_the_same_invalid_first_pair(self):
        write_graph_snapshot(self.tree.sibling / GRAPH_KEY, graph_report("0.10.0"))
        write_graph_snapshot(self.tree.local / GRAPH_KEY, graph_report(vb_written="legacy"))
        for root in (self.tree.local, self.tree.sibling):
            with self.assertRaisesRegex(plc.PostLayoutError, "VB: terminal_mismatch"):
                self.tree.resolve(local=root)
        self.tree.extract_graph.assert_not_called()

    def test_changed_layout_is_refused_even_with_the_same_record_id(self):
        write_graph_snapshot(self.tree.sibling / GRAPH_KEY, graph_report())
        self.tree.gds.write_bytes(b"different layout")
        self.assert_refused("content_hash")

    def test_swapped_spice_is_refused_even_with_a_valid_graph_report(self):
        directory = self.tree.local / GRAPH_KEY
        write_graph_snapshot(directory, graph_report())
        (directory / plc.PEX_SPICE_NAME).write_text("* star netlist")
        self.assert_refused("netlist_sha256")

    def test_a_directory_on_the_graph_key_without_the_pair_is_refused(self):
        (self.tree.local / GRAPH_KEY).mkdir(parents=True)
        (self.tree.local / GRAPH_KEY / plc.PEX_SPICE_NAME).write_text("* orphan\n")
        self.assert_refused()

    def test_no_release_pin_is_refused_before_any_lookup_or_extraction(self):
        with patch.object(plc, "pinned_klt_version", lambda: ""):
            with self.assertRaises(plc.PostLayoutError) as caught:
                self.tree.resolve()
        self.assertIn("klayout-tools==<version>", str(caught.exception))
        self.tree.extract_graph.assert_not_called()
        self.assertFalse(self.tree.local.exists())


class GraphExtraction(unittest.TestCase):
    """`run_klt_pex_resistance_network` against a scripted `uvx ... klt pex`."""

    def setUp(self):
        self.tmp = Path(self.enterContext(TemporaryDirectory()))
        self.out = self.tmp / "parasitics-snapshot" / GRAPH_KEY
        self.gds = self.tmp / "layout-record" / "layout.gds"
        self.gds.parent.mkdir()
        self.gds.write_bytes(b"layout")
        self.report = graph_report()
        self.procs = []

        def fake_run(cmd, capture_output, text, timeout):
            self.procs.append(cmd)
            # klt defaults to a work directory beside the GDS.
            work = self.gds.parent / ".klt"
            if "--outdir" in cmd:
                work = Path(cmd[cmd.index("--outdir") + 1])
            work.mkdir(exist_ok=True)
            (work / "klt.log").touch()
            Path(cmd[cmd.index("-o") + 1]).write_text(SPICE_GRAPH)
            return subprocess.CompletedProcess(cmd, 4, json.dumps(self.report), "")

        self.run = self.enterContext(
            patch.object(plc.subprocess, "run", side_effect=fake_run)
        )

    def extract(self, **overrides):
        kwargs = dict(pdk_variant="sky130A", pdk_commit=PINNED_REV, klt_version=KLT_VERSION, pdk_root="/test/pdks")
        kwargs.update(overrides)
        return plc.run_klt_pex_resistance_network(self.gds, self.out, **kwargs)

    def test_the_pinned_wheel_is_invoked_with_both_graph_flags_and_the_pdk_binding(self):
        spice, summary = self.extract()
        (cmd,) = self.procs
        self.assertEqual(cmd[:9], [
            "uvx", "--from", f"klayout-tools=={KLT_VERSION}", "klt", "pex", "--extract-only",
            "--resistance-graph", "--resistance-network", "--deck",
        ])
        for flag, value in (("--pdk", "sky130A"), ("--pdk-root", "/test/pdks"), ("--top", plc.PEX_TOP)):
            self.assertEqual(cmd[cmd.index(flag) + 1], value)
        self.assertEqual(cmd[-1], str(self.gds))
        self.assertEqual(spice, self.out / plc.PEX_SPICE_NAME)
        self.assertEqual((self.out / plc.PEX_SPICE_NAME).read_text(), SPICE_GRAPH)

    def test_extracts_from_a_read_only_layout_record_and_discards_klt_work_files(self):
        self.gds.parent.chmod(0o555)
        try:
            self.extract()
        finally:
            self.gds.parent.chmod(0o755)
        self.assertEqual(list(self.gds.parent.iterdir()), [self.gds])
        self.assertCountEqual(
            [path.name for path in self.out.iterdir()], [plc.PEX_SPICE_NAME, plc.PEX_JSON_NAME]
        )
        (cmd,) = self.procs
        self.assertFalse(Path(cmd[cmd.index("--outdir") + 1]).exists())

    def test_the_published_summary_is_the_report_plus_the_declared_added_keys(self):
        _, summary = self.extract()
        on_disk = json.loads((self.out / plc.PEX_JSON_NAME).read_text())
        self.assertEqual(on_disk, summary)
        self.assertEqual(summary["status"], "not_checked")
        self.assertEqual(summary["extraction"], self.report["extraction"])
        self.assertEqual(summary["provenance"], self.report["provenance"])
        self.assertEqual(summary["extraction_mode"], "graph")
        self.assertEqual(summary["device_counts"], {"nfet": 1, "res_high_po": 1})
        self.assertEqual(summary["parasitics"]["r_count"], 2)
        self.assertEqual(summary["parasitics"]["c_count"], 1)
        self.assertEqual(summary["parasitics"]["model"], "resistance-network")
        self.assertEqual(summary["parasitics"]["resistance_graph"]["by_written"],
                         {"scalar": 1, "reduced": 4})
        self.assertEqual(summary["parasitics"]["resistance_graph"]["resistor_leg_nets"]["VB"],
                         {"written": "reduced", "resistor_count": 45, "fallback_reason": None})
        self.assertEqual(
            summary["snapshot_adapter"]["added_keys"],
            ["extraction_mode", "device_counts", "parasitics", "snapshot_adapter"],
        )

    def test_unqualified_extraction_leaves_the_key_available_for_retry(self):
        missing_cut = graph_report()
        del missing_cut["extraction"]["resistance_graph"]["r_cut_ohm"]
        for field, bad_report in (
            ("VB: terminal_mismatch", graph_report(vb_written="legacy")),
            ("resistance_network", graph_report(network=False)),
            ("r_cut_ohm='missing'", missing_cut),
            ("r_cut_ohm=1", graph_report(r_cut_ohm=1.0)),
            ("r_cut_ohm=0", graph_report(r_cut_ohm=0.0)),
            ("PDK", graph_report()),
            ("resistance_graph.nets", graph_report()),
            ("extraction_mode", graph_report()),
            ("content_hash", graph_report()),
            ("netlist_sha256", graph_report()),
        ):
            with self.subTest(field=field):
                if field == "PDK":
                    bad_report["provenance"]["pdk"]["version"] = "open_pdks stale"
                elif field == "resistance_graph.nets":
                    bad_report["extraction"]["resistance_graph"]["nets"] = [None]
                elif field == "extraction_mode":
                    bad_report["extraction_mode"] = plc.EXTRACTION_MODE_STAR
                elif field == "content_hash":
                    bad_report["provenance"]["input"]["content_hash"] = "sha256:" + "0" * 64
                elif field == "netlist_sha256":
                    bad_report["extraction"]["netlist_sha256"] = "0" * 64
                self.report = bad_report
                with self.assertRaisesRegex(plc.PostLayoutError, field):
                    self.extract()
                self.assertFalse(self.out.exists())
                self.assertEqual(list(self.out.parent.iterdir()), [])
        self.report = graph_report()
        self.assertTrue(self.extract()[0].is_file())

    def test_two_cold_benches_publish_once_and_reuse_the_same_pair(self):
        start = Barrier(2)

        def resolve(root):
            start.wait(timeout=5)
            return plc.resolve_parasitics_snapshot(
                root, self.gds, RECORD_ID, pdk_variant="sky130A", pdk_commit=PINNED_REV,
                extraction_mode=plc.EXTRACTION_MODE_GRAPH,
            )

        roots = [self.tmp / bench / "parasitics-snapshot" for bench in ("a", "b")]
        with (
            patch.object(plc, "SIM_DIR", self.tmp),
            patch.object(plc, "REPO_ROOT", self.tmp),
            patch.object(plc, "pinned_klt_version", return_value=KLT_VERSION),
            ThreadPoolExecutor(max_workers=2) as pool,
        ):
            first, second = pool.map(resolve, roots)
        self.run.assert_called_once()
        self.assertEqual(first[:2], second[:2])
        self.assertEqual(len(list(self.tmp.glob(f"*/parasitics-snapshot/{GRAPH_KEY}"))), 1)
        self.assertCountEqual(
            [first[2], second[2]], ["extracted", f"reused:{first[0].relative_to(self.tmp)}"]
        )

    def test_a_wheel_that_reports_another_version_is_not_published(self):
        self.report["provenance"]["klt_version"] = "0.10.14.dev1"
        with self.assertRaises(plc.PostLayoutError) as caught:
            self.extract()
        self.assertIn("'0.10.14.dev1'", str(caught.exception))
        self.assertIn(KLT_VERSION, str(caught.exception))
        self.assertFalse(self.out.exists())
        self.assertEqual(list(self.out.parent.iterdir()), [])

    def test_a_failing_extraction_leaves_no_partial_snapshot(self):
        self.run.side_effect = lambda cmd, **kw: subprocess.CompletedProcess(cmd, 1, "", "boom")
        with self.assertRaises(plc.PostLayoutError) as caught:
            self.extract()
        self.assertIn("rc=1", str(caught.exception))
        self.assertIn("boom", str(caught.exception))
        self.assertFalse(self.out.exists())
        self.assertEqual(list(self.out.parent.iterdir()), [])

    def test_existing_evidence_is_never_overwritten(self):
        self.out.mkdir(parents=True)
        (self.out / "keep").write_text("evidence")
        with self.assertRaises(plc.PostLayoutError):
            self.extract()
        self.run.assert_not_called()
        self.assertEqual((self.out / "keep").read_text(), "evidence")

    def test_an_empty_version_is_refused_before_uvx(self):
        with self.assertRaises(plc.PostLayoutError) as caught:
            self.extract(klt_version="")
        self.assertIn("release klt pin", str(caught.exception))
        self.run.assert_not_called()


class SharedStagedPublication(unittest.TestCase):
    """Both extractors publish through one `_staged_snapshot` (issue #994), so
    the destination checks and the cleanup behave identically in star and
    graph mode: evidence that appears mid-extraction is never overwritten,
    a failed rename is reported, and an interruption after a partial SPICE
    write leaves neither a snapshot nor a sibling stage."""

    MODES = (plc.EXTRACTION_MODE_STAR, plc.EXTRACTION_MODE_GRAPH)

    def setUp(self):
        self.tmp = Path(self.enterContext(TemporaryDirectory()))
        self.gds = self.tmp / "layout.gds"
        self.gds.write_bytes(b"layout")

    def destination(self, mode):
        return self.tmp / mode / "parasitics-snapshot" / "key"

    def extract(self, mode):
        out = self.destination(mode)
        if mode == plc.EXTRACTION_MODE_STAR:
            return plc.run_klt_extract_parasitics(self.gds, out, pdk_variant="sky130A")
        return plc.run_klt_pex_resistance_network(
            self.gds, out, pdk_variant="sky130A", pdk_commit=PINNED_REV, klt_version=KLT_VERSION
        )

    def completing_run(self, mode, after_write):
        """A `subprocess.run` stand-in for `mode` that writes the netlist,
        calls `after_write`, then returns a report that passes publication."""

        def run(cmd, capture_output, text, timeout):
            Path(cmd[cmd.index("-o") + 1]).write_text(SPICE_GRAPH)
            after_write()
            rc, report = (0, {}) if mode == plc.EXTRACTION_MODE_STAR else (4, graph_report())
            return subprocess.CompletedProcess(cmd, rc, json.dumps(report), "")

        return run

    def assert_only_stage_free(self, out, *names):
        self.assertEqual(sorted(p.name for p in out.iterdir()), sorted(names))
        self.assertEqual(list(out.parent.glob(f".{out.name}.tmp-*")), [])

    def test_evidence_that_appears_mid_extraction_is_never_overwritten(self):
        for mode in self.MODES:
            with self.subTest(mode=mode):
                out = self.destination(mode)

                def occupy():
                    out.mkdir()
                    (out / "keep").write_text("evidence")

                with patch.object(plc.subprocess, "run", side_effect=self.completing_run(mode, occupy)):
                    with self.assertRaisesRegex(plc.PostLayoutError, "appeared while extracting"):
                        self.extract(mode)
                self.assert_only_stage_free(out, "keep")
                self.assertEqual((out / "keep").read_text(), "evidence")

    def test_a_failed_rename_is_reported_and_leaves_no_stage(self):
        for mode in self.MODES:
            with self.subTest(mode=mode):
                out = self.destination(mode)
                with (
                    patch.object(plc.subprocess, "run", side_effect=self.completing_run(mode, lambda: None)),
                    patch.object(plc.Path, "replace", side_effect=OSError("cross-device link")),
                ):
                    with self.assertRaisesRegex(plc.PostLayoutError, "failed to publish"):
                        self.extract(mode)
                self.assertFalse(out.exists())
                self.assertEqual(list(out.parent.iterdir()), [])

    def test_an_interruption_after_a_partial_spice_write_leaves_nothing_behind(self):
        def interrupted(cmd, capture_output, text, timeout):
            Path(cmd[cmd.index("-o") + 1]).write_text("* partial spice\n")
            raise KeyboardInterrupt

        for mode in self.MODES:
            with self.subTest(mode=mode):
                out = self.destination(mode)
                with patch.object(plc.subprocess, "run", side_effect=interrupted):
                    with self.assertRaises(KeyboardInterrupt):
                        self.extract(mode)
                self.assertFalse(out.exists())
                self.assertEqual(list(out.parent.iterdir()), [])

    def test_a_completed_extraction_publishes_the_pair_and_no_stage(self):
        for mode in self.MODES:
            with self.subTest(mode=mode):
                out = self.destination(mode)
                with patch.object(plc.subprocess, "run", side_effect=self.completing_run(mode, lambda: None)):
                    spice, _summary = self.extract(mode)
                self.assertEqual(spice, out / plc.PEX_SPICE_NAME)
                self.assert_only_stage_free(out, plc.PEX_SPICE_NAME, plc.PEX_JSON_NAME)


class CardCensus(unittest.TestCase):
    """The two netlist reads the graph-mode summary adds, against committed
    klt output: the per-card class annotation and the R/C card counts."""

    def test_the_class_census_matches_klt_extracts_own_device_counts(self):
        committed = json.loads((COMMITTED_STAR / plc.PEX_JSON_NAME).read_text())
        self.assertEqual(
            pls.spice_device_class_census((COMMITTED_STAR / plc.PEX_SPICE_NAME).read_text()),
            committed["device_counts"],
        )

    def test_the_class_census_reads_the_graph_mode_netlist_the_same_way(self):
        self.assertEqual(
            pls.spice_device_class_census((GRAPH_RECORD / "extracted.spice").read_text()),
            {"nfet": 19, "pfet": 54, "pnp": 24, "res_high_po": 145},
        )

    def test_the_parasitic_census_counts_resistors_and_capacitors_once_each(self):
        counts = pls.spice_parasitic_card_census(
            "R1 a b 1\nR2 a b\n+ 2\nCx a 0 1e-12\n* R3 is a comment\n.ENDS\n"
        )
        self.assertEqual(counts, {"r_count": 2, "c_count": 1})

    def test_the_committed_graph_report_distills_to_its_per_net_dispositions(self):
        report = json.loads((GRAPH_RECORD / "extract-only.json").read_text())
        summary = plc.resistance_graph_summary(report)
        self.assertEqual(summary["net_count"], 156)
        self.assertEqual(summary["by_written"], {"scalar": 142, "legacy": 11, "reduced": 3})
        self.assertEqual(summary["resistor_leg_nets"]["VBQ"],
                         {"written": "reduced", "resistor_count": 36, "fallback_reason": None})
        self.assertEqual(summary["resistor_leg_nets"]["VB"]["written"], "legacy")

    def test_the_0_10_0_record_fails_the_resistor_leg_gate_and_the_tag_passes(self):
        """The wheel PR #902 qualified fell back to a legacy star on VB, VA
        and VOUT -- exactly the mixed result that must not count as
        graph-derived."""
        report = json.loads((GRAPH_RECORD / "extract-only.json").read_text())
        fallbacks = plc.leg_networks_fallbacks(report)
        self.assertEqual(len(fallbacks), 3)
        for net in ("VB", "VA", "VOUT"):
            self.assertTrue(any(item.startswith(f"{net}: ") for item in fallbacks), fallbacks)
        tag = json.loads((SIM_DIR / "pex-native" / "records" / "20261211-v0.10.1-tag"
                          / "graph-summary.json").read_text())
        reduced = {entry["net"]: entry for entry in tag["networks_written"]["reduced"]}
        self.assertEqual(
            sorted(reduced), ["D1", "D2", "NE", "NG", "PN", "TAIL", "VA", "VB", "VBQ", "VOUT"]
        )
        self.assertTrue(set(plc.RESISTOR_LEG_NETS) <= set(reduced))


class RunnerFlag(unittest.TestCase):
    def test_the_flag_is_off_by_default_and_selects_graph_mode(self):
        self.assertIs(plr.parse_post_layout_args([]).resistance_network, False)
        self.assertIs(plr.parse_post_layout_args(["--resistance-network"]).resistance_network, True)


if __name__ == "__main__":
    unittest.main()
