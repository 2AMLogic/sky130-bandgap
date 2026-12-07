#!/usr/bin/env python3
"""One artifact-store publisher for every flow that stores raw evidence
(issue #848).

Every `sim/` harness and the routed layout flow end the same way: the run's
raw outputs go to the fleet artifact store, and only the manifest `klt
artifact put` returns plus a `.md` summary are committed
(`manifests/artifacts/README.md`). The publisher that does this -- and the
rule-4 hashing it shares with the CI checker ("no stored object's bytes are
also committed", `check_artifact_manifests.py`) -- live here once:

* `ARTIFACT_MANIFEST_DIR` -- where manifests and summaries are written;
* `EvidenceStoreError` -- the fail-closed error every caller catches;
* `require_artifact_store()` -- the pre-flight `klt artifact put` probe;
* `tracked_hashes()` -- `{sha256: tracked path}` for a repo root, rule 4's
  one hashing, which the checker imports rather than defining;
* `publish_corner_evidence()` -- the publisher itself.

Why this directory. The publisher grew up in `sim/bin/sim_common.py` (issue
#424), so `layout/bin/publish_layout_evidence.py` (issue #426) had to import
the whole sim harness to reach three names -- the one `layout/bin` ->
`sim/bin` edge still standing after #538, #555 and #727 made this directory
the home for helpers both trees use. And because rule 4's `tracked_hashes()`
lived in the checker while the publisher lived in `sim/bin`,
`_tracked_hashes()` re-executed the checker through `load_script_module(...
cached=False)` on every publish. Colocating the two deletes that hop, and
registering this file in `attest_inventories.HARNESS_SHARED_HELPERS` puts
the publisher under the item-9 freshness gate, which hashed only
`sim/bin/*.py` and `mos_flavour.py` while the publisher reached outside
that set at runtime.

Consumers put this directory on `sys.path` and `from artifact_store import
...`. `sim/bin/sim_common.py` re-exports the three public names so every
runner's and every test's `sim_common.<name>` seam keeps working;
`publish_layout_evidence.py` imports the module directly. Standard library
plus `content_hash` (a sibling) only; `klt` is invoked, never imported.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Iterable
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

# `content_hash` is a sibling; scripts/ci/tests/* load this file by path, so
# sys.path[0] is not this directory and the insert above is load-bearing.
from content_hash import sha256_file  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[2]
ARTIFACT_MANIFEST_DIR = Path("manifests") / "artifacts"


def tracked_hashes(root: Path) -> dict[str, str]:
    """`{sha256: tracked path}` for every git-tracked regular file under
    `root` -- the one copy of rule 4's hashing, read by the checker for every
    manifest and by the publisher for every run. Fails closed if git cannot
    list the files."""
    out = subprocess.run(
        ["git", "-C", str(root), "ls-files", "-z"], capture_output=True, check=True
    ).stdout.decode()
    hashes: dict[str, str] = {}
    for rel in filter(None, out.split("\0")):
        p = root / rel
        if p.is_file() and not p.is_symlink():
            hashes.setdefault(sha256_file(p), rel)
    return hashes


class EvidenceStoreError(RuntimeError):
    """The artifact store cannot take this run's raw outputs. Fail closed:
    there is no fallback that commits the bytes to git."""


def require_artifact_store() -> None:
    """Raise `EvidenceStoreError` unless `klt artifact put` can run here.

    Checked before a campaign starts (`sim_common.setup_record_paths()`) so a
    missing broker costs nothing, and again by `publish_corner_evidence()`.
    """
    if not os.environ.get("KLT_ARTIFACT_BROKER"):
        raise EvidenceStoreError(
            "$KLT_ARTIFACT_BROKER is unset: new sim evidence goes to the artifact "
            "store and is never committed as bytes (see manifests/artifacts/README.md)"
        )
    if shutil.which("klt") is None:
        raise EvidenceStoreError("klt is not on PATH; cannot store sim evidence")
    probe = subprocess.run(
        ["klt", "artifact", "put", "--help"], capture_output=True, text=True
    )
    if probe.returncode != 0:
        raise EvidenceStoreError(
            "this klt has no `artifact put` (need klayout-tools 7e3561f or later)"
        )


def _tracked_hashes(repo_root: Path) -> dict[str, str]:
    """`tracked_hashes()` failing closed as `EvidenceStoreError`."""
    try:
        return tracked_hashes(repo_root)
    except (subprocess.CalledProcessError, OSError) as err:
        raise EvidenceStoreError(f"cannot list tracked files in {repo_root}: {err}") from err


def publish_corner_evidence(
    corners_dir: Path,
    repo_root: Path | None = None,
    *,
    bench: str | None = None,
    run_id: str | None = None,
    exclude: Iterable[str] = (),
) -> Path | None:
    """Store every file under `corners_dir` (the run's raw per-corner outputs,
    git-ignored) in the artifact store and commit-ready metadata beside it.

    Writes `manifests/artifacts/<bench>-<run-id>.manifest.json` (from
    `klt artifact put --manifest`) and a `.md` summary (name, size, sha256 per
    object); returns the manifest path, or `None` for an empty run. `<bench>`
    and `<run-id>` come from `sim/<bench>/corners/<run-id>/` unless passed
    explicitly (the layout flow stages outside that tree, issue #426).

    `exclude` names staging-relative paths (issue #657: the summary files the
    layout flow commits under `reports/<record-id>/` after publish) that are
    neither stored nor listed in the manifest -- rule 4 of
    scripts/ci/check_artifact_manifests.py forbids storing bytes that are also
    committed, and at publish time the copies do not exist yet, so the caller
    must name them. The summary lists each as "committed under reports/". If
    every staged file is excluded this raises, like an all-duplicate run.

    Files whose sha256 equals a tracked file's (the flow is deterministic, so
    older records may already commit identical bytes) are not stored, because
    rule 4 of scripts/ci/check_artifact_manifests.py forbids it; the summary
    lists each as "already committed at <path>". If every file is such a
    duplicate the run is not a new record and this raises.

    Fail closed: any failure raises `EvidenceStoreError` before the manifest
    or summary is written. The raw files stay in the ignored directory.
    """
    repo_root = repo_root or REPO_ROOT
    require_artifact_store()
    excluded_names = frozenset(exclude)
    files = sorted(p for p in corners_dir.rglob("*") if p.is_file())
    if not files:
        return None
    excluded = [f for f in files if f.relative_to(corners_dir).as_posix() in excluded_names]
    files = [f for f in files if f not in excluded]
    if not files:
        raise EvidenceStoreError(
            f"all {len(excluded)} staged file(s) are excluded from the artifact "
            f"store (e.g. {excluded[0].name}); nothing would be stored"
        )
    bench = bench or corners_dir.parent.parent.name
    run_id = run_id or corners_dir.name
    out_dir = repo_root / ARTIFACT_MANIFEST_DIR
    manifest = out_dir / f"{bench}-{run_id}.manifest.json"
    summary = manifest.with_name(f"{bench}-{run_id}.md")
    if manifest.exists() or summary.exists():
        raise EvidenceStoreError(f"{manifest} already exists: evidence is append-only")
    tracked = _tracked_hashes(repo_root)
    skipped: list[tuple[Path, str, str]] = []
    kept: list[Path] = []
    for f in files:
        digest = sha256_file(f)
        if digest in tracked:
            skipped.append((f, digest, tracked[digest]))
        else:
            kept.append(f)
    if not kept:
        raise EvidenceStoreError(
            f"all {len(files)} staged file(s) are already committed byte-for-byte "
            f"(e.g. {skipped[0][2]}); an all-duplicate run is not a new record"
        )
    files = kept
    with tempfile.TemporaryDirectory() as tmp:
        staged = Path(tmp) / manifest.name
        proc = subprocess.run(
            ["klt", "artifact", "put", "--manifest", str(staged), "--format", "json",
             *map(str, files)],
            capture_output=True, text=True, cwd=repo_root,
        )
        if proc.returncode != 0 or not staged.is_file():
            raise EvidenceStoreError(
                f"klt artifact put failed (rc={proc.returncode}): "
                f"{(proc.stderr or proc.stdout).strip()[:500]}"
            )
        text = staged.read_text()
        entries = json.loads(text)["entries"]
        if len(entries) != len(files) or any(
            not str(e.get("uri", "")).startswith("artifact:") for e in entries
        ):
            raise EvidenceStoreError("klt artifact put returned an unexpected manifest")
        out_dir.mkdir(parents=True, exist_ok=True)
        manifest.write_text(text)
    lines = [
        f"# Evidence manifest: {bench} / {run_id}", "",
        f"Raw outputs live in the fleet artifact store, not in git. Manifest: "
        f"`{manifest.relative_to(repo_root)}`; check with "
        f"`klt artifact verify {manifest.relative_to(repo_root)}`.", "",
        "| name | size (bytes) | sha256 |", "|---|---:|---|",
        *(f"| {e.get('name', '')} | {e['size']} | {e['sha256']} |" for e in entries), "",
    ]
    if excluded:
        lines += [
            "Not stored (excluded from the store; committed under reports/):", "",
            "| name |", "|---|",
            *(f"| {f.relative_to(corners_dir).as_posix()} |" for f in excluded), "",
        ]
    if skipped:
        lines += [
            "Not stored (identical bytes are already tracked in git):", "",
            "| name | sha256 | already committed at |", "|---|---|---|",
            *(f"| {f.name} | {d} | `{t}` |" for f, d, t in skipped), "",
        ]
    summary.write_text("\n".join(lines))
    return manifest
