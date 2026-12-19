#!/usr/bin/env python3
"""Emit a `klt yield` JSON envelope for a `run_mc_untrimmed.py` record (issue #180).

`klt yield` (klayout-tools, pinned by `layout/requirements.txt`) turns a
Monte Carlo sample set + spec limits into a yield estimate that always
carries its confidence interval, Cpk/sigma-to-spec, and a sample-size
verdict -- a machine-checkable envelope alongside this experiment's own
ngspice-driven `record.md`/`record.json` pair, per issue #180's acceptance
criteria and `klt signoff`'s aggregation contract.

This is a post-hoc reader, not part of the simulation run: `klt yield`
consumes a plain sample-set document ({"measurements": [{"name", "samples",
"limits"}, ...]}), which this script builds by re-parsing the `all`-config
mismatch points' raw per-sample `vout` values out of the record's own
`corners/<record_id>/*.log` files (the same files `run_mc_untrimmed.py`
already wrote and the record already cites) -- no new simulation, no new
netlist. Only the `all` config (every family's mismatch active at once) is
included: that is the spec-relevant row the record's own tables single out;
the `pnp`/`resistor`/`mos` isolated re-runs are contributor-breakdown
diagnostics, not independent yield claims (see the record's own caption).
Only *converged* samples are included -- the same `mc_solve_yield` exclusion
`run_mc_untrimmed.py` applies (issue #10's startup artifact is not a
mismatch datum) -- so the sample count and yield figure this emits are
directly comparable to the record's own table, not a re-definition of it.
The excluded draws are counted, not silently dropped: each measurement
declares their number as ``censored`` (issue #435). `klt yield` keeps them
out of the yield's numerator and denominator alike -- the same convention --
and warns that the empirical yield is conditional on the draws that reached
the operating solution, so an envelope carries both counts the record's
table does: draws reaching the operating solution, and draws landing in the
window.

Negative control (issue #435)
-----------------------------
`klt yield` grades a campaign's own self-report, and one that declares no
negative control is flagged ``not_declared``: a yield statistic that has
never been shown to detect a bad design is not evidence (klayout-tools
`docs/cli/yield.md#negative-control`). A `--yield-campaign` record carries,
per temperature, a negative-control point -- the same deck at the same seed
with every device family's mismatch scaled up (`.param mismatch_factor=3`)
-- and declares it in ``experiment.yield_campaign.negative_control``. This
script reads that declaration and those points' own draws back
(``klt_yield_common.negative_control_points()``) and emits each as its
measurement's ``negative_control`` block: samples and censored count from
the record's corner files, description from the record, none of it composed
here. A record that declares no campaign declares no control, as before.

Usage
-----
    sim/monte-carlo-untrimmed/emit_klt_yield.py <record_id>
    sim/monte-carlo-untrimmed/emit_klt_yield.py <record_id> --envelope-id <new_id> [--reason <why>]

Writes `sim/monte-carlo-untrimmed/records/<record_id>-klt-yield.json` (the
raw `klt yield --format json` payload) and prints a one-line summary per
temperature. Exit status: 0 on success, 1 if `klt` or its native extension is
unavailable (in which case the record must say so per issue #180's
acceptance criteria), the expected corner logs are missing, or a file this
run would write already exists -- `records/*` is append-only, so an envelope
already minted for the record is never rewritten in place (see "Re-minting"
below) -- and 2 if `klt yield` itself reports an error.

Repo-relative provenance (issue #288)
-------------------------------------
`klt yield` echoes the sample-set path it was *invoked with* straight back
into its own report's top-level `samples` field, so invoking it with an
absolute path bakes a machine-local path into committed evidence -- exactly
the hazard klayout-tools' `docs/design-evidence-tiers.md`'s "Provenance hygiene in
evidence records" section warns about, and enough on its own to make the
envelope uncitable from `signoff/block-manifest.json` (`klt signoff` cannot
resolve that path on any other machine). This script therefore runs `klt
yield` with ``cwd=REPO_ROOT`` and hands it the sample set's **repo-relative**
path, so `samples` is portable by construction rather than by post-hoc
scrubbing.

Re-minting (issue #288)
-----------------------
`records/*` is append-only (`sim/README.md`), so a previously committed
envelope is never rewritten in place. ``--envelope-id <new_id>`` re-mints the
envelope for an already-committed record's corner logs under a *new* record
id -- writing `<new_id>-klt-yield-input.json`, `<new_id>-klt-yield.json` and a
`<new_id>-klt-yield.md` note that names the source record and the newest
envelope already on file for it -- and leaves the source record's own
`.json`/`.md` (and every earlier envelope) untouched. The note's **Reason**
line is whatever ``--reason <why>`` states; the renderer invents none, because
a re-mint's cause (a harness fix, a `klt` bump, ...) is the caller's to record,
and the note asserts nothing about how its figures compare to the superseded
envelope's. It refuses to overwrite an existing file. So does the bare invocation above
(issue #713): a record whose `<record_id>-klt-yield{,-input}.json` already
exists is refused rather than rewritten -- re-mint a committed record under
`--envelope-id <new_id>`, and delete the uncommitted envelope first to regrade
one that is not yet committed.

The `all`-config constants, the sample loader and the `klt yield` path/note
resolvers are shared with the runner and `qualify_dr005.py` through
`klt_yield_common.py` (issue #811). `run_mc_untrimmed.py` itself is imported
only inside `main()`'s record-completion branch, so this offline reader never
loads the fleet request/collection code.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SIM_DIR = HERE.parent
REPO_ROOT = SIM_DIR.parent

sys.path.insert(0, str(SIM_DIR / "bin"))
sys.path.insert(0, str(HERE))
import klt_yield_common  # noqa: E402
from klt_yield_common import (  # noqa: E402
    TEMPS_C,
    corner_id_for,
    load_vout_samples,  # noqa: F401  -- re-exported; the bench tests read it off this module
    measurement_name,
    negative_control_corner_id_for,
    read_draws,
)
# Re-exported: the public surface this module has always had for the bench's
# `all`-config contract, read off `emit_klt_yield` by its tests and by
# `sim/tests/test_mc_untrimmed_batch.py` (issue #811).
from klt_yield_common import (  # noqa: E402, F401  -- re-exported
    MM_SECTION,
    OPERATING_VOUT_V,
    SUPPLY_V,
)
from sim_common import RATIFIED_VREF_WINDOW_V  # noqa: E402

#: `<YYYYMMDD>-<HHMMSS>-<short-sha>`, this repo's record-id shape (see
#: `sim/README.md`). Applied to `--envelope-id` too, so a re-minted envelope
#: is named the same way every other record in this tree is.
RECORD_ID_RE = re.compile(r"[0-9]{8}-[0-9]{6}-[0-9a-f]+")


def build_sample_set(record_id: str, record: dict) -> dict:
    """The `klt yield` sample-set document for ``record_id``'s `all` points.

    One measurement per temperature: its converged draws, its count of draws
    that did not reach the operating solution (``censored``), the ratified
    window as its limits and -- when the record is a yield campaign -- its
    negative control, read back from the record's own declaration and control
    points. Raises ``ValueError`` (via ``negative_control_points()``) for a
    record that declares a campaign but does not carry the control it
    declares; nothing is written in that case."""
    corners_dir = HERE / "corners" / record_id
    declaration, control_points = klt_yield_common.negative_control_points(record)
    measurements = []
    for t in TEMPS_C:
        corner_id = corner_id_for(t)
        _source, _data, samples, censored = read_draws(corners_dir / f"{corner_id}.log")
        measurement = {
            "name": measurement_name(t),
            "unit": "V",
            "samples": samples,
            "censored": censored,
            "limits": {"min": RATIFIED_VREF_WINDOW_V[0], "max": RATIFIED_VREF_WINDOW_V[1]},
            "source_corners": [corner_id],
        }
        control = control_points.get(negative_control_corner_id_for(t))
        if control is not None:
            _source, _data, control_samples, control_censored = read_draws(
                corners_dir / f"{control['corner_id']}.log"
            )
            measurement["negative_control"] = {
                "samples": control_samples,
                "censored": control_censored,
                "description": declaration["description"],
            }
        measurements.append(measurement)
    return {"measurements": measurements}


def rel_to_repo(path: Path) -> str:
    """``path`` as a repo-relative string, or its own string if it is outside.

    Only ever used for human-facing messages. Never raises: a caller pointing
    this harness at a records directory outside the repo (a test fixture, a
    scratch copy) should get the message it asked for, not a traceback from
    ``Path.relative_to``.
    """
    try:
        return str(path.resolve().relative_to(REPO_ROOT))
    except ValueError:
        return str(path)


def run_klt_yield(sample_set_path: Path) -> subprocess.CompletedProcess[str]:
    """Invoke `klt yield` on ``sample_set_path`` from the repo root, passing a
    **repo-relative** path (issue #288).

    `klt yield` copies the path it was invoked with verbatim into its report's
    own top-level ``samples`` field. Handing it an absolute path therefore
    leaks the producing machine's directory layout into committed evidence and
    makes the envelope unresolvable -- and so uncitable -- anywhere else. The
    relative path is only meaningful with a matching working directory, hence
    ``cwd=REPO_ROOT``: the two must be changed together.
    """
    return subprocess.run(
        [
            "klt",
            "yield",
            str(sample_set_path.resolve().relative_to(REPO_ROOT)),
            "--format",
            "json",
        ],
        capture_output=True,
        text=True,
        cwd=REPO_ROOT,
    )


def render_remint_note(
    *,
    envelope_id: str,
    record_id: str,
    payload: dict,
    superseded: Path | None,
    reason: str | None = None,
) -> str:
    """The `<envelope_id>-klt-yield.md` breadcrumb for a re-minted envelope.

    `sim/README.md`'s append-only rule requires a correction to mint a *new*
    record that names the prior one via **Supersedes** rather than edit it, so
    a re-mint that writes only JSON would lose the reason it exists. The note
    states only what it is told: the envelope superseded, if one is on file
    (`superseded`), and the caller's `reason`, if one was given. It assumes
    neither -- a re-mint's cause is the caller's to record, not this
    renderer's to narrate -- and says nothing about how the figures compare
    to the superseded envelope's.
    """
    reason = " ".join(reason.split()) if reason is not None else ""
    lines = [
        f"# `klt yield` envelope re-mint — `{envelope_id}`",
        "",
        f"- **Envelope record id**: `{envelope_id}`",
        f"- **Source record**: [`{record_id}`](./{record_id}.md) — this envelope uses",
        f"  the record's converged `all`-config samples from `corners/{record_id}/`.",
        "- **Supersedes**: "
        + (
            f"`{superseded.name}` (this invocation leaves it untouched)"
            if superseded is not None
            else "(none — no earlier `*-klt-yield.json` envelope is on file for this "
            "source record)"
        ),
        "- **Reason**: " + (reason or "No reason given."),
        f"- **`samples` (this envelope)**: `{payload.get('samples')}`",
        f"- **Status**: `{payload.get('status')}` — "
        f"{payload.get('measurement_count')} measurements, "
        f"{(payload.get('source') or {}).get('sample_count')} samples.",
        "",
        "## Measurements",
        "",
        "| measurement | n | empirical yield | 95% CI | Cpk |",
        "|---|---|---|---|---|",
    ]
    for m in payload.get("measurements", []):
        emp = (m.get("yield") or {}).get("empirical") or {}
        ci = emp.get("confidence_interval") or {}
        cap = m.get("capability") or {}
        lines.append(
            f"| `{m.get('name')}` | {m.get('n')} | {emp.get('estimate'):.4f} | "
            f"[{ci.get('low'):.4f}, {ci.get('high'):.4f}] | {cap.get('cpk'):.4f} |"
        )
    lines += ["", "The figures above are `klt yield`'s output for this invocation.", ""]
    return "\n".join(lines)


def latest_prior_envelope(record_id: str) -> Path | None:
    """`klt_yield_common.latest_prior_envelope()` under this script's `records/`."""
    return klt_yield_common.latest_prior_envelope(HERE / "records", record_id)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        description="Emit a `klt yield` JSON envelope for a run_mc_untrimmed.py record."
    )
    parser.add_argument("record_id", help="the Monte Carlo record whose corner logs to read")
    parser.add_argument(
        "--envelope-id",
        default=None,
        metavar="ID",
        help=(
            "re-mint the envelope under this new record id instead of the source "
            "record's own, leaving the source record and any earlier envelope "
            "untouched (records/* is append-only -- see sim/README.md)"
        ),
    )
    parser.add_argument(
        "--reason",
        default=None,
        metavar="WHY",
        help=(
            "why the --envelope-id re-mint exists, recorded as the note's "
            "**Reason** line; requires --envelope-id (only a re-mint writes a note)"
        ),
    )
    args = parser.parse_args(argv)
    if args.reason is not None and args.envelope_id is None:
        parser.error("--reason records why a --envelope-id re-mint exists; it needs --envelope-id")

    record_id = args.record_id
    if not RECORD_ID_RE.fullmatch(record_id):
        parser.error(f"record_id must look like <YYYYMMDD>-<HHMMSS>-<short-sha>; got {record_id!r}")
    remint = args.envelope_id is not None
    envelope_id = args.envelope_id if remint else record_id
    if not RECORD_ID_RE.fullmatch(envelope_id):
        parser.error(
            f"--envelope-id must look like <YYYYMMDD>-<HHMMSS>-<short-sha>; got {envelope_id!r}"
        )
    if remint and envelope_id == record_id:
        parser.error("--envelope-id must differ from the source record_id")

    records_dir = HERE / "records"
    record_json = records_dir / f"{record_id}.json"
    if not record_json.is_file():
        print(f"error: no such record: {record_json}", file=sys.stderr)
        return 1
    record = json.loads(record_json.read_text())

    sample_set_path, out_path, note_path = klt_yield_common.klt_yield_paths(records_dir, envelope_id)
    # Append-only: a re-mint adds a record, it never overwrites one -- and a
    # bare emission is no different (issue #713). An envelope (or note) already
    # on disk under this ID means rewriting it in place, which `sim/README.md`
    # forbids -- so refuse rather than clobber. Checked before the `klt` probe
    # below: a collision is wrong whether or not `klt` is installed.
    reserved_paths = [sample_set_path, out_path, note_path]
    if remint:
        # A re-mint must also not collide with a record pair filed under this ID.
        reserved_paths.extend([
            records_dir / f"{envelope_id}.json",
            records_dir / f"{envelope_id}.md",
        ])
    for path in reserved_paths:
        if path.exists():
            remedy = (
                "pick an unused --envelope-id"
                if remint
                else "to re-mint a committed record's envelope, pass "
                "--envelope-id <new_id>; to regrade a record that is not yet "
                "committed, delete the uncommitted file and re-run"
            )
            print(
                f"error: {rel_to_repo(path)} already exists; "
                f"records/* is append-only (sim/README.md) -- {remedy}",
                file=sys.stderr,
            )
            return 1

    if not shutil.which("klt"):
        print(
            "klt not found on PATH -- cannot emit a klt yield envelope; the "
            "record must state this rather than silently omitting it (issue #180)",
            file=sys.stderr,
        )
        return 1

    try:
        sample_set = build_sample_set(record_id, record)
    except ValueError as exc:
        # A campaign record must carry the control it declares; minting an
        # envelope without it would grade a control nobody drew.
        print(f"error: {rel_to_repo(record_json)}: {exc}", file=sys.stderr)
        return 1
    sample_set_path.write_text(json.dumps(sample_set, indent=2) + "\n")

    proc = run_klt_yield(sample_set_path)
    if proc.returncode != 0:
        print(proc.stdout, file=sys.stdout)
        print(proc.stderr, file=sys.stderr)
        print(
            f"error: klt yield exited {proc.returncode} -- see stderr above; the "
            "record must disclose this rather than silently omitting the envelope",
            file=sys.stderr,
        )
        return 2

    out_path.write_text(proc.stdout if proc.stdout.endswith("\n") else proc.stdout + "\n")
    payload = json.loads(proc.stdout)

    if remint:
        note_path.write_text(
            render_remint_note(
                envelope_id=envelope_id,
                record_id=record_id,
                payload=payload,
                superseded=latest_prior_envelope(record_id),
                reason=args.reason,
            )
        )
    else:
        # Complete the record: this envelope is meant to sit "alongside" the
        # ngspice-driven record (issue #180's acceptance criteria), so fold its
        # links and a summary table into record.md/record.json now that it
        # exists -- both files are otherwise still exactly what
        # run_mc_untrimmed.py wrote a moment ago in the same, still-uncommitted
        # run; this is completing that record's generation, not editing a
        # published one (see sim/README.md's append-only rule, which governs
        # already-committed records). A `--envelope-id` re-mint deliberately
        # skips this step: by then the source record IS published.
        #
        # The runner is imported here and only here: `render_record` and the
        # `HERE`-bound `klt_yield_links` are the two things this offline
        # reader needs from it, and a module-level import made every
        # `emit_klt_yield` consumer load the fleet request/collection code
        # (issue #811).
        import run_mc_untrimmed  # noqa: E402  (HERE is on sys.path)

        for key, value in run_mc_untrimmed.klt_yield_links(record_id):
            record["links"][key] = value
        record_json.write_text(json.dumps(record, indent=2) + "\n")
        record_md = HERE / "records" / f"{record_id}.md"
        record_md.write_text(run_mc_untrimmed.render_record(record))
        print(f"record updated:             {rel_to_repo(record_md)}")

    print(f"klt yield envelope written: {rel_to_repo(out_path)}")
    print(f"sample-set input written:   {rel_to_repo(sample_set_path)}")
    print(f"envelope samples field:     {payload.get('samples')}")
    if remint:
        print(f"re-mint note written:       {rel_to_repo(note_path)}")
    for m in payload.get("measurements", []):
        emp = m.get("yield", {}).get("empirical", {})
        control = m.get("negative_control") or {}
        verdict = ""
        if control:
            ctl = (control.get("yield") or {}).get("empirical", {}).get("estimate")
            verdict = (
                f" negative_control={control.get('verdict')}"
                + (f" (control yield={ctl:.4f})" if ctl is not None else "")
            )
        print(
            f"  {m['name']:<16} n={m.get('n')} censored={m.get('censored', 0)} "
            f"empirical yield={emp.get('estimate'):.4f} "
            f"CI=[{emp.get('confidence_interval', {}).get('low'):.4f}, "
            f"{emp.get('confidence_interval', {}).get('high'):.4f}] "
            f"(confidence={emp.get('confidence')}){verdict}"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
