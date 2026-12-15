#!/usr/bin/env python3
"""The two guarded post-layout startup benches select their layout record
ONCE per run: the record that passes the injector check is the record that is
extracted and the record the provenance cites (issue #869).

`sim/startup-stability-post-layout/` and `sim/startup-ramp-post-layout/`
claim to measure the COMPOSED cell, so each entry point's `run()` declares
`requires_drawn_injector=True` and the shared runner calls
`post_layout_common.require_layout_draws_injector()` -- the guard
`test_post_layout_injector_guard.py` covers on its own -- right after its
single parse of `argv`, before anything else. Until #869 those were two
independent selections: the guard resolved
`layout/bandgap-core/reports/LATEST`, and the runner's
`build_extracted_body()` resolved it again for the parasitics extraction and
the record's `layout_provenance`. `LATEST` is a mutable pointer the layout
flow advances, so a run straddling an advance accepted record A, then
extracted core-only record B and cited B: an unprotected core measured and
recorded as the composed cell, the hazard the guard exists to stop (#299),
with nothing in the output to show for it.

Until #884 the same two wrappers also built the CLI parser themselves: each
parsed `argv` only to answer `--help` and a malformed flag before the guard
touched the layout record, then handed the ORIGINAL `argv` to the runner,
which parsed it a second time. The runner now owns that sequence outright --
parse once, guard, extract from the record the guard checked -- so the
ordering and reuse guarantees of #869 have one place to maintain, and a
valid invocation parses its arguments exactly once.

Both entry points are driven here through their own `run()`, against a
synthetic `layout/bandgap-core/` whose pointer advances to a core-only record
the moment the real guard has returned. Everything the run would ask of the
host is stood in for -- the PDK, `klt`, xschem netlisting and the record
writer -- so a run reaches the provenance it would have written without a
PDK, ngspice, `klt` or network; the layout selection, the injector check, the
claim/LVS guards, the device translation and the provenance assembly are the
real code. Each record is exercised in both forms the resolver supports:
in-tree, and store-backed behind a stubbed `klt artifact get` (#440, #621).
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import shutil
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

SIM_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SIM_DIR / "bin"))
sys.path.insert(0, str(SIM_DIR.parent / "scripts" / "ci"))
sys.path.insert(0, str(SIM_DIR / "tests"))

import post_layout_common as plc  # noqa: E402
import post_layout_runner as plr  # noqa: E402
import sim_common  # noqa: E402
from script_module import load_script_module  # noqa: E402
from test_post_layout_injector_guard import (  # noqa: E402
    CORE_ONLY,
    INJECTOR_INCLUSIVE,
    SIX_DEVICE_PINS,
    extract_json,
)

cr = sim_common.load_corner_run()
PIN = json.loads((SIM_DIR / "pdk.json").read_text())

BENCHES = {
    "startup-ramp-post-layout": (
        SIM_DIR / "startup-ramp-post-layout" / "run_post_layout_startup_ramp.py"
    ),
    "startup-stability-post-layout": (
        SIM_DIR / "startup-stability-post-layout" / "run_post_layout_startup_stability.py"
    ),
}

INJECTOR_RECORD = "20260101-000000-aaaaaaa"
CORE_ONLY_RECORD = "20260101-000000-bbbbbbb"

PEX_SNAPSHOT = """\
.subckt bandgap_core_routed VOUT GDRV VDD VSS
X$1 VOUT GDRV VDD VDD sky130_fd_pr__pfet_g5v0d10v5 L=2 W=8 AS=3.36p
X$98 VA VB VSS sky130_fd_pr__res_high_po l=5 w=1
X$74 VC VB VE sky130_fd_pr__pnp_05v5_W0p68L0p68
.ends bandgap_core_routed
"""
PEX_SUMMARY = {
    "device_counts": {"nfet": 0, "pfet": 1, "pnp": 1, "res_high_po": 1},
    "parasitics": {},
}

SCHEMATIC_BODY = [
    "* testbench body as xschem would netlist it",
    "* expanding   symbol:  design/bandgap_core.sym",
    ".subckt bandgap_core VOUT GDRV VDD VSS",
    "XMPOUT VOUT GDRV VDD VDD sky130_fd_pr__pfet_g5v0d10v5 L=20 W=8 m=2",
    ".ends",
    "",
    "* expanding   symbol:  design/error_amp.sym",
    ".subckt error_amp VP VN VOUT VDD VSS",
    "XMP1 VOUT VP VDD VDD sky130_fd_pr__pfet_g5v0d10v5 L=20 W=8 m=2",
    ".ends",
    "",
    "V1 VDD 0 'vsup'",
    "XBG VREF GDRV VDD 0 bandgap_core",
    ".dc v1 2.97 3.63 0.66",
]

KLT_STUB = f"""\
#!{sys.executable}
import hashlib, json, os, sys
from pathlib import Path

argv = sys.argv[1:]
with Path(os.environ["CALLS_FILE"]).open("a") as fh:
    fh.write(" ".join(argv) + "\\n")
assert argv[:2] == ["artifact", "get"], argv
manifest, _, name = argv[2].partition("#")
entry = next(e for e in json.loads(Path(manifest).read_text())["entries"] if e["name"] == name)
data = (Path(os.environ["STORE_DIR"]) / entry["sha256"]).read_bytes()
assert hashlib.sha256(data).hexdigest() == entry["sha256"]
out = Path(argv[argv.index("-o") + 1])
out.parent.mkdir(parents=True, exist_ok=True)
out.write_bytes(data)
print(f"verified {{entry['sha256']}} {{len(data)}} bytes -> {{out}}")
"""


class _LayoutTree:
    """A synthetic `layout/bandgap-core/` under `root` holding two records:
    `INJECTOR_RECORD`, whose reference states the injector's six cards, and
    `CORE_ONLY_RECORD`, whose reference does not.

    In-tree, each record carries its routed GDS and its reference beside the
    verdicts. Store-backed, the GDS lives behind an artifact manifest that a
    stubbed `klt artifact get` serves from `STORE_DIR`, and the reference is
    the tracked copy the record's companion summary names.
    """

    def __init__(self, root: Path, *, store_backed: bool) -> None:
        self.root = root
        self.store_backed = store_backed
        self.layout_dir = root / "layout" / "bandgap-core"
        self.reports = self.layout_dir / "reports"
        self.reports.mkdir(parents=True)
        self.gds_bytes: dict[str, bytes] = {}
        self.calls = root / "klt-calls"
        if store_backed:
            self.store = root / "store"
            self.store.mkdir()
            stub = root / "bin" / "klt"
            stub.parent.mkdir()
            stub.write_text(KLT_STUB)
            stub.chmod(stub.stat().st_mode | stat.S_IXUSR)
        self._add_record(INJECTOR_RECORD, INJECTOR_INCLUSIVE)
        self._add_record(CORE_ONLY_RECORD, CORE_ONLY)
        self.point_latest_at(INJECTOR_RECORD)

    def _add_record(self, record_id: str, reference_text: str) -> None:
        record_dir = self.reports / record_id
        record_dir.mkdir()
        gds = f"routed GDS bytes of layout record {record_id}\n".encode()
        self.gds_bytes[record_id] = gds
        # The guard chooses the inventory the reference must state from this
        # file's promoted pins (issue #315): neither tree draws the level
        # flag, so both are held to the original six devices.
        (record_dir / "extract.json").write_text(extract_json(SIX_DEVICE_PINS))
        if not self.store_backed:
            (record_dir / "bandgap_core_routed.gds").write_bytes(gds)
            (record_dir / "reference.spice").write_text(reference_text)
            return
        sha = hashlib.sha256(gds).hexdigest()
        (self.store / sha).write_bytes(gds)
        manifest = self.root / plc.layout_artifact_manifest_relpath(record_id)
        manifest.parent.mkdir(parents=True, exist_ok=True)
        manifest.write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "entries": [
                        {
                            "sha256": sha,
                            "size": len(gds),
                            "kind": "evidence",
                            "name": (
                                f"layout/bandgap-core/staging/{record_id}/bandgap_core_routed.gds"
                            ),
                        }
                    ],
                }
            )
        )
        tracked = self.tracked_reference(record_id)
        tracked_path = self.root / tracked
        tracked_path.parent.mkdir(parents=True, exist_ok=True)
        tracked_path.write_text(reference_text)
        summary = self.root / f"manifests/artifacts/layout-bandgap-core-{record_id}.md"
        summary.write_text(
            f"# Evidence manifest: layout-bandgap-core / {record_id}\n\n"
            "Not stored (identical bytes are already tracked in git):\n\n"
            "| name | sha256 | already committed at |\n|---|---|---|\n"
            f"| reference.spice | {hashlib.sha256(reference_text.encode()).hexdigest()} | "
            f"`{tracked}` |\n"
        )

    def tracked_reference(self, record_id: str) -> str:
        return f"layout/bandgap-core/references/{record_id}.spice"

    def point_latest_at(self, record_id: str) -> None:
        (self.reports / "LATEST").write_text(record_id + "\n")

    def latest(self) -> str:
        return (self.reports / "LATEST").read_text().strip()

    def klt_calls(self) -> list[str]:
        if not self.calls.is_file():
            return []
        return self.calls.read_text().splitlines()


class _DrivenEntryPoint(unittest.TestCase):
    """Drives one bench's own `run()` with the host's tools stood in for."""

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)

    @contextlib.contextmanager
    def driven(
        self, slug: str, *, store_backed: bool = False, advance_latest_after_guard: bool = False
    ):
        """A scratch repo standing in for everything the entry point reads or
        writes outside its own module. Yields the entry point's `run` beside
        the layout tree, a record of what the run asked for (every argument
        parse, every parasitics resolution, every provenance handed to the
        record writer) and the calls that resolved the layout. With
        `advance_latest_after_guard` the pointer moves to the core-only record
        the moment the real guard has returned."""
        scratch = Path(tempfile.mkdtemp(dir=self.tmp))
        repo = scratch / "repo"
        repo.mkdir()
        sim = repo / "sim"
        sim.mkdir()
        shutil.copyfile(SIM_DIR / "spiceinit", sim / "spiceinit")
        (sim / slug).symlink_to(SIM_DIR / slug, target_is_directory=True)
        layout = _LayoutTree(repo, store_backed=store_backed)
        bench = load_script_module(BENCHES[slug], f"guarded_selection_{slug.replace('-', '_')}")

        pdk = SimpleNamespace(
            variant=PIN["variant"],
            root=scratch / "pdk",
            installed_commit=PIN["open_pdks_commit"],
            pin=PIN,
        )
        seen = SimpleNamespace(parasitics=[], provenance=[])

        def fake_parasitics(local_snapshot_root, gds, layout_record_id, **kwargs):
            pex_dir = sim / "pex-snapshots" / f"{layout_record_id}-pdk"
            pex_dir.mkdir(parents=True)
            (pex_dir / plc.PEX_SPICE_NAME).write_text(PEX_SNAPSHOT)
            seen.parasitics.append({"gds": gds, "layout_record_id": layout_record_id})
            return pex_dir, PEX_SUMMARY, "local"

        def fake_record(_cr, **kwargs):
            seen.provenance.append(kwargs["record_extra"]["layout_provenance"])
            return {}, True

        real_guard = plc.require_layout_draws_injector

        def guard_then_advance(bench_slug):
            selection = real_guard(bench_slug)
            layout.point_latest_at(CORE_ONLY_RECORD)
            return selection

        guard = mock.Mock(
            side_effect=guard_then_advance if advance_latest_after_guard else real_guard
        )
        env = {}
        if store_backed:
            env = {
                "PATH": f"{repo / 'bin'}{os.pathsep}{os.environ.get('PATH', '')}",
                "STORE_DIR": str(layout.store),
                "CALLS_FILE": str(layout.calls),
            }
        resolver = mock.Mock(wraps=plc.resolve_latest_layout)
        parser = mock.Mock(wraps=plr.parse_post_layout_args)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.ExitStack() as stack:
            for patcher in (
                mock.patch.object(plr, "SIM_DIR", sim),
                mock.patch.object(plr, "REPO_ROOT", repo),
                mock.patch.object(plc, "SIM_DIR", sim),
                mock.patch.object(plc, "REPO_ROOT", repo),
                mock.patch.object(plc, "LAYOUT_BANDGAP_CORE_DIR", layout.layout_dir),
                mock.patch.object(
                    plr,
                    "shutil",
                    SimpleNamespace(
                        which=lambda name: f"/fixture/bin/{name}", copyfile=shutil.copyfile
                    ),
                ),
                mock.patch.object(plc, "resolve_latest_layout", resolver),
                mock.patch.object(plr, "require_layout_draws_injector", guard),
                mock.patch.object(plr, "parse_post_layout_args", parser),
                mock.patch.object(plc, "resolve_parasitics_snapshot", fake_parasitics),
                mock.patch.object(sim_common, "check_pdk_and_ngspice", mock.Mock(return_value=pdk)),
                mock.patch.object(sim_common, "run_matrix_and_write_record", fake_record),
                mock.patch.object(
                    cr, "git_state", lambda: {"sha": "abc1234", "branch": "fixture", "dirty": False}
                ),
                mock.patch.object(cr, "netlist_with_xschem", lambda *a: object()),
                mock.patch.object(cr, "netlist_body", lambda netlist: list(SCHEMATIC_BODY)),
                mock.patch.dict(os.environ, env),
            ):
                stack.enter_context(patcher)
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                yield SimpleNamespace(
                    run=bench.run,
                    repo=repo,
                    layout=layout,
                    seen=seen,
                    resolver=resolver,
                    guard=guard,
                    parser=parser,
                    stdout=out,
                    stderr=err,
                )


class TestTheCheckedRecordIsTheOneExtracted(_DrivenEntryPoint):
    def test_a_latest_advance_after_the_guard_does_not_redirect_the_run(self) -> None:
        """The guard accepts the injector-inclusive record; the pointer then
        moves to the core-only one. The extraction and the provenance must
        still name the record that was checked, `LATEST` must have been
        resolved once for the whole run, and the arguments parsed once."""
        for slug in BENCHES:
            for store_backed in (False, True):
                with self.subTest(slug=slug, store_backed=store_backed):
                    with self.driven(
                        slug, store_backed=store_backed, advance_latest_after_guard=True
                    ) as run:
                        self.assertEqual(run.run([]), 0)
                    self.assertEqual(run.layout.latest(), CORE_ONLY_RECORD)
                    (extraction,) = run.seen.parasitics
                    (provenance,) = run.seen.provenance
                    self.assertEqual(extraction["layout_record_id"], INJECTOR_RECORD)
                    self.assertEqual(
                        extraction["gds"].read_bytes(), run.layout.gds_bytes[INJECTOR_RECORD]
                    )
                    self.assertEqual(provenance["layout_record_id"], INJECTOR_RECORD)
                    self.assertEqual(
                        provenance["layout_gds"],
                        str(extraction["gds"].relative_to(run.repo)),
                    )
                    run.guard.assert_called_once()
                    run.resolver.assert_called_once()
                    run.parser.assert_called_once_with([])
                    if store_backed:
                        self.assertEqual(provenance["layout_gds_source"]["kind"], "artifact-store")
                        self.assertEqual(
                            provenance["layout_reference"],
                            {
                                "kind": "tracked",
                                "path": run.layout.tracked_reference(INJECTOR_RECORD),
                                "sha256": hashlib.sha256(INJECTOR_INCLUSIVE.encode()).hexdigest(),
                            },
                        )
                        (call,) = run.layout.klt_calls()
                        self.assertIn(
                            plc.layout_artifact_manifest_relpath(INJECTOR_RECORD), call
                        )
                    else:
                        self.assertEqual(provenance["layout_gds_source"]["kind"], "in-tree")
                        self.assertEqual(provenance["layout_reference"], {"kind": "in-tree"})


class TestTheArgumentsAreParsedOnce(_DrivenEntryPoint):
    def test_a_valid_invocation_is_parsed_once_in_total(self) -> None:
        """Issue #884: the wrapper declares its precondition and hands the
        original `argv` on; the shared runner parses it exactly once --
        nothing ahead of the guard for its sake, nothing downstream of it --
        in either form the record ships."""
        for slug in BENCHES:
            for store_backed in (False, True):
                with self.subTest(slug=slug, store_backed=store_backed):
                    argv = ["--subset-reason", "parse-once fixture"]
                    with self.driven(slug, store_backed=store_backed) as run:
                        self.assertEqual(run.run(argv), 0)
                    run.parser.assert_called_once_with(argv)
                    run.guard.assert_called_once()
                    run.resolver.assert_called_once()


class TestACoreOnlyStartIsRefusedBeforeExtraction(_DrivenEntryPoint):
    def test_the_refusal_names_the_record_and_precedes_parasitics(self) -> None:
        for slug in BENCHES:
            for store_backed in (False, True):
                with self.subTest(slug=slug, store_backed=store_backed):
                    with self.driven(slug, store_backed=store_backed) as run:
                        run.layout.point_latest_at(CORE_ONLY_RECORD)
                        with self.assertRaises(plc.PostLayoutError) as caught:
                            run.run([])
                    message = str(caught.exception)
                    self.assertIn(slug, message)
                    self.assertIn(CORE_ONLY_RECORD, message)
                    self.assertEqual(run.seen.parasitics, [])
                    self.assertEqual(run.seen.provenance, [])


class TestArgumentHandlingPrecedesLayoutAccess(_DrivenEntryPoint):
    def test_help_and_an_invalid_flag_never_reach_the_layout(self) -> None:
        """`--help` and a bad flag are answered by the parser alone: no
        injector check, no `LATEST` resolution, and for a store-backed record
        no fetch from the artifact store. Each is the run's only parse."""
        for slug in BENCHES:
            with self.subTest(slug=slug):
                with self.driven(slug, store_backed=True) as run:
                    for argv, code, stream, expected in (
                        (["--help"], 0, run.stdout, "usage:"),
                        (["--no-such-flag"], 2, run.stderr, "unrecognized arguments"),
                    ):
                        run.parser.reset_mock()
                        with self.assertRaises(SystemExit) as caught:
                            run.run(argv)
                        self.assertEqual(caught.exception.code, code)
                        self.assertIn(expected, stream.getvalue())
                        stream.seek(0)
                        stream.truncate(0)
                        run.parser.assert_called_once_with(argv)
                    run.guard.assert_not_called()
                    run.resolver.assert_not_called()
                    self.assertEqual(run.seen.parasitics, [])
                    self.assertEqual(run.layout.klt_calls(), [])


if __name__ == "__main__":
    unittest.main()
