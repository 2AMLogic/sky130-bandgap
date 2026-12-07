#!/usr/bin/env python3
"""Unit coverage for sim_common.publish_corner_evidence() (issue #424) with a
stubbed `klt`: manifest emission and the fail-closed paths.

The publisher itself lives in `scripts/ci/artifact_store.py` since issue #848
and is reached here through the `sim_common` re-export, which is the binding
every harness and every `mock.patch.object(sim_common, ...)` seam uses;
`SharedPublisherReexportTest` pins that the re-export is the shared module's
own object, not a copy, and that publishing no longer re-executes the CI
checker through the importlib loader to reach rule 4's hashing."""

from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "scripts" / "ci"))
sys.path.insert(0, str(REPO_ROOT / "sim" / "bin"))
import artifact_store  # noqa: E402
import check_artifact_manifests  # noqa: E402
import sim_common  # noqa: E402

STUB = """#!/usr/bin/env python3
import json, hashlib, sys
a = sys.argv[1:]
if a[:3] != ["artifact", "put", "--help"] and a[:2] != ["artifact", "put"]:
    sys.exit(2)
if "--help" in a:
    sys.exit(%(help_rc)d)
if %(put_rc)d:
    sys.stderr.write("broker_unreachable")
    sys.exit(%(put_rc)d)
manifest = a[a.index("--manifest") + 1]
files = a[a.index("--format") + 2:]
entries = [{"sha256": hashlib.sha256(open(f, "rb").read()).hexdigest(),
            "size": len(open(f, "rb").read()), "kind": "evidence",
            "producer": {"tool": "klt", "version": "1", "loom.repo": "o/n", "commit": None},
            "uri": "artifact:evidence/o__n/xx/" + hashlib.sha256(open(f, "rb").read()).hexdigest(),
            "name": f.split("/")[-1]} for f in files]
json.dump({"schema_version": 1, "entries": entries}, open(manifest, "w"))
"""


class PublishCornerEvidence(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.repo = self.tmp / "repo"
        self.corners = self.repo / "sim" / "benchx" / "corners" / "run1"
        self.corners.mkdir(parents=True)
        (self.corners / "tt.log").write_text("raw bytes\n")
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True)
        self.bin = self.tmp / "bin"
        self.bin.mkdir()

    def stub(self, help_rc=0, put_rc=0):
        p = self.bin / "klt"
        p.write_text(STUB % {"help_rc": help_rc, "put_rc": put_rc})
        p.chmod(p.stat().st_mode | stat.S_IXUSR)

    def env(self, broker="http://broker.invalid"):
        e = {"PATH": f"{self.bin}:/usr/bin:/bin"}
        if broker:
            e["KLT_ARTIFACT_BROKER"] = broker
        return mock.patch.dict(os.environ, e, clear=True)

    def publish(self):
        return sim_common.publish_corner_evidence(self.corners, self.repo)

    def publish_excluded(self, exclude):
        return sim_common.publish_corner_evidence(self.corners, self.repo, exclude=exclude)

    def assert_nothing_written(self):
        self.assertFalse((self.repo / "manifests").exists())

    def test_writes_manifest_and_summary(self):
        self.stub()
        with self.env():
            manifest = self.publish()
        self.assertEqual(manifest, self.repo / "manifests/artifacts/benchx-run1.manifest.json")
        entries = json.loads(manifest.read_text())["entries"]
        self.assertEqual(len(entries), 1)
        self.assertTrue(entries[0]["uri"].startswith("artifact:"))
        summary = manifest.with_suffix("").with_suffix(".md").read_text()
        self.assertIn(entries[0]["sha256"], summary)

    def test_explicit_bench_and_run_id_name_the_manifest(self):
        self.stub()
        with self.env():
            manifest = sim_common.publish_corner_evidence(
                self.corners, self.repo, bench="layout-x", run_id="rec9"
            )
        self.assertEqual(manifest, self.repo / "manifests/artifacts/layout-x-rec9.manifest.json")

    def test_broker_unset_fails_closed(self):
        self.stub()
        with self.env(broker=None), self.assertRaisesRegex(
            sim_common.EvidenceStoreError, "KLT_ARTIFACT_BROKER"
        ):
            self.publish()
        self.assert_nothing_written()

    def test_klt_without_artifact_put_fails_closed(self):
        self.stub(help_rc=2)
        with self.env(), self.assertRaisesRegex(sim_common.EvidenceStoreError, "artifact put"):
            self.publish()
        self.assert_nothing_written()

    def test_klt_missing_fails_closed(self):
        with self.env(), self.assertRaisesRegex(sim_common.EvidenceStoreError, "klt"):
            self.publish()
        self.assert_nothing_written()

    def test_broker_unreachable_fails_closed(self):
        self.stub(put_rc=1)
        with self.env(), self.assertRaisesRegex(sim_common.EvidenceStoreError, "put failed"):
            self.publish()
        self.assert_nothing_written()
        self.assertTrue((self.corners / "tt.log").exists())

    def test_empty_run_writes_nothing(self):
        self.stub()
        (self.corners / "tt.log").unlink()
        with self.env():
            self.assertIsNone(self.publish())
        self.assert_nothing_written()

    def test_existing_manifest_is_not_overwritten(self):
        self.stub()
        with self.env():
            self.publish()
            with self.assertRaisesRegex(sim_common.EvidenceStoreError, "append-only"):
                self.publish()

    def track(self, rel, data: bytes):
        p = self.repo / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        subprocess.run(["git", "-C", str(self.repo), "add", rel], check=True)

    def test_tracked_duplicate_is_skipped_and_listed(self):
        self.stub()
        (self.corners / "dup.gds").write_bytes(b"committed bytes")
        self.track("layout/old/dup.gds", b"committed bytes")
        with mock.patch.object(
            sim_common.subprocess, "run", wraps=sim_common.subprocess.run
        ) as run, self.env():
            manifest = self.publish()
        put = [c.args[0] for c in run.call_args_list
               if c.args[0][:3] == ["klt", "artifact", "put"] and "--manifest" in c.args[0]]
        self.assertEqual(len(put), 1)
        self.assertFalse(any(a.endswith("dup.gds") for a in put[0]))
        self.assertTrue(any(a.endswith("tt.log") for a in put[0]))
        names = [e["name"] for e in json.loads(manifest.read_text())["entries"]]
        self.assertEqual(names, ["tt.log"])
        summary = manifest.with_suffix("").with_suffix(".md").read_text()
        self.assertIn("layout/old/dup.gds", summary)

    def test_same_name_different_bytes_is_stored(self):
        self.stub()
        (self.corners / "dup.gds").write_bytes(b"new bytes")
        self.track("layout/old/dup.gds", b"old bytes")
        with self.env():
            manifest = self.publish()
        names = sorted(e["name"] for e in json.loads(manifest.read_text())["entries"])
        self.assertEqual(names, ["dup.gds", "tt.log"])

    def test_all_duplicates_fail_closed(self):
        self.stub()
        self.track("layout/old/tt.log", b"raw bytes\n")
        with self.env(), self.assertRaisesRegex(
            sim_common.EvidenceStoreError, "already committed"
        ):
            self.publish()
        self.assert_nothing_written()

    def test_untracked_copy_is_not_a_duplicate(self):
        self.stub()
        (self.repo / "loose.txt").write_bytes(b"raw bytes\n")  # present, not tracked
        with self.env():
            manifest = self.publish()
        self.assertEqual(len(json.loads(manifest.read_text())["entries"]), 1)

    def test_excluded_name_is_not_stored_and_listed_in_summary(self):
        self.stub()
        (self.corners / "record.md").write_text("# summary\n")
        with mock.patch.object(
            sim_common.subprocess, "run", wraps=sim_common.subprocess.run
        ) as run, self.env():
            manifest = self.publish_excluded(("record.md",))
        put = [c.args[0] for c in run.call_args_list
               if c.args[0][:3] == ["klt", "artifact", "put"] and "--manifest" in c.args[0]]
        self.assertEqual(len(put), 1)
        self.assertTrue(any(a.endswith("tt.log") for a in put[0]))
        self.assertFalse(any(a.endswith("record.md") for a in put[0]))
        names = [e["name"] for e in json.loads(manifest.read_text())["entries"]]
        self.assertEqual(names, ["tt.log"])
        summary = manifest.with_suffix("").with_suffix(".md").read_text()
        self.assertIn("record.md", summary)
        self.assertIn("committed under reports/", summary)

    def test_all_excluded_fails_closed(self):
        self.stub()
        (self.corners / "tt.log").unlink()
        (self.corners / "record.md").write_text("# summary\n")
        with self.env(), self.assertRaisesRegex(
            sim_common.EvidenceStoreError, "excluded"
        ):
            self.publish_excluded(("record.md",))
        self.assert_nothing_written()

    def test_exclude_matches_staging_relative_path_not_basename(self):
        self.stub()
        (self.corners / "sub").mkdir()
        (self.corners / "sub" / "record.md").write_text("# nested summary\n")
        with self.env():
            manifest = self.publish_excluded(("record.md",))
        names = sorted(e["name"] for e in json.loads(manifest.read_text())["entries"])
        self.assertEqual(names, ["record.md", "tt.log"])
        summary = manifest.with_suffix("").with_suffix(".md").read_text()
        self.assertNotIn("committed under reports/", summary)

    def test_publish_does_not_reload_the_checker_through_the_loader(self):
        """Rule 4's `tracked_hashes()` is called in-module since #848: a
        publish must not re-execute `scripts/ci/check_artifact_manifests.py`
        through `load_script_module` on its way to the duplicate check."""
        self.stub()
        with mock.patch.object(sim_common, "load_script_module") as loader, self.env():
            manifest = self.publish()
        loader.assert_not_called()
        self.assertIsNotNone(manifest)


class SharedPublisherReexportTest(unittest.TestCase):
    """`sim_common` re-exports the shared publisher by identity (issue #848),
    so patching the `sim_common` name is patching the harness's own call
    site, and the rule-4 hashing is one object in the checker and the
    publisher."""

    def test_sim_common_reexports_the_shared_publisher_bindings(self):
        self.assertIs(sim_common.EvidenceStoreError, artifact_store.EvidenceStoreError)
        self.assertIs(sim_common.require_artifact_store, artifact_store.require_artifact_store)
        self.assertIs(
            sim_common.publish_corner_evidence, artifact_store.publish_corner_evidence
        )

    def test_the_sim_harness_no_longer_hosts_the_publisher(self):
        for name in ("_tracked_hashes", "ARTIFACT_MANIFEST_DIR"):
            self.assertFalse(hasattr(sim_common, name), name)
        self.assertEqual(sim_common.publish_corner_evidence.__module__, "artifact_store")

    def test_the_checker_binds_the_shared_rule_4_hashing(self):
        self.assertIs(
            check_artifact_manifests.tracked_hashes, artifact_store.tracked_hashes
        )
        self.assertEqual(artifact_store.tracked_hashes.__module__, "artifact_store")


if __name__ == "__main__":
    unittest.main()
