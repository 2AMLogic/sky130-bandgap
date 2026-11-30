#!/usr/bin/env python3
"""The bench-independent half of the offline `main()` replay harness shared by
the determination / narrative test files (issue #760).

`test_res_array_head_resistance_determination.py` (#638),
`test_res_array_resize_determination.py` (#642) and
`test_trim_range_monotonicity_narrative.py` (#687) each replay a bespoke
runner's `main()` with no fleet, ngspice or PDK: canned measurements
substituted for simulator output and record paths redirected to a temporary
tree inside the repo. Each file was written by pasting the previous one's
replay boilerplate, so the three copies drifted (`fake_setup_record_paths`
took `**_` in two and not the third) and every change to a shared runner
seam had to be applied at three `mock.patch.object` sites. Each bench file
keeps only what it alone varies -- its canned readings, the checks it
asserts, and any seam beyond the five standard ones; this module holds the
rest.

The filename deliberately does not match `test_*.py`, so `unittest discover
--start-directory sim/tests` does not collect it standalone (the convention
`mc_batch_shared.py` set, #536). Import mechanics: discovery puts this
directory on `sys.path`, but `python3 -m unittest sim/tests/<file>.py` does
not -- each bench file inserts this directory before importing this module.
"""

from __future__ import annotations

import json
import shutil
import tempfile
from contextlib import AbstractContextManager, ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

SIM_DIR = Path(__file__).resolve().parent.parent

FAKE_PDK = SimpleNamespace(
    dir=Path("/nonexistent-pdk"),
    installed_commit="pinned-commit",
    variant="sky130A",
    matches_pin=True,
    lib_file=Path("/nonexistent-pdk/sky130.lib.spice"),
)


def replay_main(
    rt,
    readings: dict[str, dict],
    *,
    prefix: str,
    with_snapshot: bool = True,
    extra_patches: tuple[AbstractContextManager, ...] = (),
) -> tuple[int, dict, str]:
    """Run runner module `rt`'s `main()` with canned measurements and
    temp-dir records; return (exit code, parsed record json, record markdown).

    `readings` is keyed by the deck name the runner hands each measurement
    set (the `raw` argument `parse_measurements` receives). `prefix` names
    the temp tree (`<prefix><random>` under the repo root). `with_snapshot`
    is the default of the substituted `setup_record_paths`: a runner that
    passes its own `with_snapshot=` keyword (`res-array-resize`: False) gets
    `None` for the two snapshot slots exactly as the real one returns.
    `extra_patches` are further context managers (`mock.patch.object(...)`)
    entered on top of the five standard seams, for a runner whose `main()`
    reaches beyond them.
    """

    def fake_run_ngspice(run_dir, name, deck, timeout):
        return name, 0, False

    def fake_parse_measurements(raw):
        return dict(readings[raw])

    # The temp tree must sit inside the repo: the record's `links` block and
    # `render_record()` derive repo-relative paths from REPO_ROOT.
    tmp = Path(tempfile.mkdtemp(dir=SIM_DIR.parent, prefix=prefix))
    try:
        def fake_setup_record_paths(here, record_id, *, with_snapshot=with_snapshot):
            records_dir = tmp / "records"
            corners_dir = tmp / "corners" / record_id
            snapshots_dir = tmp / "netlist-snapshots" if with_snapshot else None
            return (
                records_dir,
                snapshots_dir,
                corners_dir,
                records_dir / f"{record_id}.md",
                records_dir / f"{record_id}.json",
                snapshots_dir / f"{record_id}.spice" if with_snapshot else None,
            )

        with ExitStack() as stack:
            for target, attribute, kwargs in (
                (rt, "check_pdk_and_ngspice", {"return_value": FAKE_PDK}),
                (rt, "run_ngspice", {"side_effect": fake_run_ngspice}),
                (rt, "parse_measurements", {"side_effect": fake_parse_measurements}),
                (rt, "setup_record_paths", {"side_effect": fake_setup_record_paths}),
                (rt, "publish_run_evidence", {"return_value": None}),
            ):
                stack.enter_context(mock.patch.object(target, attribute, **kwargs))
            for patcher in extra_patches:
                stack.enter_context(patcher)
            rc = rt.main([])

        record_json = next((tmp / "records").glob("*.json"))
        record_md = next((tmp / "records").glob("*.md"))
        return rc, json.loads(record_json.read_text()), record_md.read_text()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def check_map(record: dict) -> dict[str, bool]:
    return {c["name"]: c["pass"] for c in record["checks"]}


def detail_map(record: dict) -> dict[str, str]:
    return {c["name"]: c["detail"] for c in record["checks"]}
