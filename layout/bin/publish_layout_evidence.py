#!/usr/bin/env python3
"""Store a layout flow's raw outputs in the fleet artifact store (issue #426).

Thin CLI over `scripts/ci/artifact_store.publish_corner_evidence()`, the one
publisher the sim harness also publishes through (issue #848), so the layout
flows share it rather than duplicating it -- and import nothing from
`sim/bin` to reach it.

  publish_layout_evidence.py check
      Exit non-zero unless `klt artifact put` can run here. The flow calls
      this before creating any directory.
  publish_layout_evidence.py publish STAGING_DIR --bench NAME --run-id ID
      Write manifests/artifacts/<NAME>-<ID>.manifest.json (+ .md summary) for
      every file under STAGING_DIR. Fails closed; no local fallback.
      --exclude NAME (repeatable) keeps NAME (a staging-relative path) out of
      the store and manifest -- for the summary files the flow commits under
      reports/<record-id>/ instead (issue #657).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "scripts" / "ci"))
import artifact_store  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check")
    pub = sub.add_parser("publish")
    pub.add_argument("staging_dir", type=Path)
    pub.add_argument("--bench", required=True)
    pub.add_argument("--run-id", required=True)
    pub.add_argument(
        "--exclude",
        action="append",
        default=[],
        metavar="NAME",
        help="staging-relative path to keep out of the store and manifest "
        "(committed under reports/ instead); repeatable",
    )
    args = ap.parse_args(argv)
    try:
        artifact_store.require_artifact_store()
        if args.cmd == "publish":
            manifest = artifact_store.publish_corner_evidence(
                args.staging_dir, REPO_ROOT,
                bench=args.bench, run_id=args.run_id, exclude=args.exclude,
            )
            if manifest is None:
                print("publish_layout_evidence: staging dir is empty", file=sys.stderr)
                return 1
            print(manifest)
    except artifact_store.EvidenceStoreError as err:
        print(f"publish_layout_evidence: {err}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
