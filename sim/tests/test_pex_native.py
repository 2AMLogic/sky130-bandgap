"""Tests for sim/pex-native (issue #335): reference composition, the input
checks (one negative fixture each) and the pinned-klt resistor dialect."""

import copy
import inspect
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

PEX = Path(__file__).resolve().parents[1] / "pex-native"
sys.path.insert(0, str(PEX))
sys.path.insert(0, str(PEX.parent / "bin"))
import pexlib  # noqa: E402
import post_layout_spice  # noqa: E402

REF = (PEX / "reference" / "bandgap_core_composed.spice").read_text()

#: The record whose extract-only report took the graph-derived network on all
#: four resistor legs (issue #613): the base of the `network` CLI's cases.
GRAPH_QUALIFIED_DIR = "20261227-192431-333be490"
GRAPH_QUALIFIED = json.loads((PEX / "records" / GRAPH_QUALIFIED_DIR / "extract-only.json").read_text())


def extracted(ports=pexlib.ROUTED_PORTS) -> str:
    return f".SUBCKT {pexlib.TOP} {' '.join(ports)}\n.ENDS {pexlib.TOP}\n"


#: The pins a pre-DR-022 (six-device) composed cell promotes, and the five
#: xschem-dialect cards DR-022 added to the reference (issue #315).
SIX_PORTS = tuple(pin for pin in pexlib.ROUTED_PORTS if pin not in ("FL", "FH"))
DR022_CARDS = post_layout_spice.injector_cards(post_layout_spice.INJECTOR_DEVICES_DR022, "X")
DR022_CARD_PREFIXES = tuple(card + " " for card in DR022_CARDS)


def six_device_reference() -> str:
    """The committed reference as the six-device cell's: the five DR-022
    cards and the two flag ports removed, everything else byte-identical."""
    lines = [ln for ln in REF.splitlines() if not ln.startswith(DR022_CARD_PREFIXES)]
    text = "\n".join(lines) + "\n"
    return text.replace(" ".join(pexlib.ROUTED_PORTS), " ".join(SIX_PORTS), 1)


def doc(ids):
    return {"corners": [{"corner_id": i, "measurements": [{"name": "vref_27", "value": 1.2, "status": "pass"}]}
                        for i in ids]}


class PexNative(unittest.TestCase):
    def test_committed_reference_is_current(self):
        self.assertEqual(pexlib.compose_reference(), REF)

    def test_reference_matches_extracted_pins(self):
        pexlib.check_reference(REF, extracted())

    def test_dr022_reference_matches_wrapped_extracted_header(self):
        raw = (PEX.parent / "psrr-dc-post-layout/parasitics-snapshot"
               / "20261215-084825-6bf2f3db-pdk/bandgap_core_routed.pex.spice").read_text()
        reference = pexlib.pinned_reference(
            "c178e808b321779b944e36a67588b2ebc4025cec3259727f600639f0838b0854"
        ).read_text()
        pexlib.check_reference(reference, raw)

    def test_archived_extraction_rejects_changed_mpc2_gate(self):
        record = PEX / "records/20261211-resistance-network"
        cmd = [sys.executable, "-I", str(PEX / "check_inputs.py"), "inputs",
               "--extracted", str(record / "extracted.spice"), "--reference"]
        reference = pexlib.record_reference(record)
        matched = subprocess.run([*cmd, reference], capture_output=True, text=True)
        self.assertEqual(matched.returncode, 0, matched.stderr)
        with tempfile.TemporaryDirectory() as tmp:
            wrong = Path(tmp) / "wrong-gate.spice"
            wrong.write_text(reference.read_text().replace("XMPC2 NG NG", "XMPC2 NG VOUT"))
            changed = subprocess.run([*cmd, wrong], capture_output=True, text=True)
        self.assertEqual(changed.returncode, 1)
        self.assertIn("reference differs from the input pinned by", changed.stderr)

    def test_refuses_reordered_pins(self):
        ports = list(pexlib.ROUTED_PORTS)
        ports[0], ports[1] = ports[1], ports[0]
        with self.assertRaisesRegex(pexlib.PexNativeError, "pin mismatch"):
            pexlib.check_reference(REF, extracted(tuple(ports)))

    def test_refuses_reference_with_four_pins(self):
        four = REF.replace(" ".join(pexlib.ROUTED_PORTS), " ".join(pexlib.EXPOSED), 1)
        with self.assertRaisesRegex(pexlib.PexNativeError, "pin mismatch"):
            pexlib.check_reference(four, extracted())

    def test_refuses_reference_without_injector(self):
        bare = "\n".join(ln for ln in REF.splitlines() if not ln.startswith("XMNS "))
        with self.assertRaisesRegex(pexlib.PexNativeError, "startup injector"):
            pexlib.check_reference(bare, extracted())

    def test_six_device_inputs_still_match(self):
        """A pre-DR-022 cell (no FL/FH promoted) is compared against the
        six-device reference: the inventory follows the cell's pins."""
        pexlib.check_reference(six_device_reference(), extracted(SIX_PORTS))

    def test_six_device_reference_is_refused_for_a_level_flag_cell(self):
        """The pins are compared first, so dropping the five DR-022 devices
        together with their flag ports is a pin mismatch, and dropping the
        devices while keeping the ports names every missing card."""
        with self.assertRaisesRegex(pexlib.PexNativeError, "pin mismatch"):
            pexlib.check_reference(six_device_reference(), extracted())
        ports_kept = "\n".join(
            ln for ln in REF.splitlines() if not ln.startswith(DR022_CARD_PREFIXES)
        )
        with self.assertRaisesRegex(
            pexlib.PexNativeError,
            r"missing device cards \['XMFL', 'XMFI', 'XMFP', 'XMFN', 'XMNF'\] of the 11",
        ):
            pexlib.check_reference(ports_kept, extracted())

    def test_dr022_reference_missing_any_added_card_is_refused(self):
        """Issue #315: each of the five added devices, dropped on its own,
        fails the check by name. The expected inventory comes from the
        extracted pins, so a partial DR-022 reference never falls back to
        the six-device check."""
        for card in DR022_CARDS:
            partial = "\n".join(ln for ln in REF.splitlines() if not ln.startswith(card + " "))
            with self.subTest(card=card), self.assertRaisesRegex(
                pexlib.PexNativeError, f"missing device cards \\['{card}'\\] of the 11"
            ):
                pexlib.check_reference(partial, extracted())

    def test_one_flag_pin_promoted_is_refused(self):
        ports = SIX_PORTS + ("FL",)
        reference = six_device_reference().replace(" ".join(SIX_PORTS), " ".join(ports), 1)
        with self.assertRaisesRegex(pexlib.PexNativeError, "malformed"):
            pexlib.check_reference(reference, extracted(ports))

    def test_inventory_constant_is_the_rendered_original_six(self):
        self.assertEqual(
            pexlib.INJECTOR_DEVICES, ("XMPC1", "XMPC2", "XMNS", "XQS", "XMNI", "XMNC")
        )

    def test_matrix_complete_ok(self):
        pexlib.check_matrix(doc(pexlib.corner_ids()))
        self.assertEqual(len(pexlib.corner_ids()), 15)

    def test_refuses_incomplete_matrix(self):
        with self.assertRaisesRegex(pexlib.PexNativeError, "incomplete corner matrix"):
            pexlib.check_matrix(doc(pexlib.corner_ids()[:-1]))

    def test_refuses_errored_corner_dropped_to_empty(self):
        d = doc(pexlib.corner_ids())
        d["corners"][3]["measurements"] = []
        with self.assertRaisesRegex(pexlib.PexNativeError, "no measurement entries"):
            pexlib.check_matrix(d)

    def test_cli_exit_codes(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "m.json"
            bad.write_text(json.dumps(doc(pexlib.corner_ids()[:3])))
            rc = subprocess.run([sys.executable, "-I", str(PEX / "check_inputs.py"), "matrix", "--measurements", str(bad)],
                                capture_output=True, text=True)
        self.assertTrue(rc.returncode == 1 and "REFUSED" in rc.stderr)

    def test_side_block_translates_generic_resistor(self):
        netlist = (
            f".SUBCKT {pexlib.TOP} A B VSS\n"
            "X$98 A B VSS res_high_po r=1.5e+03 L=5U W=1U\n"
            f".ENDS {pexlib.TOP}"
        )
        self.assertEqual(
            pexlib.side_block("extracted", netlist).splitlines(),
            [f".SUBCKT {pexlib.TOP} A B VSS", "R$98 A B 1.5e+03", f".ENDS {pexlib.TOP}"],
        )

    def test_side_block_rejects_mixed_resistor_dialects(self):
        netlist = (
            f".SUBCKT {pexlib.TOP} A B C VSS\n"
            "X$98 A B VSS res_high_po r=50 L=5U W=1U\n"
            "R$99 B C VSS 100 res_high_po L=5U W=1U\n"
            f".ENDS {pexlib.TOP}"
        )
        with self.assertRaisesRegex(pexlib.PexNativeError, "coverage mismatch: generic X cards 1, translated 2"):
            pexlib.side_block("extracted", netlist)

    def test_side_block_passes_bound_cards_through(self):
        """Issue #614: the extracted side klt pex hands over under `--pdk`
        keeps its PDK-bound resistor/PNP cards verbatim (temperature-behaved
        models, no fixed-value rewrite) and rewrites only the MOS class to
        the design's `g5v0d10v5` flavour."""
        bound = "\n".join(
            [
                f".SUBCKT {pexlib.TOP} {' '.join(pexlib.ROUTED_PORTS)}",
                "X$98 VOUT__t0 \\$7__t0 VSS__t24 sky130_fd_pr__res_high_po l=5 w=1",
                "X$74 VSS__t0 VSS__t188 VA__t0 sky130_fd_pr__pnp_05v5_W0p68L0p68",
                "X$1 VSS__t190 D1__t5 D1__t10 VSS__t169 sky130_fd_pr__nfet_01v8 L=20 W=8",
                f".ENDS {pexlib.TOP}",
                "",
            ]
        )
        block = pexlib.side_block("extracted", bound)
        self.assertIn(
            "X$98 VOUT__t0 \\$7__t0 VSS__t24 sky130_fd_pr__res_high_po l=5 w=1", block
        )
        self.assertIn("sky130_fd_pr__pnp_05v5_W0p68L0p68", block)
        self.assertIn("sky130_fd_pr__nfet_g5v0d10v5", block)
        self.assertNotIn("_01v8", block)
        self.assertNotIn("\nR$98 ", block)

    def test_side_block_schematic_preserves_params_and_rejects_unknown_side(self):
        import measure_command

        self.assertIs(measure_command.side_block, pexlib.side_block)
        netlist = (
            "* header\n"
            "  .PARAM foo=1\n"
            ".param bar=2\n"
            f".subckt {pexlib.TOP} A B\n"
            "R1 A B 1k\n"
            f".ends {pexlib.TOP}\n"
        )
        self.assertEqual(
            pexlib.side_block("schematic", netlist).splitlines(),
            ["  .PARAM foo=1", ".param bar=2", f".subckt {pexlib.TOP} A B", "R1 A B 1k", f".ends {pexlib.TOP}"],
        )
        with self.assertRaisesRegex(pexlib.PexNativeError, "unknown KLT_PEX_SIDE"):
            pexlib.side_block("bogus", netlist)

    def test_delta_limits_declared_for_pilot_observables(self):
        lim = json.loads((PEX / "delta-limits.json").read_text())
        got = {o["name"]: o for o in lim["observables"]}
        self.assertTrue(set(got) == {"vref_27", "vref_min", "vref_max"})
        self.assertTrue(all(o["unit"] == "V" and o["rationale"] for o in got.values()))

    def test_grade_deltas_flags_exceeded_and_missing(self):
        import grade_deltas

        limits = json.loads((PEX / "delta-limits.json").read_text())
        rows = [{"corner_id": c, "spec_row": o["name"], "schematic_value": 1.2, "extracted_value": 1.2005}
                for c in pexlib.corner_ids() for o in limits["observables"]]
        g = grade_deltas.grade({"delta": rows}, limits)
        self.assertTrue(g["n_exceeded"] == 0 and not g["missing"])
        rows[0]["extracted_value"] = 1.19
        self.assertTrue(grade_deltas.grade({"delta": rows}, limits)["n_exceeded"] == 1)
        self.assertTrue(grade_deltas.grade({"delta": rows[1:]}, limits)["missing"])

    def test_signoff_item_7_selects_pdk_bound_record(self):
        """Issue #614: T1 item 7 in signoff/block-manifest.json must cite the
        PDK-bound native PEX record (not the unbound 20261106-pilot record),
        and that report must carry the pinned PDK variant and revision.
        Issue #613: since the 0.10.1 pin that record is the graph-derived
        resistance-network extraction, and its manifest pin is the GDS sha256
        the report itself records for its layout input."""
        import post_layout_common as plc
        from check_inputs import check_leg_networks

        manifest = json.loads((pexlib.REPO_ROOT / "signoff" / "block-manifest.json").read_text())
        pin = json.loads((pexlib.REPO_ROOT / "sim" / "pdk.json").read_text())
        selected = manifest["evidence"]["7"]["file"]
        self.assertEqual(selected, "sim/pex-native/records/20261227-192431-333be490/pex-stdout.json")
        report = json.loads((pexlib.REPO_ROOT / selected).read_text())
        pdk_prov = (report.get("provenance") or {}).get("pdk") or {}
        self.assertEqual(pdk_prov.get("name"), pin["variant"])
        self.assertEqual(plc._recorded_pdk_commit(report), pin["open_pdks_commit"])
        graph = report["extraction"]["resistance_graph"]
        self.assertTrue(graph["resistance_network"])
        check_leg_networks(report)
        self.assertEqual(
            manifest["evidence"]["7"]["content_hash"],
            report["provenance"]["input"]["content_hash"],
        )

    def test_network_check_takes_the_resistor_leg_rule_from_the_shared_helper(self):
        """Issue #995: which nets must take a graph-derived network, and which
        dispositions count, is `post_layout_common.leg_networks_fallbacks()`
        -- the post-layout snapshot qualification's own rule -- so the two
        paths cannot drift. The native check only wraps it: the helper's
        verdict is reported verbatim under the native error prefix, for
        whatever nets and reasons the helper names."""
        import post_layout_common as plc
        from check_inputs import check_leg_networks

        good = json.loads((PEX / "records/20261227-192431-333be490/extract-only.json").read_text())
        with mock.patch.object(plc, "leg_networks_fallbacks", wraps=plc.leg_networks_fallbacks) as helper:
            check_leg_networks(good)
        helper.assert_called_once_with(good)
        verdict = ["ZZ: made_up_reason"]
        with mock.patch.object(plc, "leg_networks_fallbacks", return_value=verdict) as helper:
            with self.assertRaisesRegex(
                pexlib.PexNativeError,
                r"^resistor-leg nets lack graph-derived resistance: ZZ: made_up_reason$",
            ):
                check_leg_networks(good)
        helper.assert_called_once_with(good)

    def test_network_cli_verdicts_survive_delegating_to_the_shared_helper(self):
        """Issue #995: the isolated `network` CLI, run under `-I` as run.sh
        runs it, keeps every verdict the native check gave before it
        delegated -- over the committed extract-only reports and the edited
        variants of the graph-qualified one -- while a malformed `nets[]`
        entry is refused with a diagnostic instead of a traceback."""
        reduced = {"written": "reduced"}
        legacy = {"written": "legacy", "fallback_reason": "terminal_mismatch"}
        refused = "REFUSED: resistor-leg nets lack graph-derived resistance: "

        def edited(change):
            report = copy.deepcopy(GRAPH_QUALIFIED)
            change(report["extraction"]["resistance_graph"]["nets"])
            return report

        def networks(**by_net):
            return lambda nets: [entry.update(network=by_net[entry["net"]])
                                 for entry in nets if entry.get("net") in by_net]

        def vb(nets):
            return next(entry for entry in nets if entry["net"] == "VB")

        scalar = {"written": "scalar"}
        nameless = {"network": reduced}
        cases = [
            ("scalar on the four legs", edited(networks(VOUT=scalar, VA=scalar, VB=scalar, VBQ=scalar)), 0, ""),
            ("fallback on an unrelated net", edited(networks(VSS=legacy)), 0, ""),
            ("legacy fallback on VB", edited(networks(VB=legacy)), 1, refused + "VB: terminal_mismatch"),
            ("missing VB", edited(lambda nets: nets.remove(vb(nets))), 1, refused + "VB: no graph network reported"),
            ("null VB network", edited(networks(VB=None)), 1, refused + "VB: no graph network reported"),
            ("later duplicate VB fallback", edited(lambda nets: nets.append({"net": "VB", "network": legacy})),
             1, refused + "VB: terminal_mismatch"),
            ("nameless entry", edited(lambda nets: nets.append(nameless)),
             1, f"REFUSED: invalid resistance_graph.nets entry: {nameless!r}"),
            ("malformed VB network", edited(networks(VB="reduced")),
             1, "REFUSED: VB: invalid resistance_graph network: 'reduced'"),
        ]
        for written in (["legacy"], {"mode": "legacy"}):
            malformed = {"written": written, "fallback_reason": "terminal_mismatch"}
            cases.extend([
                (f"VB with written={written!r}", edited(networks(VB=malformed)),
                 1, refused + "VB: terminal_mismatch"),
                (f"VB with written={written!r} and no reason", edited(networks(VB={"written": written})),
                 1, refused + "VB: no graph network reported"),
                (f"unrelated net with written={written!r}", edited(networks(VSS=malformed)), 0, ""),
                (f"superseded VB with written={written!r}",
                 edited(lambda nets: nets.insert(0, {"net": "VB", "network": malformed})), 0, ""),
            ])

        # These are the six historical reports compared against the original
        # CLI in #995. New records may have different, valid dispositions.
        unreported = refused + ", ".join(
            f"{net}: no graph network reported" for net in ("VOUT", "VA", "VB", "VBQ")
        )
        record_verdicts = {
            "20261106-pilot": (1, unreported),
            "20261115-distributed-rc": (1, unreported),
            "20261115-distributed-rc-r2": (1, unreported),
            "20261120-pdk-bound": (1, unreported),
            "20261211-resistance-network": (
                1, refused + "VOUT: terminal_mismatch, VA: terminal_mismatch, VB: terminal_mismatch"
            ),
            GRAPH_QUALIFIED_DIR: (0, ""),
        }
        for stamp, (code, stderr) in record_verdicts.items():
            path = PEX / "records" / stamp / "extract-only.json"
            cases.append((f"committed {stamp}", json.loads(path.read_text()), code, stderr))
        with tempfile.TemporaryDirectory() as tmp:
            for label, report, code, stderr in cases:
                with self.subTest(case=label):
                    path = Path(tmp) / "extract-only.json"
                    path.write_text(json.dumps(report))
                    rc = subprocess.run([sys.executable, "-I", str(PEX / "check_inputs.py"), "network", "--report", str(path)],
                                        capture_output=True, text=True)
                    self.assertEqual(rc.returncode, code, rc.stderr)
                    self.assertEqual(rc.stdout, "ok\n" if code == 0 else "")
                    self.assertEqual(rc.stderr, f"{stderr}\n" if stderr else "")

    def test_network_check_preserves_report_when_normalizing_written(self):
        from check_inputs import check_leg_networks

        report = copy.deepcopy(GRAPH_QUALIFIED)
        nets = report["extraction"]["resistance_graph"]["nets"]
        nets.append({"net": "VB", "network": {"written": ["legacy"], "fallback_reason": "terminal_mismatch"}})
        original = copy.deepcopy(report)
        with self.assertRaisesRegex(pexlib.PexNativeError, r"VB: terminal_mismatch$"):
            check_leg_networks(report)
        self.assertEqual(report, original)

    @staticmethod
    def _write_fake_pdk(root: Path, variant: str, ngspice_lib: str, sources: str | None) -> Path:
        pdk_dir = root / variant
        lib = pdk_dir / ngspice_lib
        lib.parent.mkdir(parents=True, exist_ok=True)
        lib.write_text("* fake ngspice lib\n")
        if sources is not None:
            (pdk_dir / "SOURCES").write_text(sources)
        return pdk_dir

    def test_run_sh_refuses_wrong_pdk_revision_before_creating_record_or_extracting(self):
        """Issue #614: an alternate PDK_ROOT with the right variant at a wrong
        open_pdks revision must be refused by run.sh before creating the record
        directory or invoking klt extraction."""
        pin = json.loads((pexlib.REPO_ROOT / "sim" / "pdk.json").read_text())
        wrong_rev = "c6d73a35f524070e85faff4a6a9eef49553ebc2b"
        stamp = f"__unit_test_pdk_gate_{os.getpid()}__"
        out_dir = PEX / "records" / stamp
        try:
            with tempfile.TemporaryDirectory() as tmp:
                tmp_path = Path(tmp)
                pdk_root = tmp_path / "pdk-root"
                self._write_fake_pdk(
                    pdk_root, pin["variant"], pin["ngspice_lib"], f"open_pdks {wrong_rev}\n"
                )
                bin_dir = tmp_path / "bin"
                bin_dir.mkdir()
                sentinel = tmp_path / "uvx-called"
                uvx_stub = bin_dir / "uvx"
                uvx_stub.write_text(
                    f"#!/usr/bin/env bash\necho called > {str(sentinel)!r}\nexit 0\n"
                )
                uvx_stub.chmod(0o755)

                env = {
                    **os.environ,
                    "PDK_ROOT": str(pdk_root),
                    "PDK": pin["variant"],
                    "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}",
                }
                env.pop("PEX_NATIVE_ALLOW_PDK_MISMATCH", None)
                rc = subprocess.run(
                    ["bash", str(PEX / "run.sh"), stamp],
                    capture_output=True,
                    text=True,
                    env=env,
                )
                self.assertEqual(rc.returncode, 1, rc.stderr)
                self.assertIn(wrong_rev, rc.stderr)
                self.assertIn(pin["open_pdks_commit"], rc.stderr)
                self.assertFalse(out_dir.exists(), "record directory must not be created on PDK mismatch")
                self.assertFalse(sentinel.exists(), "uvx/klt extraction must not run on PDK mismatch")
        finally:
            shutil.rmtree(out_dir, ignore_errors=True)

    def _run_sh_in_fixture(
        self,
        tmp_path: Path,
        requirements: str | None,
        *flags,
        in_tree=True,
        bind_gds=True,
        flavour_expected=None,
        raw_netlist=None,
        legacy_net=None,
        extra_graph_entries=(),
        six_device=False,
        stale_generated=False,
        corrupt_snapshot=False,
    ):
        """Run run.sh from `tmp_path/outside` against a stand-in checkout at
        `tmp_path/repo` holding only what the script reads up to `uvx`: sim/bin,
        sim/pex-native (records/ empty), scripts/ci, design/netlist, layout/bin,
        sim/pdk.json and a placeholder layout. `requirements` is the fixture's
        layout/requirements.txt text, or None to leave the file absent. `uvx` is
        a stub that records each argv (NUL-separated, one file per call) under
        `tmp_path/uvx-log` and writes the `-o` netlist. `stale_generated`
        makes the fixture's composed reference differ from its design netlists,
        leaving the digest-addressed snapshots alone; `corrupt_snapshot` alters
        the snapshot the GDS is bound to. Returns the completed
        process, the recorded argvs and the record directory run.sh would create."""
        repo = pexlib.REPO_ROOT
        fixture = tmp_path / "repo"
        ignore = shutil.ignore_patterns("__pycache__", "records", "tests")
        for d in ("sim/bin", "sim/pex-native", "scripts/ci", "design/netlist", "layout/bin"):
            shutil.copytree(repo / d, fixture / d, ignore=ignore)
        shutil.copy(repo / "sim" / "pdk.json", fixture / "sim" / "pdk.json")
        records = fixture / "sim" / "pex-native" / "records"
        records.mkdir()
        if requirements is not None:
            (fixture / "layout" / "requirements.txt").write_text(requirements)
        gds = fixture / "layout" / "bandgap-core" / "reports" / "fixture-layout" / "bandgap_core_routed.gds"
        gds.parent.mkdir(parents=True)
        (gds.parent.parent / "LATEST").write_text("fixture-layout")
        if flavour_expected is not None:
            (gds.parent / "flavour.json").write_text(json.dumps({"expected": flavour_expected}))
        if in_tree:
            gds.write_bytes(b"placeholder routed gds")
            if bind_gds:
                # The placeholder GDS is bound to the reference its stub
                # extraction matches: the committed eleven-device composed
                # reference, or with `six_device` the archived six-device one
                # (issue #315: which inventory a compare must find follows
                # the cell's pins, so both cells still run).
                bindings = fixture / "sim/pex-native/reference/gds-references.json"
                reference = (
                    pexlib.record_reference(PEX / "records/20261211-resistance-network")
                    if six_device
                    else pexlib.HERE / "reference" / "bandgap_core_composed.spice"
                )
                bindings.write_text(json.dumps({pexlib.sha256_file(gds): pexlib.sha256_file(reference)}))
                if corrupt_snapshot:
                    with (bindings.parent / f"{pexlib.sha256_file(reference)}.spice").open("a") as handle:
                        handle.write("* corrupted\n")
        if stale_generated:
            with (fixture / "sim/pex-native/reference/bandgap_core_composed.spice").open("a") as handle:
                handle.write("* stale\n")

        pin = json.loads((fixture / "sim" / "pdk.json").read_text())
        pdk_root = tmp_path / "pdk-root"
        self._write_fake_pdk(pdk_root, pin["variant"], pin["ngspice_lib"], f"open_pdks {pin['open_pdks_commit']}\n")

        log_dir = tmp_path / "uvx-log"
        bin_dir = tmp_path / "bin"
        log_dir.mkdir()
        bin_dir.mkdir()
        netlist = tmp_path / "extracted.spice"
        netlist.write_text(
            raw_netlist
            if raw_netlist is not None
            else extracted(SIX_PORTS if six_device else pexlib.ROUTED_PORTS)
        )
        graph_report = tmp_path / "extract-only.json"
        nets = [
            {
                "net": "VSS",
                "network": {"written": "legacy", "fallback_reason": "graph_too_large"},
            }
        ]
        for net in ("VA", "VB", "VBQ", "VOUT"):
            network = {"written": "reduced"}
            if net == legacy_net:
                network = {"written": "legacy", "fallback_reason": "terminal_mismatch"}
            nets.append({"net": net, "network": network})
        nets.extend(extra_graph_entries)
        graph_report.write_text(
            json.dumps({"extraction": {"resistance_graph": {"nets": nets}}})
        )
        uvx_stub = bin_dir / "uvx"
        uvx_stub.write_text(
            f"#!/usr/bin/env bash\n"
            f'printf \'%s\\0\' "$@" > {str(log_dir)!r}/"$(ls {str(log_dir)!r} | wc -l)"\n'
            f"while [[ $# -gt 0 ]]; do\n"
            f'  if [[ "$1" == -o ]]; then mkdir -p "$(dirname "$2")"; cp {str(netlist)!r} "$2"; fi\n'
            f"  shift\n"
            f"done\n"
            f"cat {str(graph_report)!r}\n"
            f"exit 0\n"
        )
        uvx_stub.chmod(0o755)

        stamp = "fixture-stamp"
        outside = tmp_path / "outside"
        outside.mkdir()
        env = {
            **os.environ,
            "PDK_ROOT": str(pdk_root),
            "PDK": pin["variant"],
            "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}",
        }
        env.pop("PEX_NATIVE_ALLOW_PDK_MISMATCH", None)
        rc = subprocess.run(
            ["bash", str(fixture / "sim" / "pex-native" / "run.sh"), stamp, *flags],
            capture_output=True,
            text=True,
            env=env,
            cwd=outside,
        )
        calls = [p.read_bytes().decode().split("\0")[:-1] for p in sorted(log_dir.iterdir())]
        return rc, calls, records / stamp

    def test_run_sh_forwards_graph_flags_to_both_extractions(self):
        flags = ("--resistance-graph", "--resistance-network")
        for selected in ((), flags[:1], flags):
            with self.subTest(selected=selected), tempfile.TemporaryDirectory() as tmp:
                rc, calls, record = self._run_sh_in_fixture(
                    Path(tmp),
                    "klayout-tools==0.10.0",
                    *selected,
                    flavour_expected={"nfet": 0, "pfet": 0},
                )
                self.assertEqual(rc.returncode, 0, rc.stderr)
                self.assertEqual(len(calls), 2)
                for argv in calls:
                    self.assertEqual(
                        [arg for arg in argv if arg in flags], list(selected)
                    )
                inputs = json.loads((record / "inputs.json").read_text())
                if selected:
                    for flag in selected:
                        self.assertIs(
                            inputs["extraction_flags"][flag[2:].replace("-", "_")], True
                        )
                else:
                    self.assertNotIn("extraction_flags", inputs)

    def test_graph_run_checks_raw_mos_wrappers_before_measuring(self):
        raw = extracted().replace(
            ".ENDS", "X$1 D G S B sky130_fd_pr__nfet_g5v0d10v5 L=2 W=3\n.ENDS"
        )
        for model, ok in (("g5v0d10v5", True), ("01v8", False)):
            with self.subTest(model=model), tempfile.TemporaryDirectory() as tmp:
                rc, calls, record = self._run_sh_in_fixture(
                    Path(tmp),
                    "klayout-tools==0.10.0",
                    "--resistance-graph",
                    "--resistance-network",
                    flavour_expected={"nfet": 1, "pfet": 0},
                    raw_netlist=raw.replace("g5v0d10v5", model),
                )
                if ok:
                    self.assertEqual(rc.returncode, 0, rc.stderr)
                    census = json.loads((record / "mos-flavour.json").read_text())
                    self.assertEqual(census["observed"], {"nfet": 1, "pfet": 0})
                    self.assertTrue(census["clean"])
                    self.assertEqual(len(calls), 2)
                else:
                    self.assertNotEqual(rc.returncode, 0)
                    self.assertIn("unexpected wrapper models", rc.stderr)
                    self.assertEqual(len(calls), 1)

    def test_network_fallback_on_resistor_leg_stops_before_batch(self):
        with tempfile.TemporaryDirectory() as tmp:
            rc, calls, _ = self._run_sh_in_fixture(
                Path(tmp),
                "klayout-tools==0.10.0",
                "--resistance-graph",
                "--resistance-network",
                flavour_expected={"nfet": 0, "pfet": 0},
                legacy_net="VB",
            )
            self.assertNotEqual(rc.returncode, 0)
            self.assertIn("VB: terminal_mismatch", rc.stderr)
            self.assertEqual(len(calls), 1)

    def test_malformed_graph_entries_stop_before_batch(self):
        reduced = {"written": "reduced"}
        cases = [
            ({"net": ["VSS"], "network": reduced}, "invalid resistance_graph.nets entry:"),
            ({"net": {"name": "VSS"}, "network": reduced}, "invalid resistance_graph.nets entry:"),
        ]
        for written in (["legacy"], {"mode": "legacy"}):
            cases.append((
                {"net": "VB", "network": {"written": written, "fallback_reason": "terminal_mismatch"}},
                "resistor-leg nets lack graph-derived resistance: VB: terminal_mismatch",
            ))
        for entry, diagnostic in cases:
            with self.subTest(entry=entry), tempfile.TemporaryDirectory() as tmp:
                rc, calls, _ = self._run_sh_in_fixture(
                    Path(tmp),
                    "klayout-tools==0.10.0",
                    "--resistance-graph",
                    "--resistance-network",
                    flavour_expected={"nfet": 0, "pfet": 0},
                    extra_graph_entries=[entry],
                )
                self.assertEqual(rc.returncode, 1, rc.stderr)
                self.assertIn(f"REFUSED: {diagnostic}", rc.stderr)
                self.assertNotIn("Traceback", rc.stderr)
                self.assertEqual(len(calls), 1)
                self.assertNotIn("--measure-command", calls[0])

    def test_graph_run_refuses_missing_flavour_before_extracting(self):
        """Issue #903: no flavour.json means no MOS census; refuse, don't skip."""
        with tempfile.TemporaryDirectory() as tmp:
            rc, calls, record = self._run_sh_in_fixture(
                Path(tmp), "klayout-tools==0.10.0", "--resistance-graph"
            )
            self.assertNotEqual(rc.returncode, 0)
            self.assertIn("layout record fixture-layout", rc.stderr)
            self.assertIn("flavour.json", rc.stderr)
            self.assertFalse(record.exists())
            self.assertEqual(calls, [])

    def test_unbound_gds_stops_before_extraction_or_submission(self):
        with tempfile.TemporaryDirectory() as tmp:
            rc, calls, record = self._run_sh_in_fixture(
                Path(tmp), "klayout-tools==0.10.0", bind_gds=False
            )
            self.assertNotEqual(rc.returncode, 0)
            self.assertIn("no schematic reference bound to GDS", rc.stderr)
            self.assertFalse(record.exists())
            self.assertEqual(calls, [])

    def test_run_sh_measures_pinned_snapshot_when_generated_reference_is_stale(self):
        """Issue #987: the run measures the digest-addressed snapshot bound to
        the GDS, so a generated reference that lags the design netlists does not
        stop it. The authoring check still reports that copy as stale."""
        with tempfile.TemporaryDirectory() as tmp:
            rc, calls, record = self._run_sh_in_fixture(
                Path(tmp), "klayout-tools==0.10.0", stale_generated=True
            )
            self.assertEqual(rc.returncode, 0, rc.stderr)
            self.assertEqual(len(calls), 2)
            ref = Path(calls[1][calls[1].index("--reference-netlist") + 1])
            digest = pexlib.sha256_file(ref)
            self.assertEqual(ref.name, f"{digest}.spice")
            self.assertEqual(digest, json.loads((record / "inputs.json").read_text())["reference_sha256"])
            check = subprocess.run(
                [sys.executable, "-I", str(Path(tmp) / "repo/sim/pex-native/compose_reference.py"), "--check"],
                capture_output=True,
                text=True,
            )
            self.assertEqual(check.returncode, 1, check.stderr)

    def test_invalid_reference_binding_stops_before_extraction_when_generated_is_stale(self):
        cases = (
            ({"bind_gds": False}, "no schematic reference bound to GDS"),
            ({"corrupt_snapshot": True}, "missing or corrupt reference snapshot"),
        )
        for options, diagnostic in cases:
            with self.subTest(**options), tempfile.TemporaryDirectory() as tmp:
                rc, calls, record = self._run_sh_in_fixture(
                    Path(tmp), "klayout-tools==0.10.0", stale_generated=True, **options
                )
                self.assertNotEqual(rc.returncode, 0)
                self.assertIn(diagnostic, rc.stderr)
                self.assertFalse(record.exists())
                self.assertEqual(calls, [])

    def test_run_sh_without_graph_does_not_need_flavour(self):
        with tempfile.TemporaryDirectory() as tmp:
            rc, calls, record = self._run_sh_in_fixture(Path(tmp), "klayout-tools==0.10.0")
            self.assertEqual(rc.returncode, 0, rc.stderr)
            self.assertFalse((record / "mos-flavour.json").exists())
            ref = Path(calls[1][calls[1].index("--reference-netlist") + 1])
            digest = pexlib.sha256_file(ref)
            self.assertEqual(digest, json.loads((record / "inputs.json").read_text())["reference_sha256"])
            expected = pexlib.HERE / "reference" / "bandgap_core_composed.spice"
            self.assertEqual(ref.read_bytes(), expected.read_bytes())

    def test_run_sh_still_runs_a_bound_six_device_cell(self):
        """Issue #315: a GDS bound to the archived six-device reference, whose
        extraction promotes no FL/FH, still passes the input checks -- the
        eleven-device inventory is demanded only of a level-flag cell."""
        with tempfile.TemporaryDirectory() as tmp:
            rc, calls, record = self._run_sh_in_fixture(
                Path(tmp), "klayout-tools==0.10.0", six_device=True
            )
            self.assertEqual(rc.returncode, 0, rc.stderr)
            ref = Path(calls[1][calls[1].index("--reference-netlist") + 1])
            expected = pexlib.record_reference(PEX / "records/20261211-resistance-network")
            self.assertEqual(ref.read_bytes(), expected.read_bytes())

    def test_run_sh_missing_layout_stops_before_extracting(self):
        with tempfile.TemporaryDirectory() as tmp:
            rc, calls, record = self._run_sh_in_fixture(
                Path(tmp), "klayout-tools==0.10.0", in_tree=False
            )
            self.assertNotEqual(rc.returncode, 0)
            self.assertIn("layout record fixture-layout", rc.stderr)
            self.assertFalse(record.exists())
            self.assertEqual(calls, [])

    def test_run_sh_takes_klt_pin_from_layout_requirements(self):
        """Issue #776: run.sh must read its klt pin from layout/requirements.txt
        once and pass that exact requirement to both `uvx --from` calls and the
        new record's `klt_pin`, in either pin form the file has used."""
        committed = (pexlib.REPO_ROOT / "layout" / "requirements.txt").read_text()
        comments = "".join(ln + "\n" for ln in committed.splitlines() if not ln.startswith("klayout-tools"))
        direct_ref = "klayout-tools @ git+https://github.com/2AMLogic/klayout-tools@acb0ae6c11e667eb93ee7de272d64298517f7fab"
        for pin in ("klayout-tools==9.9.9", direct_ref):
            with self.subTest(pin=pin), tempfile.TemporaryDirectory() as tmp:
                rc, calls, record = self._run_sh_in_fixture(Path(tmp), comments + pin + "\n")
                self.assertEqual(rc.returncode, 0, rc.stderr)
                self.assertEqual([argv[:3] for argv in calls], [["--from", pin, "klt"]] * 2, calls)
                self.assertEqual(json.loads((record / "inputs.json").read_text())["klt_pin"], pin)

    def test_run_sh_refuses_unresolved_klt_pin_before_creating_record_or_extracting(self):
        """Issue #776: a missing layout/requirements.txt, or one with no active
        klayout-tools requirement (commented out, or only a similarly named
        package), must stop run.sh with a diagnostic naming the file before
        `uvx` is invoked or the record directory is created."""
        cases = (
            ("file absent", None, "not found"),
            ("commented-out pin", "# klayout-tools==0.8.0\n", "no active klayout-tools requirement"),
            ("similarly named package", "klayout==0.9.0\nklayout-tools-extra==1.0\n", "no active klayout-tools requirement"),
        )
        for label, requirements, diagnostic in cases:
            with self.subTest(case=label), tempfile.TemporaryDirectory() as tmp:
                rc, calls, record = self._run_sh_in_fixture(Path(tmp), requirements)
                self.assertNotEqual(rc.returncode, 0, rc.stdout)
                self.assertIn("refusing:", rc.stderr)
                self.assertIn("layout/requirements.txt", rc.stderr)
                self.assertIn(diagnostic, rc.stderr)
                self.assertEqual(calls, [], "uvx must not be invoked")
                self.assertFalse(record.exists(), "record directory must not be created")
                self.assertEqual(list(record.parent.iterdir()), [])

    def test_run_sh_has_no_private_copy_of_the_shared_pin_reader(self):
        """Issue #778: the pin is read by `layout_common.klt_requirements_pin()`,
        the one reader the layout/bin harnesses share (issue #758), so a change
        in the pin's form reaches every consumer together; run.sh must not grow
        a regex of its own again (`re` was only ever imported here for that)."""
        source = (PEX / "run.sh").read_text()
        self.assertIn("layout_common.klt_requirements_pin(", source)
        self.assertNotRegex(source, r"\bre\.\w+\(")

    def test_run_sh_uses_shared_sha256_helper(self):
        source = (PEX / "run.sh").read_text()
        self.assertIn("from content_hash import sha256_file", source)
        self.assertNotIn("hashlib", source)

    def test_measure_command_enforces_pdk_revision_unless_overridden(self):
        """Issue #614: measure_command.py must refuse an alternate PDK_ROOT
        containing the right variant at the wrong open_pdks revision on both
        schematic and extracted sides before reaching batch_sim.collect, unless
        --allow-pdk-mismatch or PEX_NATIVE_ALLOW_PDK_MISMATCH=1 is given."""
        import batch_sim
        import io
        import measure_command
        import sim_common
        from contextlib import redirect_stdout

        cr = sim_common.load_corner_run()
        pin = cr.load_pin()
        wrong_rev = "c6d73a35f524070e85faff4a6a9eef49553ebc2b"

        bound_extracted = "\n".join(
            [
                f".SUBCKT {pexlib.TOP} {' '.join(pexlib.ROUTED_PORTS)}",
                "X$98 VOUT__t0 \\$7__t0 VSS__t24 sky130_fd_pr__res_high_po l=5 w=1",
                f".ENDS {pexlib.TOP}",
                "",
            ]
        )

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            wrong_root = tmp_path / "wrong-pdk"
            self._write_fake_pdk(
                wrong_root, pin["variant"], pin["ngspice_lib"], f"open_pdks {wrong_rev}\n"
            )
            pinned_root = tmp_path / "pinned-pdk"
            self._write_fake_pdk(
                pinned_root,
                pin["variant"],
                pin["ngspice_lib"],
                f"open_pdks {pin['open_pdks_commit']}\n",
            )
            sch_netlist = tmp_path / "ref.spice"
            sch_netlist.write_text(REF)
            ext_netlist = tmp_path / "ext.spice"
            ext_netlist.write_text(bound_extracted)
            art_dir = tmp_path / "artifacts"

            for side, net_path in (("schematic", sch_netlist), ("extracted", ext_netlist)):
                env = {
                    "PDK_ROOT": str(wrong_root),
                    "PDK": pin["variant"],
                    "KLT_PEX_SIDE": side,
                    "PEX_NATIVE_BACKEND": "batch",
                    "PEX_NATIVE_CORNERS": "tt:3.30",
                    "KLT_PEX_ARTIFACTS_DIR": str(art_dir),
                    "PEX_NATIVE_ALLOW_PDK_MISMATCH": "",
                }
                with mock.patch.dict(os.environ, env), mock.patch.object(
                    batch_sim, "collect"
                ) as collect_mock:
                    with self.assertRaisesRegex(cr.HarnessError, wrong_rev):
                        measure_command.main([str(net_path)])
                    collect_mock.assert_not_called()

            def fake_collect(groups):
                out = []
                for g in groups:
                    rep = {
                        "environment": {"remote": {"job_id": "fake-job"}},
                        "corners": [{"process": c.process, "measurements": []} for c in g.corners],
                    }
                    o = mock.Mock()
                    o.group = g
                    o.report = rep
                    out.append(o)
                return out

            # Explicit CLI override allows the mismatched install.
            override_env = {
                "PDK_ROOT": str(wrong_root),
                "PDK": pin["variant"],
                "KLT_PEX_SIDE": "extracted",
                "PEX_NATIVE_BACKEND": "batch",
                "PEX_NATIVE_CORNERS": "tt:3.30",
                "KLT_PEX_ARTIFACTS_DIR": str(art_dir / "override"),
                "PEX_NATIVE_ALLOW_PDK_MISMATCH": "",
            }
            with mock.patch.dict(os.environ, override_env), mock.patch.object(
                batch_sim, "collect", side_effect=fake_collect
            ) as collect_mock, redirect_stdout(io.StringIO()):
                self.assertEqual(
                    measure_command.main(["--allow-pdk-mismatch", str(ext_netlist)]), 0
                )
                self.assertEqual(collect_mock.call_count, 1)

            # Pinned install passes without any override.
            pinned_env = {
                **override_env,
                "PDK_ROOT": str(pinned_root),
                "KLT_PEX_ARTIFACTS_DIR": str(art_dir / "pinned"),
            }
            with mock.patch.dict(os.environ, pinned_env), mock.patch.object(
                batch_sim, "collect", side_effect=fake_collect
            ) as collect_mock, redirect_stdout(io.StringIO()):
                self.assertEqual(measure_command.main([str(ext_netlist)]), 0)
                self.assertEqual(collect_mock.call_count, 1)

    #: The committed PDK-bound record (issue #614) whose per-supply request
    #: the batch path must keep reproducing byte for byte.
    RECORD = PEX / "records" / "20261120-pdk-bound"
    COMMITTED = RECORD / "pex" / "measure" / "schematic" / "measure-schematic"

    @staticmethod
    def _fake_pdk(root: Path):
        """`(pin, cr.Pdk)` for a fake install of the pinned variant at the
        pinned open_pdks revision under `root`."""
        import sim_common

        cr = sim_common.load_corner_run()
        pin = cr.load_pin()
        pdk_dir = PexNative._write_fake_pdk(
            root, pin["variant"], pin["ngspice_lib"], f"open_pdks {pin['open_pdks_commit']}\n"
        )
        pdk = cr.Pdk(
            pin=pin, root=root, variant=pin["variant"], dir=pdk_dir,
            installed_commit=pin["open_pdks_commit"], lib_file=pdk_dir / pin["ngspice_lib"],
        )
        return pin, pdk

    @classmethod
    def _pinned_env(cls, root: Path, artifacts: Path) -> dict:
        """Every variable `measure_command.main()` reads, for the schematic
        side on the batch backend over the full declared matrix, against the
        fake pinned PDK under `root`."""
        pin, _ = cls._fake_pdk(root)
        return {
            "PDK_ROOT": str(root),
            "PDK": pin["variant"],
            "KLT_PEX_SIDE": "schematic",
            "PEX_NATIVE_BACKEND": "batch",
            "PEX_NATIVE_CORNERS": "",
            "PEX_NATIVE_CAPACITY_WAIT_S": "600",
            "PEX_NATIVE_ALLOW_PDK_MISMATCH": "",
            "KLT_PEX_ARTIFACTS_DIR": str(artifacts),
        }

    @staticmethod
    def _below_header(path: Path) -> list[str]:
        """A generated deck/netlist without its `* ...` provenance lines."""
        return [ln for ln in path.read_text().splitlines() if not ln.startswith("* ")]

    def test_measure_batch_groups_match_committed_record(self):
        """Issue #771: the batch path builds its groups with
        `batch_sim.build_groups()`. Each supply's `request.json` must stay
        byte-identical to the committed PDK-bound record's, and its
        `netlist.cir` identical below the generated-by header line."""
        import batch_sim
        import io
        import measure_command
        from contextlib import redirect_stdout

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            netlist = pexlib.record_reference(self.RECORD)
            env = self._pinned_env(tmp_path, tmp_path / "artifacts")
            with mock.patch.dict(os.environ, env), mock.patch.object(
                batch_sim, "collect", return_value=[]
            ) as collect_mock, redirect_stdout(io.StringIO()):
                self.assertEqual(measure_command.main([str(netlist)]), 0)
            groups = collect_mock.call_args[0][0]
            self.assertEqual([g.dir.name for g in groups], ["v2.97", "v3.30", "v3.63"])
            self.assertEqual(
                [c.id for c in groups[1].corners], [f"{p}_27c_3.30v" for p in pexlib.PROCESSES]
            )
            for g in groups:
                with self.subTest(supply=g.supply_v):
                    committed = self.COMMITTED / g.dir.name
                    self.assertEqual(g.request_path.read_text(), (committed / "request.json").read_text())
                    self.assertEqual(
                        self._below_header(g.netlist_path), self._below_header(committed / "netlist.cir")
                    )

    def test_measure_batch_replays_the_retained_fleet_reports_into_the_recorded_document(self):
        """Issue #933: a klt corner's measurements are decoded in one place
        (`batch_sim.corner_values()`, shared with the corner-run, custom-bench
        and Monte Carlo consumers). Replay the committed record's six retained
        request/report pairs -- three supplies x two sides -- with `collect`
        returning the saved reports and no fleet: each side's measurement
        document must carry exactly the value and pass/fail status klt pex
        recorded for every corner and observable in `pex-stdout.json`'s
        `delta` rows, in the record's corner order."""
        import batch_sim
        import io
        import measure_command
        from contextlib import redirect_stderr, redirect_stdout

        recorded = json.loads((self.RECORD / "pex-stdout.json").read_text())["delta"]
        corner_order = list(dict.fromkeys(d["corner_id"] for d in recorded))
        self.assertEqual(len(corner_order), len(pexlib.PROCESSES) * len(pexlib.SUPPLIES))
        for side, netlist in (("schematic", pexlib.record_reference(self.RECORD)),
                              ("extracted", self.RECORD / "pex-netlist.spice")):
            with self.subTest(side=side):
                expected = {
                    (d["corner_id"], d["spec_row"]): (d[f"{side}_value"], d[f"{side}_status"])
                    for d in recorded
                }
                saved = self.RECORD / "pex" / "measure" / side / f"measure-{side}"

                def replay(groups):
                    outs = []
                    for g in groups:
                        rep = json.loads((saved / g.dir.name / "klt-report.json").read_text())
                        self.assertEqual(
                            g.request, json.loads((saved / g.dir.name / "request.json").read_text()),
                            f"{side} {g.dir.name}: the rebuilt request is not the saved one")
                        outs.append(batch_sim.GroupOutcome(g, "t0", "t1", 1.0, 0, rep, None, "", None))
                    return outs

                with tempfile.TemporaryDirectory() as tmp:
                    tmp_path = Path(tmp)
                    env = self._pinned_env(tmp_path, tmp_path / "artifacts")
                    env["KLT_PEX_SIDE"] = side
                    out, err = io.StringIO(), io.StringIO()
                    with mock.patch.dict(os.environ, env), mock.patch.object(
                        batch_sim, "collect", side_effect=replay
                    ), redirect_stdout(out), redirect_stderr(err):
                        self.assertEqual(measure_command.main([str(netlist)]), 0)
                doc = json.loads(out.getvalue())
                self.assertEqual([c["corner_id"] for c in doc["corners"]], corner_order)
                self.assertFalse(any(c.get("error") for c in doc["corners"]))
                got = {
                    (c["corner_id"], m["name"]): (m["value"], m["status"])
                    for c in doc["corners"] for m in c["measurements"]
                }
                self.assertEqual(len(got), len(recorded))
                self.assertEqual(got, expected)

    def test_doc_corner_grades_like_corner_run(self):
        """Issue #771: limit grading is `corner-run.evaluate_measurements()`
        mapped onto klt pex's pass|fail|error: a value on the window edge is
        `pass`, just outside it `fail`, a missing measurement `error`; the
        corner-level `error` string is passed through."""
        import measure_command
        import sim_common

        cr = sim_common.load_corner_run()
        exp = cr.load_experiment(pexlib.EXPERIMENT_JSON.parent)
        names = [m.name for m in exp.measurements]
        good = {"vref_27": 1.2, "vref_min": 1.176, "vref_max": 1.224, "tc_ppm": 50.0, "n_temp_points": 16}

        def statuses(values):
            return [m["status"] for m in measure_command.doc_corner(exp, "c", values)["measurements"]]

        edge = measure_command.doc_corner(exp, "tt_27c_3.30v", good)
        self.assertEqual([m["name"] for m in edge["measurements"]], names)
        self.assertEqual([m["value"] for m in edge["measurements"]], [good[n] for n in names])
        self.assertEqual(statuses(good), ["pass"] * 5)
        self.assertNotIn("error", edge)
        self.assertEqual(
            statuses({**good, "vref_min": 1.1759, "vref_max": 1.2241, "tc_ppm": 50.1, "n_temp_points": 15}),
            ["pass", "fail", "fail", "fail", "fail"],
        )
        partial = measure_command.doc_corner(exp, "c", {"vref_max": 1.2}, error="ngspice exit 1")
        self.assertEqual([m["status"] for m in partial["measurements"]], ["error", "error", "pass", "error", "error"])
        self.assertEqual([m["value"] for m in partial["measurements"]], [None, None, 1.2, None, None])
        self.assertEqual(partial["error"], "ngspice exit 1")

    def test_measure_local_runs_corner_run_deck_through_sim_common(self):
        """Issue #771: the local debug probe builds its deck with
        `corner-run.build_deck()` over `pexlib.dut_body()` and runs it through
        `sim_common.run_ngspice()`; the `meas_*` lines are read by
        `corner-run.parse_measurements()` and the log kept in the workdir."""
        import measure_command
        import sim_common

        cr = sim_common.load_corner_run()
        exp = cr.load_experiment(pexlib.EXPERIMENT_JSON.parent)
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            _, pdk = self._fake_pdk(tmp_path)
            block = pexlib.side_block("schematic", pexlib.record_reference(self.RECORD).read_text())
            work = tmp_path / "probe"
            log = "noise\nmeas_vref_27 =   1.200000e+00\nmeas_tc_ppm = -3.4e+01\ntrailing\n"
            with mock.patch.object(
                sim_common, "run_ngspice", return_value=(log, 0, False)
            ) as run_mock:
                values, rc = measure_command.measure_local(exp, block, ("tt", 3.3), pdk, work)
            self.assertEqual((values, rc), ({"vref_27": 1.2, "tc_ppm": -34.0}, 0))
            self.assertEqual((work / "ngspice.log").read_text(), log)

            run_dir, name, deck, timeout = run_mock.call_args[0]
            self.assertEqual((run_dir, name, timeout), (work, "deck", measure_command.LOCAL_TIMEOUT_S))
            self.assertEqual(
                deck, cr.build_deck(exp, pdk, cr.Corner("tt", 27.0, 3.3), pexlib.dut_body(block) + [""])
            )
            lines = deck.splitlines()
            self.assertIn(f'.lib "{pdk.lib_file}" tt', lines)
            self.assertIn(".temp 27", lines)
            # the DUT is the same body the batch path ships to the fleet
            self.assertIn("\n".join(pexlib.dut_body(block)), (self.COMMITTED / "v3.30" / "netlist.cir").read_text())

    def test_measure_local_timeout_is_an_error_not_a_partial_doc(self):
        """A harness timeout raises (exit 1 through `__main__`) instead of
        coming back as rc -1, which would print an all-`error` document and
        exit 0 -- the raw `subprocess.run(timeout=...)` raised too."""
        import measure_command
        import sim_common

        cr = sim_common.load_corner_run()
        exp = cr.load_experiment(pexlib.EXPERIMENT_JSON.parent)
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            _, pdk = self._fake_pdk(tmp_path)
            with mock.patch.object(sim_common, "run_ngspice", return_value=("", -1, True)):
                with self.assertRaisesRegex(pexlib.PexNativeError, "timed out"):
                    measure_command.measure_local(exp, extracted(), ("tt", 3.3), pdk, tmp_path / "probe")


FIXTURE = """X$1 VB__t0 n1__t0 VSS__t1 res_high_po r=50 L=5U W=1U
X$2 n1__t1 VBQ__t0 VSS__t2 res_high_po r=50 L=5U W=1U
X$3 VOUT__t0 VA__t0 VSS__t3 res_high_po r=100 L=0.5U W=1U
X$4 VOUT__t1 VB__t1 VSS__t4 res_high_po r=100 L=0.5U W=1U
R_n1_t0 n1__t0 n1 10
R_n1_t1 n1__t1 n1 10
RVB_t0 VB__t0 VB 5
RVB_t1 VB__t1 VB 6
RVBQ_t0 VBQ__t0 VBQ 3
RVOUT_t0 VOUT__t0 VOUT 1
RVOUT_t1 VOUT__t1 VOUT 4
RVA_t0 VA__t0 VA 2
RMOS_t0 M__t0 VB 7
"""
PROBE_LOG = """v(vref) = 1.200000e+00
v(xbg.va_int) = 8.045000e-01
v(xbg.vb_int) = 1.100000e+00
v(xbg.vbq_int) = 6.580000e-01
"""
VARIANTS = ["schematic", "extracted", "extracted_model_R", "array_parasitics_only", "no_parasitics"]


def fake_pdk():
    return mock.Mock(variant="sky130A", lib_file="/fake/pdk/sky130.lib.spice")


class AttributeDelta(unittest.TestCase):
    """issue #486: `attribute_delta.py` resistor-only analysis and netlist ablations."""

    def setUp(self):
        import attribute_delta

        self.ad = attribute_delta

    def test_leg_sums_on_tiny_fixture(self):
        a = self.ad.analyse_legs(FIXTURE)
        self.assertEqual((a["n_device_cards"], a["n_r_cards"]), (4, 9))
        r1, r2a, r2b = (a["legs"][n] for n in ("R1", "R2A", "R2B"))
        self.assertAlmostEqual(r1["device_sum_ohm"], 100.0)
        self.assertAlmostEqual(r1["extracted_ohm"], 128.0)  # 100 + 2x10 link + 5 (VB arm) + 3 (VBQ arm)
        self.assertAlmostEqual(r1["internal_link_parasitic_ohm"], 20.0)
        self.assertAlmostEqual(r1["pin_net_and_other_ohm"], 8.0)
        self.assertAlmostEqual(r2a["extracted_ohm"], 103.0)
        self.assertAlmostEqual(r2b["extracted_ohm"], 110.0)  # the dangling MOS arm on VB carries no current
        self.assertAlmostEqual(a["K_device"], 1.0)
        self.assertEqual(a["link"]["n_links"], 1)
        self.assertAlmostEqual(a["link"]["median_ohm"], 20.0)

    def test_committed_pilot_counts(self):
        a = self.ad.analyse_legs((self.ad.DEFAULT_RECORD / "extracted.spice").read_text())
        self.assertEqual((a["n_device_cards"], a["n_r_cards"]), (145, 800))
        self.assertEqual({n: v["n_units"] for n, v in a["legs"].items()}, {"R1": 7, "R2A": 69, "R2B": 69})
        self.assertAlmostEqual(a["legs"]["R1"]["device_sum_ohm"], 14026.89, places=1)
        self.assertEqual(a["link"]["n_links"], 142)

    def test_short_parasitics_selects_array_stars(self):
        none_left = self.ad._short_parasitics(FIXTURE, None)
        self.assertIn("RMOS_t0 M__t0 VB 1m", none_left)
        self.assertIn("R_n1_t0 n1__t0 n1 1m", none_left)
        array_only = self.ad._short_parasitics(FIXTURE, True)
        self.assertIn("RMOS_t0 M__t0 VB 1m", array_only)
        self.assertIn("R_n1_t0 n1__t0 n1 10", array_only)
        self.assertIn("RVB_t0 VB__t0 VB 5", array_only)  # touches a resistor terminal: kept
        self.assertIn("X$1 VB__t0", array_only)  # device cards untouched

    def test_model_resistors_keeps_geometry(self):
        out = self.ad._model_resistors(FIXTURE)
        self.assertIn("XRM$1 VB__t0 n1__t0 VSS__t1 sky130_fd_pr__res_high_po W=1 L=5 mult=1 m=1", out)
        self.assertIn("XRM$3 VOUT__t0 VA__t0 VSS__t3 sky130_fd_pr__res_high_po W=1 L=0.5 mult=1 m=1", out)

    def test_probe_block_parses_probe_nodes_and_dvbe(self):
        """issue #746: the shared single-corner probe helper maps ngspice's
        `print v(<node>)` lines through PROBE_NODES and adds dVBE."""
        with mock.patch.object(self.ad, "_run_ngspice", return_value=PROBE_LOG) as run:
            vals = self.ad.probe_block(extracted(), fake_pdk(), Path("wd") / "t", "t")
        deck, workdir = run.call_args.args
        self.assertEqual((deck.count("print v("), workdir), (4, Path("wd") / "t"))
        self.assertIn("print v(xbg.va_int)", deck)
        self.assertEqual(set(vals), {"VREF", "VA", "VB", "VBQ", "dVBE"})
        self.assertAlmostEqual(vals["VREF"], 1.2)
        self.assertAlmostEqual(vals["VA"], 0.8045)
        self.assertAlmostEqual(vals["VB"], 1.1)
        self.assertAlmostEqual(vals["VBQ"], 0.658)
        self.assertAlmostEqual(vals["dVBE"], 1.1 - 0.658)

    def test_probe_block_missing_node_raises_with_log_tail(self):
        log = "v(vref) = 1.200000e+00\nError: there aren't any circuits defined.\n"
        with mock.patch.object(self.ad, "_run_ngspice", return_value=log):
            with self.assertRaisesRegex(
                RuntimeError,
                r"(?s)probe t: missing nodes, got \{'VREF': 1\.2\}.*Error: there aren't any circuits defined\.",
            ):
                self.ad.probe_block(extracted(), fake_pdk(), Path("wd"), "t")

    def test_run_probe_probes_each_variant_under_its_own_name(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(
            self.ad, "resolve_pdk", return_value=fake_pdk()
        ), mock.patch.object(
            self.ad, "probe_block", side_effect=lambda block, pdk, workdir, name: {"VREF": name}
        ) as probe:
            root = Path(tmp)
            res = self.ad.run_probe(self.ad.DEFAULT_RECORD, root)
        self.assertEqual(list(res), VARIANTS)
        self.assertIn("XMPC2 NG NG NC1", probe.call_args_list[0].args[0])
        self.assertEqual([c.args[2:] for c in probe.call_args_list], [(root / n, n) for n in VARIANTS])
        self.assertIn("XRM$", probe.call_args_list[2].args[0])  # extracted_model_R: PDK-model resistors
        self.assertNotIn("XRM$", probe.call_args_list[1].args[0])  # extracted: fixed-R cards

    def test_preparing_variants_does_not_load_measure_command(self):
        script = (
            "import json, sys\n"
            f"sys.path.insert(0, {str(PEX)!r})\n"
            "import attribute_delta as ad\n"
            "assert not hasattr(ad, 'side_block')\n"
            "ext = (ad.DEFAULT_RECORD / 'extracted.spice').read_text()\n"
            "ref = ad.pexlib.record_reference(ad.DEFAULT_RECORD).read_text()\n"
            "vs = ad.variants(ext, ref)\n"
            "for blk in vs.values():\n"
            "    ad.probe_deck(blk, '/fake/pdk/sky130.lib.spice')\n"
            "print(json.dumps({'variants': list(vs), 'loaded': sorted(sys.modules)}))\n"
        )
        proc = subprocess.run([sys.executable, "-I", "-c", script], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertEqual(data["variants"], VARIANTS)
        loaded = set(data["loaded"])
        for forbidden in ("measure_command", "sim_common", "batch_sim"):
            self.assertNotIn(forbidden, loaded)


NET_FIXTURE = """.SUBCKT bandgap_core_routed D1 D2 FH FL GDRV NE NG PN TAIL VA VB VBQ VDD VOUT VSS
X$1 VOUT__t0 \\$5__t0 VSS__t1 sky130_fd_pr__res_high_po l=5 w=1
X$2 \\$5__t1 VA__t0 VSS__t2 sky130_fd_pr__res_high_po l=5 w=1
X$3 VSS__t3 VSS__t4 VA__t1 sky130_fd_pr__pnp_05v5_W0p68L0p68
X$4 GDRV__t0 VDD__t0 VOUT__t1 VSS__t5 sky130_fd_pr__pfet_g5v0d10v5 L=2 W=8
R_5_t0 \\$5__t0 \\$5 100
R_5_t1 \\$5__t1 \\$5 100
RVA_g0 VA__t0 VA__t1 40
RVOUT_g0 VOUT__t0 VOUT__t1 7
RGDRV_t0 GDRV__t0 GDRV 3
C_5 \\$5 vsubs 1e-15
CVA VA vsubs 2e-15
Rvsubs_dctie vsubs 0 1e+12
.ENDS bandgap_core_routed
"""

GRAPH_RECORD = PEX / "records" / "20261227-192431-333be490"


class AttributeNets(unittest.TestCase):
    """issue #990: `attribute_nets.py` net groups, contraction and the what-if variants."""

    def setUp(self):
        import attribute_nets

        self.an = attribute_nets
        self.text = (GRAPH_RECORD / "extracted.spice").read_text()

    def test_groups_partition_every_parasitic_net(self):
        groups = self.an.classify(self.text)
        self.assertEqual({g: len(n) for g, n in groups.items()},
                         {"R1_links": 6, "R2A_links": 68, "R2B_links": 68, "VB": 1, "VBQ": 1, "VA": 1, "VOUT": 1,
                          "VDD": 1, "VSS": 1, "amp": 4, "GDRV": 1, "injector": 5})
        self.assertEqual((len(groups["R1_links"]), len(groups["R2A_links"]), len(groups["R2B_links"])), (6, 68, 68))
        every = [n for ns in groups.values() for n in ns]
        self.assertEqual(len(every), 158)
        self.assertEqual(len(set(every)), 158)
        self.assertEqual(set(groups["amp"]), {"D1", "D2", "PN", "TAIL"})
        self.assertIn("$179", groups["injector"])
        self.assertEqual(sum(1 for _n, a, _b, _v in self.an.parasitic_cards(self.text)), 2434)

    def test_link_totals_and_leg_pin_pairs_on_committed_record(self):
        out = self.an.run_groups(self.text)
        self.assertAlmostEqual(out["legs"]["R1_links"]["link_ohm_total"], 2435.7, places=1)
        self.assertAlmostEqual(out["legs"]["R2A_links"]["link_ohm_total"], 28127.0, places=1)
        self.assertAlmostEqual(out["legs"]["R2B_links"]["link_ohm_total"], 27973.9, places=1)
        self.assertEqual(out["legs"]["R1_links"]["n_nets"], 6)
        vb = out["legs"]["VB"]["pairs"][0]
        self.assertEqual(vb["units"], ["X$231", "X$241"])  # R2B's last unit and R1's first unit
        self.assertAlmostEqual(vb["ohm"], 453.45, places=2)
        self.assertAlmostEqual(out["legs"]["VOUT"]["pairs"][0]["ohm"], 435.49, places=2)

    def test_leg_pin_pair_equals_extractor_pair_matrix(self):
        """The effective R from the written cards equals the extractor's
        `pair_resistance_ohm` entry at the named terminal indices (the matrix
        is indexed like `terminals`, not like the SPICE `__t<n>` suffix)."""
        report = json.loads((GRAPH_RECORD / "extract-only.json").read_text())
        nets = {n["net"].replace("\\", ""): n for n in report["extraction"]["resistance_graph"]["nets"]}
        pairs = self.an.leg_pairs(self.text, self.an.classify(self.text))
        # pin -> SPICE node -> index into that net's `terminals`
        for pin, a, b, at_a, at_b, ohm in (
                ("VB", "VB__t8", "VB__t9", "device@189.6650,24.7000", "device@259.9900,49.3000", 453.45),
                ("VOUT", "VOUT__t0", "VOUT__t7", "device@64.8250,1.3000", "device@74.6450,1.3000", 435.49)):
            terminals, matrix = nets[pin]["terminals"], nets[pin]["pair_resistance_ohm"]
            self.assertEqual(pairs[pin]["resistor_nodes"], [a, b])
            self.assertEqual(pairs[pin]["pairs"][0]["ohm"], ohm)
            self.assertAlmostEqual(matrix[terminals.index(at_a)][terminals.index(at_b)], ohm, places=2)
        # one resistor terminal and eight emitters (all via landings): each
        # pair is a matrix entry, the tied-group figure is not
        for pin, at, tied, lo, hi in (("VA", "device@194.9850,24.7000", 336.9, 345, 348),
                                      ("VBQ", "device@269.8100,51.9000", 246.0, 253, 262)):
            terminals, matrix = nets[pin]["terminals"], nets[pin]["pair_resistance_ohm"]
            row = matrix[terminals.index(at)]
            entries = sorted(row[i] for i, t in enumerate(terminals) if t.startswith("via@"))
            group = pairs[pin]["emitter_group"]
            self.assertEqual(len(group["nodes"]), 8)
            self.assertEqual(len(entries), 8)
            for mine, theirs in zip(sorted(group["pair_ohm"]), entries):
                self.assertAlmostEqual(mine, theirs, places=2)
            self.assertTrue(lo - 0.5 < entries[0] <= entries[-1] < hi + 0.5, entries)
            self.assertAlmostEqual(group["tied_ohm"], tied, places=1)
            self.assertNotIn(group["tied_ohm"], {round(v, 2) for r in matrix for v in r if v})

    def test_contract_merges_terminals_into_the_hub_and_keeps_devices(self):
        out = self.an.contract(NET_FIXTURE, {"$5"})
        self.assertNotIn("R_5_t0", out)
        self.assertIn("X$1 VOUT__t0 \\$5 VSS__t1 sky130_fd_pr__res_high_po l=5 w=1", out)
        self.assertIn("X$2 \\$5 VA__t0 VSS__t2 sky130_fd_pr__res_high_po l=5 w=1", out)
        self.assertIn("RVA_g0 VA__t0 VA__t1 40", out)  # another net's cards stay
        self.assertIn("C_5 \\$5 vsubs 1e-15", out)
        self.assertIn("Rvsubs_dctie vsubs 0 1e+12", out)
        out = self.an.contract(NET_FIXTURE, {"VA"})
        self.assertIn("X$2 \\$5__t1 VA VSS__t2 sky130_fd_pr__res_high_po l=5 w=1", out)
        self.assertIn("X$3 VSS__t3 VSS__t4 VA sky130_fd_pr__pnp_05v5_W0p68L0p68", out)
        self.assertNotIn("RVA_g0", out)
        self.assertIn("R_5_t0 \\$5__t0 \\$5 100", out)

    def test_contract_passes_through_the_shared_translator(self):
        block = pexlib.side_block("extracted", self.an.contract(NET_FIXTURE, {"$5", "VA"}))
        self.assertIn("X$1 VOUT__t0 \\$5 VSS__t1 sky130_fd_pr__res_high_po l=5 w=1", block)
        self.assertIn("CVA VA VSS 2e-15", block)  # the translator's substrate tie rename still applies

    def test_variants_move_both_r2_legs_links_together(self):
        table = self.an.variants(self.text)
        groups = self.an.classify(self.text)
        self.assertEqual(table["no:R2_links"]["contract"], set(groups["R2A_links"]) | set(groups["R2B_links"]))
        self.assertEqual(len(table["only:links"]["contract"]), 158 - 142)
        self.assertEqual(len(table["none"]["contract"]), 158)
        self.assertEqual(table["full"], {"contract": set(), "scale": {}})
        self.assertEqual(len(table["no:rest"]["contract"]), 10)
        self.assertEqual(len(table["only:R2_links"]["contract"]), 22)
        self.assertNotIn("R2A_links", table)  # never one leg alone: the loop senses their difference

    def test_scale_variants_rescale_only_the_named_groups(self):
        p = self.an.plan(self.text, "scale:links=0.5")
        self.assertEqual((len(p["contract"]), len(p["scale"]), set(p["scale"].values())), (0, 142, {0.5}))
        out = self.an.build(NET_FIXTURE, {"contract": set(), "scale": {"$5": 0.5, "VA": 0.2}})
        self.assertIn("R_5_t0 \\$5__t0 \\$5 50", out)
        self.assertIn("RVA_g0 VA__t0 VA__t1 8", out)
        self.assertIn("RVOUT_g0 VOUT__t0 VOUT__t1 7", out)
        p = self.an.plan(self.text, "scale:links=0.1+legpins=0.2")
        self.assertEqual((len(p["scale"]), sum(1 for f in p["scale"].values() if f == 0.1)), (146, 142))
        with self.assertRaises(pexlib.PexNativeError):
            self.an.plan(self.text, "scale:bogus=1")
        with self.assertRaises(pexlib.PexNativeError):
            self.an.plan(self.text, "no:bogus")

    def test_nominal_rejects_mismatched_pdk_before_probing(self):
        cr = self.an.sim_common.load_corner_run()
        pin = cr.load_pin()
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(self.an.ad, "probe_block") as probe:
            PexNative._write_fake_pdk(Path(tmp), pin["variant"], pin["ngspice_lib"], "open_pdks other\n")
            with mock.patch.dict(os.environ, {"PDK_ROOT": tmp, "PDK": pin["variant"]}):
                with self.assertRaisesRegex(cr.HarnessError, "open_pdks other"):
                    self.an.run_nominal(GRAPH_RECORD, ["schematic"])
            probe.assert_not_called()

    def test_local_probes_reject_same_revision_wrong_variant(self):
        pin = self.an.sim_common.load_corner_run().load_pin()
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.use_sweep_test_pdk(root)
        PexNative._write_fake_pdk(root, "sky130B", pin["ngspice_lib"], f"open_pdks {pin['open_pdks_commit']}\n")
        with mock.patch.dict(os.environ, {"PDK": "sky130B"}), \
                mock.patch("shutil.which", return_value="/fake/ngspice"), \
                mock.patch.object(self.an.ad, "probe_block") as nominal, \
                mock.patch.object(self.an.sim_common, "run_ngspice") as bench:
            for run, args in ((self.an.run_nominal, ()), (self.an.run_bench, (("tt", 3.3),))):
                with self.subTest(run=run.__name__), self.assertRaisesRegex(
                    pexlib.PexNativeError, "expected PDK sky130A, found sky130B"
                ):
                    run(GRAPH_RECORD, ["schematic"], *args)
            nominal.assert_not_called()
            bench.assert_not_called()

    def test_run_nominal_probes_schematic_then_variants_after_validating_names(self):
        with mock.patch.object(self.an.sim_common, "check_pdk_and_ngspice", return_value=fake_pdk()), \
                mock.patch.object(self.an.ad, "probe_block", side_effect=lambda block, pdk, workdir, name, corner:
                                  {"VREF": 1.0 + 0.001 * len(block)}) as probe:
            with self.assertRaises(pexlib.PexNativeError):
                self.an.run_nominal(GRAPH_RECORD, ["full", "no:bogus"])
            probe.assert_not_called()
            res = self.an.run_nominal(GRAPH_RECORD, ["scale:links=0.5", "no:R1_links", "no:R1_links"])
            cold = self.an.run_nominal(GRAPH_RECORD, ["full"], ("tt", -40.0, 3.30))
        self.assertEqual(cold["corner"], {"process": "tt", "temp_c": -40.0, "supply_v": 3.30})
        self.assertEqual(probe.call_args.args[-1], ("tt", -40.0, 3.30))
        self.assertEqual(list(res["results"]), ["schematic", "scale:links=0.5", "no:R1_links"])
        self.assertEqual(res["corner"], {"process": "tt", "temp_c": 27.0, "supply_v": 3.30})
        self.assertIsNone(res["results"]["schematic"]["variant_sha256"])
        self.assertEqual(len(res["results"]["no:R1_links"]["contracted_nets"]), 6)
        self.assertEqual(res["results"]["scale:links=0.5"]["contracted_nets"], [])
        self.assertLess(res["results"]["no:R1_links"]["variant_sha256"], "g")  # a sha256 hex digest
        blocks = [c.args[0] for c in probe.call_args_list]
        self.assertIn(".param n_r1=7", blocks[0])  # the schematic side keeps the reference's params
        self.assertNotIn(".param n_r1=7", blocks[1])

    def test_md_nominal_prints_signed_shifts(self):
        md = self.an.md_nominal({"results": {
            "schematic": {"VREF": 1.21, "contracted_nets": []},
            "full": {"VREF": 1.2268, "contracted_nets": []},
            "no:VB": {"VREF": 1.2334, "contracted_nets": ["VB"]},
            "scale:links=0.5": {"VREF": 1.214, "contracted_nets": []},
        }})
        self.assertIn("| `full` | 0 nets | 1.226800 | +16.800 | +0.000 |", md)
        self.assertIn("| `no:VB` | 1 nets | 1.233400 | +23.400 | +6.600 |", md)
        self.assertIn("| `scale:links=0.5` | none (cards rescaled) | 1.214000 | +4.000 | -12.800 |", md)
        subset = self.an.md_nominal({"results": {"schematic": {"VREF": 1.21}, "none": {
            "VREF": 1.21, "contracted_nets": []}}})
        self.assertIn("| `none` | 0 nets | 1.210000 | +0.000 | — |", subset)

    def test_md_sweep_ranges_each_observable_against_the_schematic_variant(self):
        """Directory labels from an older sweep (`no_R2_links`) read as the
        variant name (`no:R2_links`)."""
        md = self.an.md_sweep({"corners": {
            "schematic": {"tt_27c_3.30v": {"vref_27": 1.2103, "vref_min": 1.1865, "vref_max": 1.2169},
                          "ss_27c_3.30v": {"vref_27": 1.2107, "vref_min": 1.1868, "vref_max": 1.2175}},
            "full": {"tt_27c_3.30v": {"vref_27": 1.2272, "vref_min": 1.2075, "vref_max": 1.2316},
                     "ss_27c_3.30v": {"vref_27": 1.2276, "vref_min": 1.2078, "vref_max": 1.2322}},
            "no_R2_links": {"tt_27c_3.30v": {"vref_27": 1.1246, "vref_min": 1.11, "vref_max": 1.13},
                            "ss_27c_3.30v": {"vref_27": 1.1250, "vref_min": 1.1103, "vref_max": 1.1306}},
        }})
        self.assertIn("| `full` | +16.900 … +16.900 | +21.000 … +21.000 | +14.700 … +14.700 |", md)
        self.assertIn("| `no:R2_links` | -85.700 … -85.700 | -76.500 … -76.500 | -86.900 … -86.900 |", md)
        self.assertIn("| `no:R2_links` | 1.124600 | 1.110000 | 1.130000 | -85.700 / -76.500 / -86.900 | "
                      "-102.600 / -97.500 / -101.600 |", md)
        self.assertEqual(self.an._variant_name("scale_links_0.5"), "scale_links_0.5")
        self.assertIn("| tt_27c_3.30v | vref_min | 1.186500 | 1.207500 | 1.176–1.224 PASS | +21.000 | 10 FAIL |", md)

    def test_md_sweep_heads_the_tt_table_with_the_swept_supply(self):
        row = {"vref_27": 1.21, "vref_min": 1.19, "vref_max": 1.22}
        md = self.an.md_sweep({"corners": {"schematic": {"tt_27c_2.97v": row}, "full": {"tt_27c_2.97v": row}}})
        self.assertIn("tt / 2.97 V vref_27", md)
        self.assertNotIn("3.30", md)

    def test_bench_renders_selected_process_and_individual_net(self):
        row = {"vref_27": 1.21, "vref_min": 1.19, "vref_max": 1.22}
        md = self.an.render({"corner": {"process": "ss", "temp_c": 27.0, "supply_v": 3.3},
                             "results": {"schematic": row, "no:VB": dict(row, vref_27=1.22)}})
        self.assertIn("| `no:VB` | +10.000 … +10.000 |", md)
        self.assertIn("ss / 3.30 V vref_27", md)
        self.assertIn("| `no:VB` | 1.220000 |", md)

    def test_sampled_benches_compare_at_full_extrema_and_reproduce_controls(self):
        records = GRAPH_RECORD.parent
        baseline = json.loads((GRAPH_RECORD / "graded-deltas.json").read_text())["rows"]
        cold = json.loads((records / "20261227-215532-5edaade6/extrema-cold.json").read_text())["results"]
        for supply in ("2.97", "3.30", "3.63"):
            with self.subTest(supply=supply):
                bench = records / "20261227-233621-3ac6dc4a" / f"bench-tt-{supply}.json"
                doc = json.loads(bench.read_text())
                cid = f"tt_27c_{supply}v"
                rows = doc["results"]
                self.assertEqual(set(rows), {"full", "schematic", "no:R1_links", "no:R2_links", "no:legpins"})
                controls = [r for r in baseline if r["corner_id"] == cid]
                self.assertEqual(len(controls), 3)
                for r in controls:
                    self.assertEqual(rows["full"][r["observable"]], r["extracted"])
                    self.assertEqual(rows["schematic"][r["observable"]], r["schematic"])
                for name, row in rows.items():
                    samples = row["vref_t"]
                    self.assertEqual(len(samples), len(self.an.TEMPS))
                    self.assertEqual((min(samples), max(samples)), (row["vref_min"], row["vref_max"]))
                    if supply == "3.30":
                        self.assertEqual(samples[0], cold[name]["VREF"])
                md = self.an.render(doc)
                self.assertIn(f"{cid}, same temperature (mV) | -40 °C | -18 °C | 26 °C | 125 °C |", md)
                if supply == "3.30":
                    self.assertIn("full − `no:R1_links` | -73.311 | -79.711 | -91.327 | -114.297 |", md)
                    self.assertIn("full − schematic | +13.853 | +14.905 |", md)
                rows["schematic"]["vref_t"].pop()
                with self.assertRaisesRegex(pexlib.PexNativeError, "incomplete temperature samples"):
                    self.an.render(doc)

    def use_sweep_test_pdk(self, root):
        pin = self.an.sim_common.load_corner_run().load_pin()
        pdk = PexNative._write_fake_pdk(root, pin["variant"], pin["ngspice_lib"],
                                        f"open_pdks {pin['open_pdks_commit']}\n")
        self.enterContext(mock.patch.dict(os.environ, {"PDK_ROOT": str(root), "PDK": pin["variant"]}))
        return pexlib.sha256_file(pdk / pin["ngspice_lib"])

    def fleet_test_outcome(self, group, lib_sha, sample_value):
        import batch_sim

        source = GRAPH_RECORD.parent / "20261227-215532-5edaade6/sweep/full/v3.30/klt-report.json"
        report = json.loads(source.read_text())
        env = report["environment"]
        env["netlist_sha256"] = pexlib.sha256_file(group.netlist_path)
        env["models_lib_sha256"] = lib_sha
        # The five processes now fit one job. Its flat receipt can omit corner membership.
        job = env["remote"]["fleet"][0]
        job["runner_models_lib_sha256"] = lib_sha
        job["corner_ids"] = None
        env["remote"] = job
        for c in report["corners"]:
            c["measurements"].extend({"name": f"main.{n}", "value": sample_value} for n in self.an.SAMPLES)
        (group.dir / "klt-report.json").write_text(json.dumps(report))
        return batch_sim.GroupOutcome(group, "", "", 0, 0, report, None)

    def test_scaled_sweep_decks_and_names_round_trip(self):
        import batch_sim

        variants = ["scale:links=.5", "scale:links=5", "scale:links=0.5"]
        names = ["schematic", *variants]
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        lib_sha = self.use_sweep_test_pdk(root / "pdk")

        def collect(groups):
            # Read the staged files only after *all* the requests have been written.
            self.assertEqual(len({g.netlist_path for g in groups}), len(names))
            decks = [g.netlist_path.read_text() for g in groups]
            original = next(r for name, _, _, r in self.an.parasitic_cards(self.text) if name == "R_10_t0")
            for deck, factor in zip(decks[1:], (0.5, 5.0, 0.5), strict=True):
                card = next(line for line in deck.splitlines() if line.startswith("R_10_t0 "))
                self.assertAlmostEqual(float(card.split()[-1]), original * factor, places=5)
            self.assertEqual(decks[1], decks[3])
            return [self.fleet_test_outcome(g, lib_sha, float(i)) for i, g in enumerate(groups)]

        out = root / "sweep"
        with mock.patch.object(batch_sim, "collect", side_effect=collect):
            live = self.an.run_sweep(GRAPH_RECORD, out, [3.3], list(pexlib.PROCESSES), variants, 0)
        self.assertEqual(set(live["corners"]), set(names))
        for i, name in enumerate(names):
            self.assertEqual(live["corners"][name]["tt_27c_3.30v"]["vref_t"], [float(i)] * len(self.an.TEMPS))
        manifest = out / "sweep-inputs.json"
        inputs = json.loads(manifest.read_text())
        self.assertEqual(inputs["netlist_sha256"], {
            name: {"3.30": pexlib.sha256_file(out / directory / "v3.30/netlist.cir")}
            for directory, name in inputs["variants"].items()
        })
        # New runs can replay from the saved inputs alone. Older manifests use the source record.
        self.assertEqual(self.an.replay(out, root / "absent-record"), live)
        without_decks = {key: value for key, value in inputs.items() if key != "netlist_sha256"}
        manifest.write_text(json.dumps(without_decks))
        with self.assertRaisesRegex(pexlib.PexNativeError, "netlist_sha256"):
            self.an.replay(out)
        del without_decks["version"]  # the first manifest format was unversioned
        manifest.write_text(json.dumps(without_decks))
        self.assertEqual(self.an.replay(out, GRAPH_RECORD), live)
        manifest.write_text(json.dumps(inputs))
        # Replacing both the client and worker digests still disagrees with the saved pin.
        for report_path in out.glob("*/*/klt-report.json"):
            report = json.loads(report_path.read_text())
            report["environment"]["models_lib_sha256"] = "0" * 64
            report["environment"]["remote"]["runner_models_lib_sha256"] = "0" * 64
            report_path.write_text(json.dumps(report))
        with self.assertRaisesRegex(pexlib.PexNativeError, "client models_lib_sha256"):
            self.an.replay(out)

    def test_live_and_replay_reject_swapped_variant_or_supply_directories(self):
        import batch_sim

        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        lib_sha = self.use_sweep_test_pdk(root / "pdk")
        for swap in ("variant", "supply"):
            with self.subTest(swap=swap):
                out = root / swap

                def collect(groups):
                    # A complete report and its adjacent netlist agree even after a swap.
                    left = out / "full/v2.97"
                    right = out / ("no_R1_links/v2.97" if swap == "variant" else "full/v3.63")
                    outcomes = [self.fleet_test_outcome(g, lib_sha, float(i)) for i, g in enumerate(groups)]
                    left.rename(out / "swap")
                    right.rename(left)
                    (out / "swap").rename(right)
                    for o in outcomes:
                        o.report = json.loads((o.group.dir / "klt-report.json").read_text())
                    return outcomes

                with mock.patch.object(batch_sim, "collect", side_effect=collect):
                    with self.assertRaisesRegex(pexlib.PexNativeError, "full.*netlist_sha256"):
                        self.an.run_sweep(GRAPH_RECORD, out, [2.97, 3.63], list(pexlib.PROCESSES),
                                          ["full", "no:R1_links"], 0)
                with self.assertRaisesRegex(pexlib.PexNativeError, "full.*netlist_sha256"):
                    self.an.replay(out)

    def test_overlapping_sweeps_preserve_staged_inputs(self):
        import batch_sim

        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.use_sweep_test_pdk(root / "pdk")
        out = root / "staging"
        out.mkdir()
        other_record = GRAPH_RECORD.parent / "20261120-pdk-bound"

        def collect(groups):
            paths = [out / "sweep-inputs.json", *(g.netlist_path for g in groups), *(g.request_path for g in groups)]
            before = [p.read_bytes() for p in paths]
            with mock.patch.object(batch_sim, "collect") as second_collect:
                with self.assertRaisesRegex(pexlib.PexNativeError, "output directory"):
                    self.an.run_sweep(other_record, out, [3.3], ["ss"], ["full"], 0)
                second_collect.assert_not_called()
            self.assertEqual([p.read_bytes() for p in paths], before)
            raise StopIteration

        with mock.patch.object(batch_sim, "collect", side_effect=collect), self.assertRaises(StopIteration):
            self.an.run_sweep(GRAPH_RECORD, out, [3.3], ["tt"], ["full"], 0)

    def test_replay_refuses_an_ambiguous_legacy_scale_directory(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (root / "scale_links_5").mkdir()
        with self.assertRaisesRegex(pexlib.PexNativeError, "scaled variants need sweep-inputs.json"):
            self.an.replay(root)

    def test_sweep_requests_use_post_layout_budget_and_enforce_ceiling_before_submission(self):
        import batch_sim

        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.use_sweep_test_pdk(root / "pdk")
        args = ([3.3], list(pexlib.PROCESSES), ["schematic"], 0)
        with mock.patch.object(batch_sim, "collect", side_effect=StopIteration) as collect:
            with self.assertRaises(StopIteration):
                self.an.run_sweep(GRAPH_RECORD, root / "sweep", *args)
            group, = collect.call_args.args[0]
            request = json.loads(group.request_path.read_text())
            timeout = request["options"]["timeout_s"]
            hosts = request["remote"]["hosts"]
            self.assertEqual(timeout, batch_sim.POST_LAYOUT_BATCH_TIMEOUT_S)
            self.assertEqual(hosts, 1)
            self.assertLessEqual(batch_sim.job_bound_s(len(group.corners), timeout, hosts),
                                 batch_sim.FLEET_JOB_CEILING_S)
            collect.reset_mock()
            with mock.patch.object(batch_sim, "POST_LAYOUT_BATCH_TIMEOUT_S", batch_sim.FLEET_JOB_CEILING_S):
                with self.assertRaisesRegex(batch_sim.BatchError, "exceeds the fleet"):
                    self.an.run_sweep(GRAPH_RECORD, root / "over-budget", *args)
            with self.assertRaisesRegex(pexlib.PexNativeError, "share a two-decimal corner ID"):
                self.an.run_sweep(GRAPH_RECORD, root / "sweep", [3.3, 3.301], ["tt"], ["schematic"], 0)
            collect.assert_not_called()

    def test_replay_rejects_wrong_or_missing_worker_models(self):
        sweep = GRAPH_RECORD.parent / "20261227-215532-5edaade6/sweep"
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for name in ("schematic", "no_R1_links"):
            shutil.copytree(sweep / name, root / name, ignore=shutil.ignore_patterns("klt-out"))
        report_file = root / "no_R1_links/v3.30/klt-report.json"
        original = report_file.read_text()
        self.an.replay(root)
        for change in ("digest", "comparison", "missing_digest", "revision", "missing_worker"):
            with self.subTest(change=change):
                report = json.loads(original)
                workers = report["environment"]["remote"]["fleet"]
                worker = workers[-1]
                if change == "digest":
                    worker["runner_models_lib_sha256"] = "0" * 64
                elif change == "comparison":
                    worker["models_lib_comparison"]["status"] = "mismatch"
                elif change == "missing_digest":
                    del worker["runner_models_lib_sha256"]
                elif change == "revision":
                    worker["worker_environment"]["pdk"]["stamp_text"] = "open_pdks other"
                else:
                    workers.pop()
                report_file.write_text(json.dumps(report))
                with self.assertRaisesRegex(pexlib.PexNativeError, "no:R1_links"):
                    self.an.replay(root)

    def test_replay_rejects_complete_report_from_another_deck(self):
        sweep = GRAPH_RECORD.parent / "20261227-215532-5edaade6" / "sweep"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ("schematic", "full", "no_R1_links"):
                group = root / name / "v3.30"
                group.mkdir(parents=True)
                for filename in ("request.json", "netlist.cir", "klt-report.json"):
                    shutil.copyfile(sweep / name / "v3.30" / filename, group / filename)
            self.an.replay(root)
            shutil.copyfile(root / "full/v3.30/klt-report.json", group / "klt-report.json")
            with self.assertRaisesRegex(pexlib.PexNativeError, "no:R1_links.*netlist_sha256"):
                self.an.replay(root)
            # A pre-manifest run must still reject a matching deck/report pair under the wrong name.
            shutil.copyfile(root / "full/v3.30/netlist.cir", group / "netlist.cir")
            with self.assertRaisesRegex(pexlib.PexNativeError, "no:R1_links.*netlist_sha256"):
                self.an.replay(root)

    def test_partial_sweep_is_refused_not_ranged(self):
        """A lost shard, a missing corner or a missing reading must stop the
        fold; an out-of-limit (`fail`) corner is a valid result."""
        sweep = GRAPH_RECORD.parent / "20261227-215532-5edaade6" / "sweep" / "full" / "v3.30"
        report = json.loads((sweep / "klt-report.json").read_text())
        request = json.loads((sweep / "request.json").read_text())
        self.assertIn("fail", {c["status"] for c in report["corners"]})
        deck = sweep / "netlist.cir"
        control = ("schematic", 3.3, report, request, deck)
        deck_hashes = {name: {"3.30": pexlib.sha256_file(deck)} for name in ("schematic", "full")}
        self.an.sweep_doc([control], deck_hashes)
        with self.assertRaisesRegex(pexlib.PexNativeError, "netlist_sha256"):
            self.an.sweep_doc([("schematic", 3.3, dict(report, environment={}), request, deck)], deck_hashes)

        def lost(r):
            r["corners"][1].update(status="error", measurements=[], diagnostics=[{"code": "lost_shard"}])

        def dropped(r):
            del r["corners"][1]

        def unread(r):
            r["corners"][1]["measurements"] = [m for m in r["corners"][1]["measurements"]
                                               if not m["name"].endswith("vref_min")]

        for damage in (lost, dropped, unread):
            with self.subTest(damage=damage.__name__):
                broken = json.loads(json.dumps(report))
                damage(broken)
                with self.assertRaises(pexlib.PexNativeError):
                    self.an.sweep_doc([control, ("full", 3.3, broken, request, deck)], deck_hashes)
        row = {"vref_27": 1.21, "vref_min": 1.19, "vref_max": 1.22}
        with self.assertRaises(pexlib.PexNativeError):
            self.an.render({"corners": {"schematic": {"tt_27c_3.30v": row, "ss_27c_3.30v": row},
                                        "full": {"tt_27c_3.30v": row}}})

    def test_replay_rebuilds_the_committed_sweep_from_its_reports(self):
        """The record's `sweep/` is the evidence; `replay` must turn it back
        into the document the README tables were read from."""
        doc = self.an.replay(GRAPH_RECORD.parent / "20261227-215532-5edaade6" / "sweep")
        corners = doc["corners"]
        self.assertEqual(len(corners), 11)
        self.assertEqual({len(v) for v in corners.values()}, {5})
        self.assertTrue(all(c["job_ids"] for v in corners.values() for c in v.values()))
        tt = "tt_27c_3.30v"
        self.assertEqual([round(1e3 * (corners["full"][tt][o] - corners["schematic"][tt][o]), 3)
                          for o in ("vref_27", "vref_min", "vref_max")], [16.837, 20.922, 14.688])
        self.assertEqual([round(1e3 * (corners["none"][tt][o] - corners["schematic"][tt][o]), 3)
                          for o in ("vref_27", "vref_min", "vref_max")], [0.0, 0.004, 0.0])
        with self.assertRaises(pexlib.PexNativeError):
            self.an.replay(GRAPH_RECORD)  # no variant directories there


class GeometryProbe(unittest.TestCase):
    """issue #746: geometry_probe.py drives attribute_delta's probe helpers."""

    RVB8_NETLIST = "\n".join(
        [
            f".SUBCKT {pexlib.TOP} {' '.join(pexlib.ROUTED_PORTS)}",
            "RVB_seg8 VB__t8 VB__t9 998.987062031",
            f".ENDS {pexlib.TOP}",
            "",
        ]
    )
    # VREF the fake ngspice reports per RVB_seg8 value in the deck (None: the schematic deck)
    FAKE_VREF = {None: 1.2, "998.987062031": 1.2001, "95": 1.1999, "399": 1.19995}

    def test_main_prints_schematic_baseline_and_variant_deltas(self):
        import io
        import re
        from contextlib import redirect_stdout

        import geometry_probe

        def fake_ngspice(deck: str, workdir: Path) -> str:
            m = re.search(r"^RVB_seg8 \S+ \S+ (\S+)$", deck, re.M)
            vref = self.FAKE_VREF[m.group(1) if m else None]
            return PROBE_LOG.replace("1.200000e+00", f"{vref:.6e}")

        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(
            geometry_probe, "RECORD", Path(tmp)
        ), mock.patch.object(tempfile, "tempdir", tmp), mock.patch.object(
            geometry_probe.ad, "resolve_pdk", return_value=fake_pdk()
        ), mock.patch.object(
            geometry_probe.ad, "_run_ngspice", side_effect=fake_ngspice
        ) as run, redirect_stdout(io.StringIO()) as out:
            shutil.copy(PEX / "records/20261115-distributed-rc-r2/inputs.json", tmp)
            (Path(tmp) / "extracted.spice").write_text(self.RVB8_NETLIST)
            self.assertEqual(geometry_probe.main(["95", "399"]), 0)
        self.assertEqual(run.call_count, 4)
        self.assertEqual(
            out.getvalue().splitlines(),
            [
                "schematic VREF 1.200000 V",
                "RVB_seg8=998.987 (record) ohm: VREF 1.200100 V, delta +0.100 mV",
                "RVB_seg8=95 ohm: VREF 1.199900 V, delta -0.100 mV",
                "RVB_seg8=399 ohm: VREF 1.199950 V, delta -0.050 mV",
            ],
        )


class CornerIdPinning(unittest.TestCase):
    """Issue #554: ids must stay byte-identical to the committed evidence."""

    def test_ids_match_sim_common_and_corner_run(self):
        import sim_common

        cr = sim_common.load_corner_run()
        want = [f"{p}_27c_{v:.2f}v" for p in pexlib.PROCESSES for v in pexlib.SUPPLIES]
        self.assertEqual(pexlib.corner_ids(), want)
        self.assertEqual(len(want), 15)
        for p in pexlib.PROCESSES:
            for v in pexlib.SUPPLIES:
                self.assertEqual(sim_common.corner_id(p, 27.0, v), cr.Corner(p, 27.0, v).id)

    def test_ids_equal_committed_evidence_records(self):
        records = sorted((PEX / "records").glob("*/graded-deltas.json"))
        self.assertGreaterEqual(len(records), 3)
        for path in records:
            with self.subTest(record=path.parent.name):
                ids = []
                for row in json.loads(path.read_text())["rows"]:
                    if row["corner_id"] not in ids:
                        ids.append(row["corner_id"])
                self.assertEqual(ids, pexlib.corner_ids())


RETIRED_11_PIN_DEFAULT = (
    "D1", "D2", "GDRV", "PN", "TAIL", "VA", "VB", "VBQ", "VDD", "VOUT", "VSS",
)


def tracked_snapshot_headers() -> dict[str, tuple[str, ...]]:
    """Every committed `sim/*/parasitics-snapshot/*/*.spice`, keyed by its
    path under `sim/`, with the port tuple its own header declares -- read
    the way both production callers read it (`build_extracted_body` and
    `pexlib.dut_body`): the translated block's `.SUBCKT` header."""
    sim = PEX.parent
    headers = {}
    for path in sorted(sim.glob("*/parasitics-snapshot/*/*.spice")):
        translated, _ = post_layout_spice.translate_extracted_netlist(path.read_text())
        block = post_layout_spice.extract_subckt_block(translated, pexlib.TOP)
        headers[str(path.relative_to(sim))] = post_layout_spice.parse_subckt_ports(block, pexlib.TOP)
    return headers


class CoreWrapperPortOrder(unittest.TestCase):
    """Issue #962: `build_core_wrapper` requires the port order parsed from
    the extracted header. Its retired default was the first layout's 11
    pins; against the 13- and 15-pin headers of later layouts it bound 11
    positional nodes to more ports (DR-008's failed run)."""

    def test_core_port_order_is_a_required_keyword_only_argument(self):
        parameter = inspect.signature(post_layout_spice.build_core_wrapper).parameters["core_port_order"]
        self.assertIs(parameter.default, inspect.Parameter.empty)
        self.assertEqual(parameter.kind, inspect.Parameter.KEYWORD_ONLY)

    def test_omitting_the_port_order_is_an_immediate_error(self):
        for call in (post_layout_spice.build_core_wrapper,
                     lambda: post_layout_spice.build_core_wrapper(core_subckt=pexlib.TOP)):
            with self.assertRaisesRegex(TypeError, "core_port_order"):
                call()
        with self.assertRaisesRegex(TypeError, "positional"):
            post_layout_spice.build_core_wrapper(pexlib.TOP, RETIRED_11_PIN_DEFAULT)

    def test_the_wrapper_text_is_pinned_for_each_layout_generation(self):
        """The exact text for the legacy 11-pin, the 13-pin and the DR-022
        15-pin headers: the four exposed pins map through in place, every
        other port gets `_INT`, and `XCORE` stays positional."""
        eleven = "D1 D2 GDRV PN TAIL VA VB VBQ VDD VOUT VSS"
        thirteen = "D1 D2 GDRV NE NG PN TAIL VA VB VBQ VDD VOUT VSS"
        fifteen = "D1 D2 FH FL GDRV NE NG PN TAIL VA VB VBQ VDD VOUT VSS"
        expected = {
            eleven: "XCORE D1_INT D2_INT GDRV PN_INT TAIL_INT VA_INT VB_INT VBQ_INT VDD VOUT VSS "
                    f"{pexlib.TOP}",
            thirteen: "XCORE D1_INT D2_INT GDRV NE_INT NG_INT PN_INT TAIL_INT VA_INT VB_INT VBQ_INT "
                      f"VDD VOUT VSS {pexlib.TOP}",
            fifteen: "XCORE D1_INT D2_INT FH_INT FL_INT GDRV NE_INT NG_INT PN_INT TAIL_INT VA_INT "
                     f"VB_INT VBQ_INT VDD VOUT VSS {pexlib.TOP}",
        }
        for header, call in expected.items():
            with self.subTest(header=header):
                self.assertEqual(
                    post_layout_spice.build_core_wrapper(core_port_order=tuple(header.split())),
                    ".subckt bandgap_core VOUT GDRV VDD VSS\n"
                    f"{call}\n"
                    ".ends bandgap_core\n",
                )

    def test_every_committed_snapshot_header_wraps_through_its_own_port_order(self):
        headers = tracked_snapshot_headers()
        self.assertGreaterEqual(len(headers), 10)
        self.assertLessEqual({11, 13, 15}, {len(ports) for ports in headers.values()})
        for path, ports in headers.items():
            with self.subTest(snapshot=path):
                wrapper = post_layout_spice.build_core_wrapper(
                    core_subckt=pexlib.TOP, core_port_order=ports
                )
                nodes = wrapper.splitlines()[1].split()[1:-1]
                self.assertEqual(len(nodes), len(ports))
                self.assertEqual([n.removesuffix("_INT") for n in nodes], list(ports))
                self.assertEqual(
                    [n for n in nodes if not n.endswith("_INT")],
                    [p for p in ports if p in pexlib.EXPOSED],
                )

    def test_the_retired_default_misbinds_every_later_layout_generation(self):
        """Passing the retired 11-pin order explicitly still writes what the
        old fallback wrote, byte-identical on an 11-pin header -- and binds
        11 nodes to a 13- or 15-pin header, which is why it is no longer a
        default."""
        fallback = post_layout_spice.build_core_wrapper(core_port_order=RETIRED_11_PIN_DEFAULT)
        self.assertEqual(len(fallback.splitlines()[1].split()[1:-1]), 11)
        for path, ports in tracked_snapshot_headers().items():
            with self.subTest(snapshot=path):
                wrapper = post_layout_spice.build_core_wrapper(
                    core_subckt=pexlib.TOP, core_port_order=ports
                )
                if len(ports) == 11:
                    self.assertEqual(wrapper, fallback)
                else:
                    self.assertNotEqual(wrapper, fallback)

    def test_a_duplicated_header_port_keeps_both_positions(self):
        """DR-008: a wider route promotes `vsubs` as a 12th port, which the
        translator's blanket `vsubs` -> `VSS` turns into a second literal
        `VSS`. The call binds by position, so the wrapper needs 12 actual
        nodes."""
        raw = f".SUBCKT {pexlib.TOP} {' '.join(RETIRED_11_PIN_DEFAULT)} vsubs\n.ENDS {pexlib.TOP}\n"
        translated, _ = post_layout_spice.translate_extracted_netlist(raw)
        ports = post_layout_spice.parse_subckt_ports(translated, pexlib.TOP)
        self.assertEqual(ports, RETIRED_11_PIN_DEFAULT + ("VSS",))
        self.assertEqual(
            post_layout_spice.build_core_wrapper(core_subckt=pexlib.TOP, core_port_order=ports),
            ".subckt bandgap_core VOUT GDRV VDD VSS\n"
            "XCORE D1_INT D2_INT GDRV PN_INT TAIL_INT VA_INT VB_INT VBQ_INT VDD VOUT VSS VSS "
            f"{pexlib.TOP}\n"
            ".ends bandgap_core\n",
        )

    def test_both_production_call_forms_write_the_same_wrapper(self):
        """`pexlib.wrapper` names `exposed`; `build_extracted_body` relies on
        its default -- the same four pins, so the two forms agree."""
        ports = pexlib.ROUTED_PORTS
        self.assertEqual(len(ports), 15)
        self.assertEqual(
            pexlib.wrapper(ports),
            post_layout_spice.build_core_wrapper(core_subckt=pexlib.TOP, core_port_order=ports),
        )
        self.assertEqual(pexlib.EXPOSED, ("VOUT", "GDRV", "VDD", "VSS"))


if __name__ == "__main__":
    unittest.main()
