#!/usr/bin/env python3
"""Shared helpers for the bespoke `sim/*/run_*.py` experiment scripts.

`sim/bin/corner-run.py` drives exactly one deterministic deck per PVT point
via `experiment.json` entries. The Monte Carlo / chained-resistor-array
experiments under `sim/` don't fit that shape, so they're bespoke scripts
instead -- but they still reuse `corner-run.py`'s PDK resolution, pin
enforcement, xschem netlisting, and tool-version/git-provenance helpers by
import, plus deck-building, logging, and record-rendering helpers defined
here. See each function's/class's own docstring for what it does and which
issue introduced it.

Two import-mechanics quirks worth knowing up front:

- `load_corner_run()` loads `corner-run.py` via an `importlib` shim, because
  its filename has a dash and so isn't a valid Python module name.
- This file's own name (`sim_common.py`) IS a valid identifier, so callers
  import it normally (after adding `sim/bin` to `sys.path`) -- no shim
  needed here.

Bench-family helpers no longer accrete here: each bench family gets its own
sibling module instead, as the post-layout family did with
`post_layout_common.py` (issue #16) and the psrr-injector family with
`injector_common.py` (issue #557).

For the history of which issue added which helper, see
`git log -p -- sim/bin/sim_common.py`.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable, Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from types import ModuleType

BIN_DIR = Path(__file__).resolve().parent
SIM_DIR = BIN_DIR.parent
SPICEINIT_FILE = SIM_DIR / "spiceinit"
REPO_DIR = SIM_DIR.parent
ARTIFACT_MANIFEST_DIR = Path("manifests") / "artifacts"

sys.path.insert(0, str(REPO_DIR / "scripts" / "ci"))

from content_hash import sha256_file  # noqa: E402
from script_module import load_script_module  # noqa: E402


@dataclass(frozen=True)
class MismatchPoint:
    """One ngspice invocation: a (section, temperature, seed, N) tuple.

    Shared shape across the three mismatch-Monte-Carlo experiments' local
    `Point` classes (issue #194): `pnp-mismatch/run_pnp_mismatch.py` and
    `error-amp-offset-mc/run_amp_offset_mc.py` use this directly.
    `monte-carlo-untrimmed/run_mc_untrimmed.py` additionally sweeps a
    `config` axis (`"all"|"pnp"|"resistor"|"mos"`) the other two don't have,
    so it subclasses this and adds just that one field rather than polluting
    the two callers that don't use it.
    """

    corner_id: str
    section: str
    temp_c: float
    seed: int
    samples: int
    role: str  # "mismatch" | "control" | "seed-check"
    purpose: str


def csv_list(value: str) -> list[str]:
    """Split a `--process`-style comma-separated flag value into stripped,
    non-empty tokens.

    Shared by `corner-run.py`'s and the post-layout benches'
    `--process`/`--temp`/`--supply` `type=` callbacks (issue #313) -- both
    previously carried byte-for-byte private copies of this function.
    """
    return [v.strip() for v in value.split(",") if v.strip()]


def csv_floats(value: str) -> list[float]:
    """Like `csv_list()`, but float-casts each token (for `--temp`/`--supply`)."""
    return [float(v) for v in csv_list(value)]


def add_common_args(
    parser: argparse.ArgumentParser,
    *,
    timeout_default: int | None,
    samples_default: int | None = None,
    timeout_help: str | None = None,
) -> None:
    """Add the `--author`/`--supersedes`/`--timeout`/`--allow-pdk-mismatch`/
    `--dry-run` flags every bespoke `run_*.py` script's `parse_args()`
    hand-rolled identically (and, when `samples_default` is given, the
    `--samples` flag three of those scripts also duplicated) (issue #207).

    Callers add any script-specific flags (e.g. `res-array-resize/
    run_res_array_resize.py`'s `--explore`) to `parser` first, then call this
    to append the shared set -- `--samples` (when requested) is added first
    within this call so its position matches the pre-existing scripts, where
    it was always the first flag added.

    `timeout_default=None` leaves `--timeout` unset so the caller can resolve
    it after parsing -- the two Monte Carlo runners pick a batch-only default
    that way, because on the fleet `--timeout` bounds one sample rather than a
    whole point (issue #528). Such a caller should pass `timeout_help` to say
    so; the default help text describes the per-point meaning.
    """
    if samples_default is not None:
        parser.add_argument(
            "--samples", type=int, default=samples_default, help="Monte Carlo samples per point"
        )
    parser.add_argument("--author", default="", help="record author (default: git user.email)")
    parser.add_argument("--supersedes", default="", help="record id this run supersedes")
    parser.add_argument(
        "--timeout", type=int, default=timeout_default,
        help=timeout_help or "per-point ngspice timeout (s)",
    )
    parser.add_argument(
        "--allow-pdk-mismatch",
        action="store_true",
        help="run even if the installed PDK differs from the sim/pdk.json pin",
    )
    parser.add_argument("--dry-run", action="store_true", help="print the plan, write nothing under sim/")


#: `--batch-capacity-wait-s` default for every harness that can submit to the
#: Spot batch fleet: how long one `klt sim` submission waits for Spot capacity
#: (with backoff) before failing instead. The fleet is vCPU-budgeted, so a burst
#: of submissions gets `batch_no_capacity` and this is what keeps a submit
#: waiting rather than failing the step outright.
DEFAULT_BATCH_CAPACITY_WAIT_S = 3600.0

#: `--batch-runner-version-check` default: `klt`'s runner/client version-skew
#: policy. `"enforce"` refuses a run against a skewed fleet runner; `"warn"`
#: proceeds and says so.
DEFAULT_BATCH_RUNNER_VERSION_CHECK = "enforce"

#: The canonical `--help` text for the two batch flags whose wording is the same
#: for every bench. Before issue #544 each of the six harnesses carried its own
#: copy of these two strings and they had drifted into three wordings apiece, so
#: `--help` for the same flag read differently depending on which bench you
#: asked. They are module constants rather than literals inside
#: `add_batch_args()` so a test can assert the rendered `--help` of every bench
#: against the one source (`sim/tests/test_batch_cli_flags.py`).
BATCH_CAPACITY_WAIT_HELP = (
    "batch only: wait this long for Spot capacity per submission "
    f"(default {DEFAULT_BATCH_CAPACITY_WAIT_S:g})"
)
BATCH_RUNNER_VERSION_CHECK_HELP = (
    "batch only: klt runner/client version-skew policy "
    f"(default {DEFAULT_BATCH_RUNNER_VERSION_CHECK})"
)


def add_batch_args(parser: argparse.ArgumentParser, *, backend_help: str) -> None:
    """Add the `--backend`/`--batch-capacity-wait-s`/`--batch-runner-version-check`
    flag block that six production harnesses each hand-rolled identically in
    their own `parse_args()` -- `corner-run.py`, `post_layout_common.py`, both
    Monte Carlo runners and both PSRR injector benches (issue #544).

    This finishes for the batch flag set what `add_common_args()` above did for
    `--author`/`--timeout`/... in issue #207: the batch flags landed *beside*
    that helper instead of inside it, and by six copies in they had drifted --
    `type`/`default`/`choices` still agreed but the help text had split into
    three wordings for each of the two flags canonicalised here.

    It is a sibling of `add_common_args()` rather than an `add_common_args(...,
    batch_flags=True)` parameter because only two of those six callers (the two
    Monte Carlo runners) call `add_common_args()` at all -- the other four
    hand-roll their own `--author`/`--timeout`/`--dry-run` set with per-bench
    help text and per-bench extra flags interleaved, so a parameter on that
    helper would have been unusable by four of the six. Flags are listed in
    `--help` in the order they are added, so callers put this call exactly where
    their `--backend` block already was.

    `backend_help` is required and has no default because `--backend`'s help
    legitimately differs per bench: `corner-run.py` and `post_layout_common.py`
    each name their own enabled-slug set, the Monte Carlo runners describe a
    per-point `klt sim` Monte Carlo request, and the PSRR benches describe a
    per-point grid. Only the two flags whose text was identical in intent across
    all six are canonicalised here.

    The genuinely per-bench batch flags (`--batch-hosts`,
    `--batch-max-concurrent-jobs`, `--batch-max-jobs`, `--batch-resume`) stay in
    the benches that implement them -- no bench should advertise a flag its own
    backend ignores -- so callers add those around this call.
    """
    parser.add_argument(
        "--backend",
        choices=("local", "batch"),
        default="local",
        help=backend_help,
    )
    parser.add_argument(
        "--batch-capacity-wait-s",
        type=float,
        default=DEFAULT_BATCH_CAPACITY_WAIT_S,
        help=BATCH_CAPACITY_WAIT_HELP,
    )
    parser.add_argument(
        "--batch-runner-version-check",
        choices=("enforce", "warn"),
        default=DEFAULT_BATCH_RUNNER_VERSION_CHECK,
        help=BATCH_RUNNER_VERSION_CHECK_HELP,
    )


#: The canonical `--help` text for the `-j`/`--jobs` flag the two PVT-matrix
#: runners (`corner-run.py` and the post-layout benches, through
#: `post_layout_common.parse_post_layout_args()`) share. A module constant for
#: the same reason `BATCH_CAPACITY_WAIT_HELP` is: a test asserts the rendered
#: `--help` of every bench against this one source (issue #720).
JOBS_HELP = (
    "run up to N corners concurrently (default: 1, serial -- today's "
    "behavior). Each corner is an independent ngspice process with its "
    "own --timeout, enforced per-process either way"
)

#: What `reject_batch_jobs()` refuses: the batch fleet schedules the corners
#: itself, so a local `--jobs` would silently do nothing there.
BATCH_JOBS_MESSAGE = (
    "--jobs is a local-concurrency flag; --backend batch ignores it, drop it"
)


def add_jobs_arg(parser: argparse.ArgumentParser) -> None:
    """Add the `-j`/`--jobs` flag `run_matrix_and_write_record()`'s local
    concurrency reads (issue #308), which `corner-run.py` and
    `post_layout_common.py` each hand-rolled identically (issue #720).

    Default `1` is the serial behaviour from before the flag existed; `> 1`
    runs that many corners concurrently through `ThreadPoolExecutor`. Callers
    put this call exactly where their own `--jobs` block was, so `--help`
    lists it in the same place. The PSRR injector benches' `--jobs`
    (`injector_common.py`) is a different flag -- no `-j`, default 2, refused
    through `p.error()` -- and is deliberately not this one."""
    parser.add_argument("-j", "--jobs", type=int, default=1, help=JOBS_HELP)


def reject_batch_jobs(args, error) -> None:
    """Refuse `--backend batch` together with `-j`/`--jobs > 1`, the guard
    both PVT-matrix runners raised from identical private copies until issue
    #720. `args` needs `.backend` and `.jobs` (`add_batch_args()` and
    `add_jobs_arg()`); `error` is the exception class to raise, so each
    runner's own `HarnessError` keeps being what its handler reports."""
    if args.backend == "batch" and args.jobs > 1:
        raise error(BATCH_JOBS_MESSAGE)


def build_mismatch_points(
    samples: int,
    *,
    mm_section: str,
    off_section: str,
    temps_c: list[float],
    seed_a: int,
    seed_b: int,
    n_control: int,
    corner_suffix: str,
    control_extra: str = "",
) -> list[MismatchPoint]:
    """The 3-point mismatch-distribution sweep shared verbatim between
    `pnp-mismatch/run_pnp_mismatch.py` and `error-amp-offset-mc/
    run_amp_offset_mc.py`'s local `build_points()` functions (issue #219):
    a per-temperature local-mismatch sweep on `mm_section`, one control
    point on `off_section` with `MC_MM_SWITCH=0` (samples capped at
    `n_control`), and a seed-B stability check re-using the 27 C mismatch
    point's temperature with `seed_b` in place of `seed_a`.

    `corner_suffix` is the one string that actually varies between the two
    callers' corner ids (`f"{SUPPLY_V:.2f}v"` for error-amp-offset-mc, which
    sweeps a supply rail, vs. `"nosupply"` for pnp-mismatch, which has none)
    -- it lands between the temperature and any point-role suffix in every
    corner id. `control_extra` appends caller-specific detail to the control
    point's `purpose=` text (error-amp-offset-mc's control purpose has one
    extra clause pnp-mismatch's does not); the seed-check `purpose=` text is
    identical between the two callers and is not parameterized.
    """
    control_n = min(n_control, samples)
    points = [
        MismatchPoint(
            corner_id=f"{mm_section}_{t:g}c_{corner_suffix}",
            section=mm_section,
            temp_c=t,
            seed=seed_a,
            samples=samples,
            role="mismatch",
            purpose="local-mismatch distribution at the nominal process point",
        )
        for t in temps_c
    ]
    points.append(
        MismatchPoint(
            corner_id=f"{off_section}_27c_{corner_suffix}_mm-off",
            section=off_section,
            temp_c=27.0,
            seed=seed_a,
            samples=control_n,
            role="control",
            purpose=(
                "control: identical deck on the plain `tt` section (MC_MM_SWITCH=0); "
                "every sigma must come back exactly 0, which is what proves the spread "
                "above is the mismatch switch and not solver noise" + control_extra
            ),
        )
    )
    points.append(
        MismatchPoint(
            corner_id=f"{mm_section}_27c_{corner_suffix}_seed-b",
            section=mm_section,
            temp_c=27.0,
            seed=seed_b,
            samples=samples,
            role="seed-check",
            purpose=(
                "seed-stability: same point, different setseed -- the samples must "
                "change while sigma must not, i.e. the reported spread is a property of "
                "the model, not of one lucky draw"
            ),
        )
    )
    return points


def mc_control_block(point: MismatchPoint, loop_body: list[str], prints: str) -> str:
    """The Monte Carlo `.control` dowhile-loop skeleton shared byte-for-byte
    between `error-amp-offset-mc/run_amp_offset_mc.py` and `monte-carlo-
    untrimmed/run_mc_untrimmed.py`'s local `control_block()` functions
    (issue #224): `setseed`/`set width`/`set height`/`let nruns`/`dowhile
    run < nruns` around a caller-supplied `loop_body`, then `print
    {prints}`/`let run = run + 1`/`end`/`quit`/`.endc`/`.end`.

    `loop_body` is inserted verbatim between `dowhile run < nruns` and
    `print {prints}` -- it covers everything from the per-experiment `reset`
    line through the per-experiment `let <name> = ...` measurement lines
    (including an optional `save all`, with its own explanatory comment, for
    callers whose testbench narrows the saved-vector list on `reset`).
    Callers own their own two-space loop-body indentation, matching the
    pre-existing scripts this consolidates.
    """
    return "\n".join(
        [
            ".control",
            f"setseed {point.seed}",
            "set width = 512",
            "set height = 100000",
            f"let nruns = {point.samples}",
            "let run = 0",
            "dowhile run < nruns",
            *loop_body,
            f"  print {prints}",
            "  let run = run + 1",
            "end",
            "quit",
            ".endc",
            ".end",
            "",
        ]
    )


def load_corner_run() -> ModuleType:
    """Import sim/bin/corner-run.py (the dash makes it non-importable normally).

    Idempotent: if "corner_run" is already registered in `sys.modules` (from
    an earlier call anywhere in this process), that same module object is
    returned rather than re-executing the file. This matters because a fresh
    `exec_module` produces a brand-new `HarnessError` class each time -- since
    Python `except` matches by class identity, two independently-loaded
    copies of corner-run.py would give every caller's `except cr.HarnessError`
    a 50/50 chance of not matching an error raised through a differently-
    loaded copy (e.g. one cached by `_cr()`). Returning the same module object
    for every call in the process guarantees exactly one `HarnessError` class
    process-wide (issue #267).

    Registers the loaded module in `sys.modules` under its spec name
    ("corner_run") *before* `exec_module` runs -- required because
    `@dataclass`-decorated classes inside corner-run.py resolve type
    annotations through `sys.modules[cls.__module__]`, which fails on an
    unregistered module.
    """
    return load_script_module(BIN_DIR / "corner-run.py", "corner_run")


def run_cli(main_fn, argv: list[str] | None = None, *, prog: str | None = None, error=None) -> None:
    """Run a harness script's `main(argv)` as its `__main__` block (issue #753).

    Eight runners -- `corner-run.py` and the seven bespoke `sim/*/run_*.py`
    benches whose `main()` raises `cr.HarnessError` -- hand-rolled this
    dispatch identically until #753, and `mc_common.run_cli()` delegates here
    for the Monte Carlo benches. It does exactly what those copies did:

    * `sys.exit(main_fn(argv))`: the return value is the exit status, passed
      through untouched (`None` exits 0), and so is any `SystemExit` `main_fn`
      raises itself -- argparse's `--help` and its usage errors.
    * A `HarnessError` (a problem the operator has to fix, never a bug)
      prints `<prog>: error: <msg>` on stderr and exits 1. `prog=None` (what
      the Monte Carlo runners print) drops the `<prog>: ` prefix.
    * Anything else propagates, so a genuine bug still surfaces as a
      traceback instead of being flattened into an `error:` line.

    `argv=None` means `sys.argv[1:]`.

    `error` is the `HarnessError` class to catch, and `except` matches by
    class *identity* (see `load_corner_run()`, issue #267). The default is
    the shared `corner_run` copy's class, which is what the seven bespoke
    runners raise through their module-level `cr`. `corner-run.py` run as a
    script is the exception: its `main()` raises its own module-level
    `HarnessError`, a different object from the copy `_cr()` would exec, so
    it passes `error=HarnessError` and no second copy is loaded. Same
    convention as `reject_batch_jobs(args, error)`.
    """
    if error is None:
        error = _cr().HarnessError
    try:
        sys.exit(main_fn(sys.argv[1:] if argv is None else argv))
    except error as err:
        prefix = f"{prog}: " if prog else ""
        print(f"{prefix}error: {err}", file=sys.stderr)
        sys.exit(1)


def check_pdk_and_ngspice(
    pin: dict, allow_pdk_mismatch: bool, *, verbose: bool = True, require_ngspice: bool = True
):
    """Resolve the installed PDK against `pin` (`sim/pdk.json`'s parsed
    content) and enforce the two preconditions every bespoke `sim/*/run_*.py`
    harness script's `main()`/`verify()` checks before doing any work: the
    PDK matches the pin (unless overridden) and `ngspice` is on PATH.

    Returns the resolved `pdk` (`cr.resolve_pdk(pin)`) on success; raises
    `cr.HarnessError` otherwise. Consolidates a block that used to be
    inlined, byte-for-byte identical (module aside), in seven `run_*.py`
    scripts plus `corner-run.py` and `post_layout_common.py` (issue #247).

    `require_ngspice=False` is for the batch backend, where the simulator runs
    on the fleet and only the pinned PDK's model library is needed locally.

    `verbose=True` (the default -- what five of the seven original callers
    used) includes the "install the pin"/"--allow-pdk-mismatch" hint lines;
    `verbose=False` (the shorter one-liner `res-array-resize`,
    `trim-lsb-chained` and `post_layout_common.py` used) folds the override
    hint into the same line instead.
    """
    cr = _cr()
    pdk = cr.resolve_pdk(pin)
    if not pdk.matches_pin and not allow_pdk_mismatch:
        if verbose:
            raise cr.HarnessError(
                f"installed PDK {pdk.variant} is open_pdks {pdk.installed_commit}, but "
                f"sim/pdk.json pins {pin['open_pdks_commit']}\n"
                f"  install the pin: {pin['install_command']}\n"
                f"  or re-run with --allow-pdk-mismatch (the record will say so)"
            )
        raise cr.HarnessError(
            f"installed PDK {pdk.variant} is open_pdks {pdk.installed_commit}, but "
            f"sim/pdk.json pins {pin['open_pdks_commit']} (use --allow-pdk-mismatch to override)"
        )
    if require_ngspice and not shutil.which("ngspice"):
        raise cr.HarnessError("ngspice not found on PATH")
    return pdk


def pdk_record_fields(pdk, pin: dict) -> dict:
    """The six-field `"pdk"` provenance block (PDK root and pinned revision
    included) shared by the matrix runner here and the three MC mismatch
    benches -- `monte-carlo-untrimmed`, `error-amp-offset-mc` and
    `pnp-mismatch` -- previously four byte-for-byte identical inline
    expressions (issue #676).

    `sim/` records are append-only evidence, so the serialized shape --
    keys, their order, the path strings, the pin-match boolean -- must stay
    identical to the inline expressions this replaced. The key order is
    NOT cosmetic: most benches write `sort_keys=True`, but
    `run_mc_untrimmed.py` and `run_amp_offset_mc.py` write
    `json.dumps(record, indent=2)` without `sort_keys`, so this dict's
    insertion order is the published byte order for those two benches (see
    `sim/tests/test_pdk_record_fields.py`)."""
    return {
        "root": str(pdk.root),
        "variant": pdk.variant,
        "installed_commit": pdk.installed_commit,
        "pinned_commit": pin["open_pdks_commit"],
        "matches_pin": pdk.matches_pin,
        "lib_file": str(pdk.lib_file),
    }


def pdk_record_fields_compact(pdk) -> dict:
    """The compact four-field `"pdk"` block (no root, no pinned revision)
    shared by `res-array-resize`, `res-array-head-resistance`,
    `trim-range-monotonicity` and `trim-lsb-chained` -- previously four
    byte-for-byte identical inline expressions (issue #676).

    Same shape-preservation contract as `pdk_record_fields()`; these benches
    never needed the root or the pin itself, only what was installed and
    whether it matches."""
    return {
        "variant": pdk.variant,
        "installed_commit": pdk.installed_commit,
        "matches_pin": pdk.matches_pin,
        "lib_file": str(pdk.lib_file),
    }


def new_record_id() -> tuple[str, dict, datetime]:
    """`(record_id, git_info, now)` -- the `<date>-<time>-<sha>` id every
    record-producing runner stamps a record with, and the git state and
    timestamp that id is derived from (both land in the record itself)
    (issue #752).

    One definition for the nine callers that minted this id: the two
    psrr-injector benches (where it was defined, in `injector_common`, until
    #752 -- that module re-exports it), `tc-curvature-candidates` (which
    appends its own `<variant>-<bench>` suffix to the stamp), and the Monte
    Carlo, mismatch, resistor-array and trim runners plus
    `post_layout_common`, each of which hand-rolled the same three lines.
    `corner-run.py` run as a script keeps its own local copy: its
    `__main__` owns a separate harness module and exception class (see
    `load_corner_run()`).

    The id is `now` formatted `%Y%m%d-%H%M%S`, a hyphen, `git_info['sha']`:
    one `datetime.now(timezone.utc)` reading and one `git_state()` reading,
    taken here at call time from the shared `corner_run` module -- the
    object a caller's `mock.patch.object(cr, "git_state", ...)` patches --
    so the `git_info` and `now` returned alongside the id are exactly what
    the id was built from. `git_info` is passed through unfiltered; clean or
    dirty, it is what the record's `git` block carries.
    """
    git_info = load_corner_run().git_state()
    now = datetime.now(timezone.utc)
    return f"{now:%Y%m%d}-{now:%H%M%S}-{git_info['sha']}", git_info, now


def setup_record_paths(
    here: Path, record_id: str, *, with_snapshot: bool = True
) -> tuple[Path, Path | None, Path, Path, Path, Path | None]:
    """Record-id path construction + the append-only overwrite guard shared
    by every bespoke harness script's `main()`/`verify()` (issue #247).

    Returns `(records_dir, snapshots_dir, corners_dir, record_md,
    record_json, snapshot)` -- `snapshots_dir`/`snapshot` are `None` when
    `with_snapshot=False` (the `res-array-resize`/`trim-lsb-chained` shape,
    whose chained-array substitution has no netlist snapshot of its own to
    write). Raises `cr.HarnessError` if any path that would be written
    already exists: `sim/` is append-only, so a colliding `record_id` (e.g.
    from two runs landing in the same wall-clock second) must never
    silently overwrite prior evidence.
    """
    cr = _cr()
    try:
        require_artifact_store()
    except EvidenceStoreError as err:
        raise cr.HarnessError(str(err)) from err
    records_dir = here / "records"
    corners_dir = here / "corners" / record_id
    record_md = records_dir / f"{record_id}.md"
    record_json = records_dir / f"{record_id}.json"
    snapshots_dir: Path | None = None
    snapshot: Path | None = None
    guarded = [record_md, record_json]
    if with_snapshot:
        snapshots_dir = here / "netlist-snapshots"
        snapshot = snapshots_dir / f"{record_id}.spice"
        guarded.append(snapshot)
    guarded.append(corners_dir)
    for path in guarded:
        if path.exists():
            raise cr.HarnessError(f"{path} already exists — sim/ is append-only, refusing to overwrite")
    return records_dir, snapshots_dir, corners_dir, record_md, record_json, snapshot


class EvidenceStoreError(RuntimeError):
    """The artifact store cannot take this run's raw outputs. Fail closed:
    there is no fallback that commits the bytes to git."""


def require_artifact_store() -> None:
    """Raise `EvidenceStoreError` unless `klt artifact put` can run here.

    Checked before a campaign starts (`setup_record_paths()`) so a missing
    broker costs nothing, and again by `publish_corner_evidence()`.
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
    """`{sha256: tracked path}` for `repo_root`, via the CI checker's own
    `tracked_hashes()` (loaded from scripts/ci so there is one copy of the
    rule-4 hashing). Fails closed if git cannot list the files."""
    checker = REPO_DIR / "scripts" / "ci" / "check_artifact_manifests.py"
    try:
        mod = load_script_module(checker, "check_artifact_manifests", cached=False)
    except RuntimeError as err:
        raise EvidenceStoreError(str(err)) from err
    try:
        return mod.tracked_hashes(repo_root)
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
    repo_root = repo_root or REPO_DIR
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


def publish_run_evidence(corners_dir: Path) -> Path | None:
    """`publish_corner_evidence()` for the bespoke harness `main()`s: call it
    just before writing the record, so a store failure leaves no record."""
    try:
        return publish_corner_evidence(corners_dir)
    except EvidenceStoreError as err:
        raise _cr().HarnessError(str(err)) from err


def write_record(
    record_paths: tuple[Path, Path | None, Path, Path, Path, Path | None],
    record: dict,
    md_text: str,
    *,
    overall: bool,
    publish: Callable[[Path], Path | None],
    sort_keys: bool = True,
    default=None,
    print_logs: bool = True,
) -> int:
    """The publish-before-write record tail the five bespoke `main()`s
    hand-rolled identically until #754 (`run_pnp_mismatch.py`,
    `run_res_array_head_resistance.py`, `run_res_array_resize.py`,
    `run_trim_lsb_chained.py`, `run_trim_sweep.py`): publish the run's raw
    evidence, then write the append-only `record.json`/`record.md` pair,
    print the closing summary and return the exit code, `0 if overall else 2`.

    `record_paths` is the tuple `setup_record_paths()` returns, taken as
    is so no runner keeps a second copy of the path layout; only
    `records_dir`, `corners_dir`, `record_md` and `record_json` are used.

    `publish` is the caller's own `publish_run_evidence`, passed by name
    (`publish=publish_run_evidence`), not this module's: the three
    determination/narrative replay tests patch `rt.publish_run_evidence` on
    the runner to keep the real artifact store out of a replay, and that seam
    has to stay where it is. It runs FIRST and exactly once, so a store
    failure (a `HarnessError`) propagates before any directory or file is
    created -- the invariant that was maintained by hand in five places. It
    is required on purpose: there is no default that could silently skip it.

    `md_text` is the already-rendered Markdown (each runner has its own
    `render_record()`). Rendering is pure, so evaluating it at the call site
    touches neither the order nor the invariant.

    `sort_keys` and `default` go straight to `json.dumps`, so each caller's
    serialized bytes stay exactly what it wrote inline:
    `run_pnp_mismatch.py` is the one caller without `default=str`.
    `print_logs=False` drops the `logs    :` summary line, which
    `res-array-resize` and `trim-lsb-chained` never printed.

    Summary paths are relative to `REPO_DIR`, as every runner's inline
    `relative_to(REPO_ROOT)` was (the same path)."""
    records_dir, _, corners_dir, record_md, record_json, _ = record_paths
    publish(corners_dir)
    records_dir.mkdir(parents=True, exist_ok=True)
    record_json.write_text(json.dumps(record, indent=2, sort_keys=sort_keys, default=default) + "\n")
    record_md.write_text(md_text)

    print()
    print(f"record  : {record_md.relative_to(REPO_DIR)}")
    print(f"json    : {record_json.relative_to(REPO_DIR)}")
    if print_logs:
        print(f"logs    : {corners_dir.relative_to(REPO_DIR)}/")
    print(f"overall : {'PASS' if overall else 'FAIL'}")
    return 0 if overall else 2


def run_matrix_and_write_record(
    cr: ModuleType,
    *,
    exp,
    matrix: list,
    is_subset: bool,
    subset_reason: str,
    pdk,
    pin: dict,
    body: list[str],
    run_dir: Path,
    corners_dir: Path,
    records_dir: Path,
    record_md: Path,
    record_json: Path,
    snapshot: Path,
    record_id: str,
    git_info: dict,
    now,
    args,
    experiment_fields: dict,
    links: dict,
    record_extra: dict | None = None,
    execute_matrix=None,
) -> tuple[dict, bool]:
    """Run every corner in `matrix`, write the append-only record, and print
    the closing summary -- the block `corner-run.py::main()` and
    `post_layout_common.py::run_post_layout_experiment()` used to inline
    identically from "run every corner" through "print the closing summary"
    (issue #277). Both callers keep their own PDK/experiment setup, the
    append-only overwrite guard (`setup_record_paths()` above, or its inline
    equivalent), and the `--dry-run` short-circuit -- this only owns the part
    that begins once a corner matrix is ready to actually execute.

    `exp` is the `Experiment` whose `spread_checks` config applies (the
    wrapped schematic-level experiment for post-layout callers, same as the
    one `matrix` was built from). `experiment_fields` supplies the caller-
    specific `record["experiment"]` sub-dict (slug/title/claim/provenance/
    provenance_source/statistical_convention) verbatim; `links` supplies the
    two `record["links"]` entries that differ by caller (`testbench`/
    `manifest` -- the rest are derived here from `snapshot`/`corners_dir`/
    `record_json`/`record_md`). `record_extra`, when given, is merged into
    the top-level record dict (e.g. post-layout's `layout_provenance` key);
    key order doesn't affect the written JSON since it's serialized with
    `sort_keys=True`.

    `args` needs `.timeout`/`.author`/`.supersedes` attributes (both
    callers' `argparse.Namespace` already have them under those names).
    `.jobs` is optional -- missing or `<= 1` runs the corner loop serially,
    identical to before this parameter existed; `> 1` runs up to that many
    corners concurrently via `ThreadPoolExecutor` (issue #308). Each corner
    is an independent `ngspice` subprocess with its own scratch deck file
    (`run_dir / f"{corner.id}.deck.spice"`) and its own per-corner
    `--timeout`, so concurrency is bookkeeping only -- a corner hitting its
    own timeout has no effect on any sibling's timeout or result.

    `execute_matrix`, when given (issue #320, `corner-run.py --backend batch`),
    replaces the per-corner `cr.run_corner()` loop: it is called as
    `execute_matrix(matrix, corners_dir)` and must return `(results, blockers,
    extra)` -- `results` in matrix order and one dict per corner exactly as
    `run_corner()` returns, `blockers` a list of reasons the overall verdict
    cannot be PASS even if every listed corner passed (missing/duplicate
    corners, a remote PDK that does not match the pin), `extra` merged into
    the record like `record_extra`. It raises rather than returning when no
    results could be obtained, in which case no record is written and
    nothing is run locally. Callers that do not pass it are unchanged.

    Returns `(record, overall)` so each caller keeps its own exit-code
    mapping.
    """
    jobs = max(1, getattr(args, "jobs", 1) or 1)

    # `results` is pre-sized and index-keyed (never `list.append()` inside the
    # worker) so the record's corner order is always matrix order, regardless
    # of completion order under concurrency -- this is what keeps records
    # diff-comparable across `jobs` values (issue #308).
    results: list[dict | None] = [None] * len(matrix)

    def _run_one(item: tuple[int, object]) -> None:
        i, corner = item
        log_path = corners_dir / f"{corner.id}.log"
        res = cr.run_corner(exp, pdk, corner, body, run_dir, log_path, args.timeout)
        results[i] = res
        summary = ", ".join(
            f"{c['name']}={'n/a' if c['value'] is None else format(c['value'], '.6g')}"
            for c in res["measurements"]
        )
        print(
            f"[{i + 1:>3}/{len(matrix)}] {corner.id:<20} "
            f"{'PASS' if res['pass'] else 'FAIL'}  {summary}"
        )

    blockers: list[str] = []
    if execute_matrix is not None:
        results, blockers, batch_extra = execute_matrix(matrix, corners_dir)
        record_extra = {**(record_extra or {}), **batch_extra}
        for i, res in enumerate(results):
            summary = ", ".join(
                f"{c['name']}={'n/a' if c['value'] is None else format(c['value'], '.6g')}"
                for c in res["measurements"]
            )
            print(
                f"[{i + 1:>3}/{len(matrix)}] {res['corner_id']:<20} "
                f"{'PASS' if res['pass'] else 'FAIL'}  {summary}"
            )
    elif jobs <= 1:
        for item in enumerate(matrix):
            _run_one(item)
    else:
        with ThreadPoolExecutor(max_workers=jobs) as pool:
            list(pool.map(_run_one, enumerate(matrix)))

    spreads = cr.spread_checks(exp, results)
    overall = (
        all(r["pass"] for r in results)
        and all(s["pass"] for s in spreads)
        and not blockers
    )

    snapshot.parent.mkdir(parents=True, exist_ok=True)
    snapshot.write_text("\n".join(body) + "\n.end\n")

    record = {
        "record_id": record_id,
        "timestamp": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "author": args.author or cr.default_author(),
        "supersedes": args.supersedes,
        "experiment": experiment_fields,
        "pdk": pdk_record_fields(pdk, pin),
        "tools": cr.tool_versions(),
        "jobs": jobs,
        "git": git_info,
        "matrix": {
            "process": cr.unique_in_order(c.process for c in matrix),
            "temperature_c": sorted({c.temp_c for c in matrix}),
            "supply_v": sorted({c.supply_v for c in matrix}),
            "n_points": len(matrix),
            "is_subset": is_subset,
            "subset_reason": subset_reason,
            "points": [[c.process, c.temp_c, c.supply_v] for c in matrix],
            "point_ids": [c.id for c in matrix],
        },
        "corners": results,
        "spread_checks": spreads,
        "overall_pass": overall,
        "links": {
            "testbench": links["testbench"],
            "manifest": links["manifest"],
            "netlist_snapshot": str(snapshot.relative_to(cr.REPO_ROOT)),
            "corners_dir": str(corners_dir.relative_to(cr.REPO_ROOT)) + "/",
            "json": str(record_json.relative_to(cr.REPO_ROOT)),
            "record": str(record_md.relative_to(cr.REPO_ROOT)),
        },
    }
    if execute_matrix is not None:
        record["overall_blockers"] = blockers
    if record_extra:
        record.update(record_extra)

    try:
        manifest = publish_corner_evidence(corners_dir, cr.REPO_ROOT)
    except EvidenceStoreError as err:
        raise cr.HarnessError(str(err)) from err
    if manifest is not None:
        record["links"]["artifact_manifest"] = str(manifest.relative_to(cr.REPO_ROOT))

    records_dir.mkdir(parents=True, exist_ok=True)
    record_json.write_text(json.dumps(record, indent=2, sort_keys=True) + "\n")
    record_md.write_text(cr.render_record(record))

    print()
    print(f"record  : {record_md.relative_to(cr.REPO_ROOT)}")
    print(f"json    : {record_json.relative_to(cr.REPO_ROOT)}")
    print(f"logs    : {corners_dir.relative_to(cr.REPO_ROOT)}/")
    print(f"overall : {'PASS' if overall else 'FAIL'}")
    return record, overall


def chain_lines(
    prefix: str,
    node_lo: str,
    node_hi: str,
    segments_um: list[float],
    bulk: str,
    r_w_um: float = 1.0,
) -> list[str]:
    """N series `sky130_fd_pr__res_high_po` unit instances between two nodes.

    Reproduces the routed layout's own `bus_res_series` topology: each unit
    is a separately-contacted two-terminal device (real drawn metal+via
    between adjacent units), not a single device's internal length
    subdivision -- so this emits N distinct `X` lines, each paying the model
    card's own `rhead`/`leff` terms once, not one device with an
    N-times-longer `L`.
    """
    lines = []
    prev = node_lo
    for i, length_um in enumerate(segments_um):
        nxt = node_hi if i == len(segments_um) - 1 else f"{prefix}_n{i + 1}"
        lines.append(
            f"X{prefix}_{i} {prev} {nxt} {bulk} sky130_fd_pr__res_high_po "
            f"W={r_w_um} L={length_um} mult=1 m=1"
        )
        prev = nxt
    return lines


def r1_segments_um(n_r1: int, r_lseg_um: float) -> list[float]:
    """R1 leg unit lengths: `n_r1` coarse units of `r_lseg_um` length each."""
    return [r_lseg_um] * n_r1


_cr_module: ModuleType | None = None


def _cr() -> ModuleType:
    """Lazily load+cache corner-run.py, for `parse_measurements()`'s `MEAS_RE`.

    Cached at module scope so repeated `parse_measurements()` calls (e.g. once
    per PVT corner in a sweep) don't re-exec corner-run.py's module body each
    time.
    """
    global _cr_module
    if _cr_module is None:
        _cr_module = load_corner_run()
    return _cr_module


def corner_id(process: str, temp_c: float, supply_v: float) -> str:
    """`<process>_<temp>c_<supply>v`, e.g. `tt_27c_1.80v` (issue #379)."""
    return f"{process}_{_cr().fmt_temp(temp_c)}c_{supply_v:.2f}v"


def matrix(
    processes: Sequence[str], temps_c: Sequence[float], supplies_v: Sequence[float]
) -> list[tuple[str, float, float]]:
    """Full process x temperature x supply cross-product (issue #379)."""
    return [(p, t, s) for p in processes for t in temps_c for s in supplies_v]


def load_base_body(base_snapshot: Path, expected_params: set[str]) -> list[str]:
    """Read + validate a shared core-body netlist snapshot.

    Strips the trailing `.end` line and checks that every line in
    `expected_params` (a set of exact `.param ...` line strings) is present
    -- raising `cr.HarnessError` if the reused core body has drifted.
    """
    cr = _cr()
    if not base_snapshot.is_file():
        raise cr.HarnessError(f"missing base netlist snapshot: {base_snapshot}")
    text = base_snapshot.read_text()
    lines = [ln for ln in text.splitlines() if ln.strip().lower() != ".end"]
    present = {ln.strip() for ln in lines if ln.strip().startswith(".param ")}
    missing = expected_params - present
    if missing:
        raise cr.HarnessError(
            f"base snapshot {base_snapshot} is missing expected core .param line(s) "
            f"{sorted(missing)} -- the reused core body may have drifted"
        )
    return lines


# The exact single-device lines the bespoke chained-array scripts replace
# (verified present exactly once each in their base netlist snapshot before
# substitution) -- identical `XR2A`/`XR2B`/`XR1` templates in both
# `sim/res-array-resize/run_res_array_resize.py` and
# `sim/trim-lsb-chained/run_trim_lsb_chained.py` (issue #198).
TARGET_LINES = {
    "XR2A": (
        "XR2A VA VOUT VSS sky130_fd_pr__res_high_po W='r_w' "
        "L='r_lseg*n_r2+r_lseg_trim*n_r2_trim' mult=1 m=1"
    ),
    "XR2B": (
        "XR2B VB VOUT VSS sky130_fd_pr__res_high_po W='r_w' "
        "L='r_lseg*n_r2+r_lseg_trim*n_r2_trim' mult=1 m=1"
    ),
    "XR1": "XR1 VBQ VB VSS sky130_fd_pr__res_high_po W='r_w' L='r_lseg*n_r1' mult=1 m=1",
}


# DR-005's ratified untrimmed output-accuracy window: 1.20 V +/-2%, i.e.
# 1.176-1.224 V (spec/decision-records/DR-005-ratify-target-spec.md:34; the
# same bounds the vref_27/vref_min/vref_max limits carry in
# sim/output-voltage-tc/experiment.json). The single hand-rolled declaration
# every grading site imports -- parity with the manifest and a no-local-copies
# recurrence guard live in sim/tests/test_vref_window.py. The pre-DR-005
# draft +/-1% band (1.188, 1.212) that the two DR-003-era chained-array
# runners still grade against is deliberately NOT here: it is a historical
# comparability gate, not a spec line, and stays named DRAFT_VREF_WINDOW_V in
# its two owning scripts.
RATIFIED_VREF_WINDOW_V: tuple[float, float] = (1.176, 1.224)


def r2_segments_um(
    n_r2: int,
    trim_code: int,
    trim_unit_um: float = 1.0,
    r_lseg_um: float = 5.0,
    n_r2_fine_units: int = 20,
) -> list[float]:
    """R2A/R2B leg unit lengths at a given sizing (n_r2), a DOWNWARD trim
    code, and a candidate fine-unit length.

    coarse_units * r_lseg_um + n_r2_fine_units * trim_unit_um == r_lseg_um * n_r2
    (the untrimmed leg length stays fixed at `r_lseg_um * n_r2`; only the
    coarse/fine split of it moves with `trim_unit_um`). `trim_code` <= 0;
    code 0 keeps all `n_r2_fine_units` fine units in circuit (= the
    untrimmed length).

    `trim_unit_um` defaults to 1.0, matching `res-array-resize`'s fixed fine
    unit length (its shipped `R_LSEG_TRIM_UM`); `trim-lsb-chained` passes a
    candidate value explicitly to compare fine-unit lengths (issue #106).
    `r_lseg_um`/`n_r2_fine_units` default to the values both callers'
    `R_LSEG_UM`/`N_R2_FINE_UNITS` module constants already agree on (issue
    #198 -- consolidated from the two near-identical closed-form geometry
    helpers those scripts previously defined locally).
    """
    cr = _cr()
    if trim_code > 0:
        raise cr.HarnessError(f"trim_code must be <= 0 (downward-only), got {trim_code}")
    fine_um_at_code0 = n_r2_fine_units * trim_unit_um
    coarse_um = r_lseg_um * n_r2 - fine_um_at_code0
    if coarse_um <= 0 or (coarse_um % r_lseg_um) != 0:
        raise cr.HarnessError(
            f"trim_unit_um={trim_unit_um} does not divide the fixed {r_lseg_um * n_r2:.1f} um "
            f"leg length into an integer number of {r_lseg_um} um coarse units (coarse_um="
            f"{coarse_um})"
        )
    coarse_units = int(round(coarse_um / r_lseg_um))
    active_fine = n_r2_fine_units + trim_code
    if active_fine < 0:
        raise cr.HarnessError(f"invalid decomposition at n_r2={n_r2}, trim={trim_code}")
    return [r_lseg_um] * coarse_units + [trim_unit_um] * active_fine


def substitute_chained_arrays(
    body: list[str],
    r1_seg: list[float],
    r2_seg: list[float],
    *,
    base_snapshot: Path,
) -> list[str]:
    """Replace the three `TARGET_LINES` single-device lines in `body` with
    chained unit-instance arrays at the explicit `r1_seg`/`r2_seg` unit
    lengths (issue #617 -- factored out of `substitute_arrays` so callers
    with their own segment lists, e.g. the head-resistance bench's
    layout-transcribed geometry, share the same replacement loop and
    missing-card diagnostics).

    `base_snapshot` is included in the "missing expected line" error message
    only -- callers pass their own `BASE_SNAPSHOT` constant so the error
    still names the exact netlist snapshot involved.
    """
    cr = _cr()
    out: list[str] = []
    found: set[str] = set()
    for line in body:
        stripped = line.strip()
        replaced = False
        for key, target in TARGET_LINES.items():
            if stripped == target:
                if key in found:
                    raise cr.HarnessError(f"{key} line appears more than once in base body")
                found.add(key)
                if key == "XR2A":
                    out.extend(chain_lines("R2A", "VA", "VOUT", r2_seg, "VSS"))
                elif key == "XR2B":
                    out.extend(chain_lines("R2B", "VB", "VOUT", r2_seg, "VSS"))
                elif key == "XR1":
                    out.extend(chain_lines("R1", "VBQ", "VB", r1_seg, "VSS"))
                replaced = True
                break
        if not replaced:
            out.append(line)
    missing = set(TARGET_LINES) - found
    if missing:
        raise cr.HarnessError(
            f"expected line(s) for {sorted(missing)} not found exactly once in {base_snapshot}"
        )
    return out


def substitute_arrays(
    body: list[str],
    n_r1: int,
    n_r2: int,
    trim_code: int,
    trim_unit_um: float = 1.0,
    *,
    base_snapshot: Path,
    r_lseg_um: float = 5.0,
) -> list[str]:
    """Replace the three `TARGET_LINES` single-device lines in `body` with
    chained unit-instance arrays at the sizing given by `n_r1`/`n_r2`/
    `trim_code` (issue #198 -- consolidated from the two
    byte-for-byte-identical (module constants aside) copies this function
    previously had in `run_res_array_resize.py` and
    `run_trim_lsb_chained.py`); the replacement loop itself lives in
    `substitute_chained_arrays()`.
    """
    return substitute_chained_arrays(
        body,
        r1_segments_um(n_r1, r_lseg_um),
        r2_segments_um(n_r2, trim_code, trim_unit_um),
        base_snapshot=base_snapshot,
    )


def dc_temp_sweep_control() -> list[str]:
    """The DC-temperature-sweep-and-vref-TC-measurement `.control` block
    shared by every bespoke chained-array script (`dc temp -40 125 11`,
    `meas dc vref27`, and the five `let`/`print meas_*` lines) -- extracted
    out of `build_deck()` so `trim-range-monotonicity/run_trim_sweep.py`'s
    otherwise-private `build_deck()` can reuse it too (issue #152)."""
    return [
        ".control",
        "save all",
        "dc temp -40 125 11",
        "meas dc vref27 FIND v(vref) AT=27",
        "let vspan = 165",
        "let meas_vref_27 = vref27",
        "let meas_vref_min = minimum(v(vref))",
        "let meas_vref_max = maximum(v(vref))",
        "let meas_tc_ppm = (maximum(v(vref))-minimum(v(vref)))/(vref27*vspan)*1e6",
        "let meas_n_temp_points = length(v(vref))",
        "print meas_vref_27",
        "print meas_vref_min",
        "print meas_vref_max",
        "print meas_tc_ppm",
        "print meas_n_temp_points",
        "quit",
        ".endc",
        ".end",
        "",
    ]


def build_deck(
    slug: str, script_name: str, pdk, process: str, supply_v: float, body: list[str]
) -> str:
    """Assemble the DC-temperature-sweep-and-vref-TC-measurement deck skeleton
    shared by the bespoke chained-array scripts (`dc temp -40 125 11`,
    `meas dc vref27`, and the five `let`/`print meas_*` lines)."""
    head = [
        f"* {slug} deck (process={process}, supply={supply_v}) -- "
        f"generated by sim/{slug}/{script_name}, do not edit",
        ".option wnflag=1 reltol=1e-6 vntol=1e-9 abstol=1e-15",
        f".param vsup={supply_v}",
        f'.lib "{pdk.lib_file}" {process}',
    ]
    return "\n".join(head + body + dc_temp_sweep_control())


def _invoke_ngspice(cmd: list[str], cwd: Path, timeout: int) -> tuple[str, str, int, bool]:
    """Run an `ngspice -b <deck>` subprocess, returning (stdout, stderr, rc, timed_out).

    Shared by `run_ngspice()` (below, which concatenates stdout/stderr into a
    single log) and `corner-run.py`'s `run_corner()` (which keeps them
    separate for its two labeled log sections and needs the raw `rc` for
    `killed_by_signal` detection) -- issue #265, the deferred follow-up to
    #261/#262's `run_pnp_mismatch.py` dedup.
    """
    try:
        proc = subprocess.run(
            cmd,
            cwd=cwd,
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL,
            timeout=timeout,
        )
        return proc.stdout, proc.stderr, proc.returncode, False
    except subprocess.TimeoutExpired as exc:
        out = exc.stdout or ""
        err = exc.stderr or ""
        if isinstance(out, bytes):
            out = out.decode(errors="replace")
        if isinstance(err, bytes):
            err = err.decode(errors="replace")
        return out, err, -1, True


def run_ngspice(
    run_dir: Path, name: str, deck: str, timeout: int, spiceinit_text: str | None = None
) -> tuple[str, int, bool]:
    """Run one ngspice deck in `run_dir`, returning (log, returncode, timed_out).

    `spiceinit_text`, if given, is written verbatim to `run_dir/.spiceinit`
    instead of the default vanilla copy of `SPICEINIT_FILE` -- used by callers
    (e.g. `pnp-mismatch/run_pnp_mismatch.py`, issue #261) that need to inject
    per-point Monte Carlo controls (`mc_seed`/`mc_runs`) into `.spiceinit`.
    """
    run_dir.mkdir(parents=True, exist_ok=True)
    deck_path = run_dir / f"{name}.spice"
    deck_path.write_text(deck)
    if spiceinit_text is None:
        shutil.copyfile(SPICEINIT_FILE, run_dir / ".spiceinit")
    else:
        (run_dir / ".spiceinit").write_text(spiceinit_text)
    stdout, stderr, rc, timed_out = _invoke_ngspice(
        ["ngspice", "-b", deck_path.name], run_dir, timeout
    )
    return stdout + stderr, rc, timed_out


def parse_measurements(log: str) -> dict[str, float]:
    """Extract `meas_<name> = <value>` results from an ngspice log."""
    return _cr().parse_measurements(log)


_PRINT_LINE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(-?[0-9.]+(?:[eE][-+]?[0-9]+)?)$")


def parse_samples(log: str, vectors) -> list[dict[str, float]]:
    """Parse the repeated `op` + `print` blocks of a Monte Carlo loop.

    A new sample starts whenever a vector name that is already in the current
    sample repeats. Shared by the bespoke Monte Carlo run scripts (issue
    #153) -- lifted to `pnp-mismatch/run_pnp_mismatch.py`'s already-
    parameterized `(log, vectors)` signature rather than reading a
    module-level `VECTORS` constant.
    """
    wanted = set(vectors)
    samples: list[dict[str, float]] = []
    current: dict[str, float] = {}
    for line in log.splitlines():
        m = _PRINT_LINE.match(line.strip())
        if not m or m.group(1) not in wanted:
            continue
        name, value = m.group(1), float(m.group(2))
        if name in current:
            samples.append(current)
            current = {}
        current[name] = value
    if current:
        samples.append(current)
    return [s for s in samples if wanted <= set(s)]


def partition_by_window(
    samples: list[dict[str, float]], key: str, window: tuple[float, float]
) -> tuple[list[dict], list[dict]]:
    """Split Monte Carlo draws into those with `sample[key]` inside `window`
    and those outside it (issue #163).

    Shared by `monte-carlo-untrimmed/run_mc_untrimmed.py` and
    `error-amp-offset-mc/run_amp_offset_mc.py`, both of which call this with
    `key="vout"` and their own module-level `OPERATING_VOUT_V` constant --
    kept per-caller rather than moved here since the two callers already
    define it independently (same name, same value, but no cross-file
    coupling implied).
    """
    lo, hi = window
    good = [s for s in samples if lo <= s[key] <= hi]
    bad = [s for s in samples if not (lo <= s[key] <= hi)]
    return good, bad


def render_record_id_experiment(record_id: str, slug: str, title: str) -> list[str]:
    """`Record ID` + `Experiment` lines shared verbatim across every
    experiment's `render_record()` (issue #191).

    Split out from `render_pdk_tools_repo_state()` below rather than combined
    into one "header" helper because every caller's own `Claim` / `Netlist
    provenance` lines render between the two blocks -- `slug`/`title` are
    passed explicitly (not read from `r["experiment"]`) since some bespoke
    scripts (e.g. `res-array-head-resistance/run_res_array_head_resistance.py`)
    build a record dict with no `experiment` key at all, sourcing the title
    from a module-level `SLUG`/`TITLE` constant instead.
    """
    return [
        f"- **Record ID**: {record_id}",
        f"- **Experiment**: `{slug}` — {title}",
    ]


def render_pdk_tools_repo_state(r: dict) -> list[str]:
    """`PDK` (pin-state ternary) + `Tools` + optional `Jobs` + `Repo state`
    (dirty-tree ternary) lines shared verbatim across every experiment's
    `render_record()` (issue #191).

    `Jobs` is only emitted when `r["jobs"]` is present -- `corner-run.py`/
    `post_layout_common.py` records always set it (issue #308), but the
    bespoke Monte Carlo scripts that also call this helper don't run their
    sweeps through `run_matrix_and_write_record()` and so never set it."""
    pdk = r["pdk"]
    pin_state = "matches sim/pdk.json pin" if pdk["matches_pin"] else "**MISMATCH vs sim/pdk.json pin**"
    tools = r["tools"]
    lines = [
        f"- **PDK**: {pdk['variant']} @ open_pdks `{pdk['installed_commit']}` ({pin_state}); "
        f"models `{pdk['lib_file']}`",
        f"- **Tools**: {tools['ngspice']}; {tools['xschem']}; {tools['platform']}",
    ]
    if "jobs" in r and r["jobs"] is None:
        lines.append("- **Jobs**: n/a (corners executed on the batch fleet; see Execution)")
    elif "jobs" in r:
        n = r["jobs"]
        lines.append(f"- **Jobs**: {n} ({'serial' if n <= 1 else f'{n} concurrent corner workers'})")
    lines.append(
        f"- **Repo state**: `{r['git']['sha']}` on `{r['git']['branch']}`"
        + (" (working tree dirty at run time)" if r["git"]["dirty"] else " (clean working tree)")
    )
    return lines


def append_only_notice(runner_path: str) -> str:
    """The `Written by ... Append-only: never edit this file ...` sentence
    that closes every record footer (issue #725).

    Not bench-family-specific, so it lives here rather than in a sibling
    module: the `## Checks` / Links / Timestamp / Supersedes blocks differ
    per bench, but this sentence was the one footer line every writer
    carried, as nine private copies (`corner-run.py`, `mc_common.py` and the
    bespoke runners) that a wording change had to be kept in lockstep across
    -- three of which had already drifted to `--` where the rest used an em
    dash, which this canonical form normalises for future records.

    `runner_path` is the repo-relative path the writer names itself by; pass
    it verbatim, including any mode suffix (e.g.
    `sim/trim-lsb-chained/run_trim_lsb_chained.py --qualify-dr005`).
    """
    return (
        f"Written by `{runner_path}`. Append-only: never edit this "
        "file — a correction is a new record with a `Supersedes` field (see "
        "`sim/README.md`)."
    )


def render_log(header_lines, pdk, rc, timed_out, stamp, sections, raw) -> str:
    """Shared `.log` tail skeleton: caller's `header_lines` + pdk/exit/
    timestamp + `(label, text)` `sections` + raw ngspice output (#146)."""
    lines = [
        *header_lines,
        f"# pdk: {pdk.variant} @ open_pdks {pdk.installed_commit} ({pdk.lib_file})",
        f"# ngspice exit: {rc}{' (TIMEOUT)' if timed_out else ''}",
        f"# run (UTC): {stamp:%Y-%m-%dT%H:%M:%SZ}",
        "",
    ]
    for label, text in sections:
        lines += [f"# ==== {label} ====", *[f"| {ln}" for ln in text.splitlines()], ""]
    lines += ["# ==== ngspice stdout+stderr ====", raw.rstrip(), ""]
    return "\n".join(lines)


def deck_sections(deck: str) -> list[tuple[str, str]]:
    """The two `(label, text)` `render_log()` sections every harness that runs
    ngspice under the vanilla `sim/spiceinit` logs: that file verbatim, then
    the exact deck handed to ngspice (issue #272).

    Not used by `pnp-mismatch/run_pnp_mismatch.py`, whose points inject
    per-point Monte Carlo controls into `.spiceinit` and log a third
    `corner.spice` shim section -- it builds its own `sections` list from the
    files it actually wrote into the run directory.
    """
    return [
        (".spiceinit (exact)", SPICEINIT_FILE.read_text()),
        ("deck (exact input given to ngspice)", deck),
    ]


def write_corner_log(
    corners_dir: Path,
    corner_id: str,
    header: list[str],
    sections: Sequence[tuple[str, str]],
    pdk,
    rc: int,
    timed_out: bool,
    stamp,
    raw: str,
) -> Path:
    """Write the append-only per-point `sim/*/corners/<corner_id>.log` file,
    return its `Path`.

    The mkdir / path / `render_log()` / `write_text` tail that four bespoke
    harness scripts each hand-rolled in their own `write_log()`, on top of the
    already-shared `render_log()` skeleton (issue #272). Only `header` (and,
    for `pnp-mismatch`, which files `sections` is built from) is genuinely
    harness-specific, so both stay caller-supplied; the argument order after
    them mirrors `render_log()`'s own.
    """
    corners_dir.mkdir(parents=True, exist_ok=True)
    path = corners_dir / f"{corner_id}.log"
    path.write_text(render_log(header, pdk, rc, timed_out, stamp, sections, raw))
    return path


def write_log(
    corners_dir: Path,
    name: str,
    record_id: str,
    pdk,
    stamp,
    deck: str,
    raw: str,
    rc: int,
    timed_out: bool,
) -> Path:
    """Write the append-only per-point `.log` file, return its `Path`.

    Header + exact `.spiceinit` + exact deck + raw ngspice stdout/stderr --
    `name`-keyed (issue #138; not the 4 `point`-keyed variants excluded from
    this consolidation, see the issue's Hermit-suggestion comment), built on
    the shared `render_log()` tail skeleton (issue #146) via the shared
    `write_corner_log()`/`deck_sections()` helpers those 4 variants now also
    call (issue #272).
    """
    return write_corner_log(
        corners_dir,
        name,
        [f"# point: {name}", f"# record: {record_id}"],
        deck_sections(deck),
        pdk,
        rc,
        timed_out,
        stamp,
        raw,
    )


def mean(values: list[float]) -> float:
    """Arithmetic mean, exactly the common value when every value is equal.

    Two reasons this is not `sum(values) / len(values)`:

      * `math.fsum` is correctly rounded and identical on every interpreter,
        while the builtin `sum` is not -- CPython 3.12 gave it Neumaier
        compensation (gh-100425), so the same draws summed by the builtin
        differ in the last bit between 3.11 and 3.12. These statistics are
        recorded evidence compared across runs, so they must not depend on
        which interpreter produced them.
      * even correctly rounded, `fsum(values) / n` is not exact for every
        (value, n): 7 draws of `1.21` come back as 1.2099999999999997. That is
        below `min(values)`, so `per_vector_stats`, which reports `mean`
        alongside `min` and `max`, would emit a block whose mean sits outside
        its own range. The mean of a set of equal values is that value, so
        answer from the definition instead (PR #515).

    The equality test is `all(v == values[0] ...)`, not `min == max`: `min`
    and `max` skip a NaN that is not the first element, so a draw list whose
    finite values are all equal would take the shortcut with NaN still in it
    and report a clean mean for a sample set that has none. `v == values[0]`
    is false for a NaN wherever it sits, so a NaN anywhere declines the
    shortcut and falls through to the sum, which propagates it.
    """
    if not values:
        raise ZeroDivisionError("mean of no values")
    if all(v == values[0] for v in values):
        return values[0]
    return math.fsum(values) / len(values)


def stdev(values: list[float]) -> float:
    """Sample standard deviation (n-1), exactly 0 when every value is equal.

    The MC-off control points of the mismatch benches assert `sigma == 0.0`
    exactly: with the mismatch switch off every draw is bit-identical, so any
    non-zero sigma means mismatch leaked into the models. Deriving that sigma
    through the mean leaves float residue whenever the mean is not exact --
    ~1 ulp per draw, squared and summed into a sigma of ~1e-16 rather than 0.
    That is how PR #515 found this: 20 draws of `1.21` gave 4.55626e-16 and
    failed the check on CI's Python 3.11, while passing on 3.12, whose
    compensated builtin `sum` happened to hide it.

    `mean` is exact on equal values, so the shortcut below is what that
    invariant rests on rather than an accident of rounding: the spread of a
    set of equal values is zero by definition, on every interpreter and every
    sample count. A single ulp of *real* spread still reports non-zero.

    The shortcut tests `all(v == values[0] ...)` rather than `min == max` for
    the reason given in `mean`: a NaN must not be able to pass for "every draw
    is equal". A control point with a NaN draw has to keep reporting a NaN
    sigma, so that `sigma == 0.0` fails loudly instead of recording a clean
    spread for a sample set that is already broken.
    """
    n = len(values)
    if n < 2:
        return 0.0
    if all(v == values[0] for v in values):
        return 0.0
    mu = mean(values)
    return math.sqrt(math.fsum((v - mu) ** 2 for v in values) / (n - 1))


def per_vector_stats(vectors: Sequence[str], samples: list[dict[str, float]]) -> dict:
    """n/mean/sigma/max_abs/min/max for each name in `vectors`, across `samples`.

    Lifted out of `run_amp_offset_mc.py` and `run_pnp_mismatch.py`'s
    `evaluate()` (issue #245) -- both called this loop with an identical body,
    differing only in which vector-list constant they iterated
    (`STAT_VECTORS` vs `ALL_VECTORS`).
    """
    stats = {}
    for name in vectors:
        values = [s[name] for s in samples]
        stats[name] = {
            "n": len(values),
            "mean": mean(values),
            "sigma": stdev(values),
            "max_abs": max(abs(v) for v in values),
            "min": min(values),
            "max": max(values),
        }
    return stats


def mv(value: float) -> str:
    """Format a volt-scale value as a millivolt string with 4 decimal places."""
    return f"{value * 1e3:.4f}"


def seed_stability_checks(
    a: dict,
    b: dict,
    vector: str,
    seed_a: int,
    seed_b: int,
    tol: float,
    *,
    sample_field: str = "max_abs",
    sample_label: str = "magnitude",
    sample_unit: str = "mV",
    sample_scale: float = 1e3,
    sample_precision: int = 4,
) -> list[dict]:
    """Two-check seed-stability block for one Monte Carlo vector (issue #154).

    Compares a run seeded with `seed_a` against a second run seeded with
    `seed_b`: `seed_sigma_stable[vector]` checks the sigma drift stays within
    `tol`, `seed_sample_differs[vector]` checks the worst-sample value
    (`stats[vector][sample_field]`) actually changed between seeds -- i.e.
    the second draw wasn't a no-op. `SEED_A`/`SEED_B`/`SEED_SIGMA_TOL` are
    per-script module constants with different *values* across the three
    callers (`error-amp-offset-mc`, `pnp-mismatch`, `monte-carlo-untrimmed`),
    so they are passed in rather than imported. `sample_field` defaults to
    `"max_abs"` (error-amp-offset-mc, pnp-mismatch); `monte-carlo-untrimmed`
    passes `sample_field="max", sample_label="VOUT", sample_unit="V",
    sample_scale=1.0, sample_precision=6` to preserve its pre-existing
    (differently-formatted, absolute-VOUT rather than mV-magnitude) detail
    text.
    """
    sa = a["stats"][vector]["sigma"]
    sb = b["stats"][vector]["sigma"]
    drift = abs(sb / sa - 1.0) if sa else float("inf")
    sample_a = a["stats"][vector][sample_field]
    sample_b = b["stats"][vector][sample_field]
    sample_differs = sample_a != sample_b
    sample_pair = (
        f"({sample_a * sample_scale:.{sample_precision}f} {sample_unit} vs "
        f"{sample_b * sample_scale:.{sample_precision}f} {sample_unit})"
    )
    return [
        {
            "name": f"seed_sigma_stable[{vector}]",
            "pass": drift <= tol,
            "detail": (
                f"sigma(seed {seed_b}) / sigma(seed {seed_a}) = "
                f"{(sb / sa) if sa else float('nan'):.3f} "
                f"({mv(sb)} mV vs {mv(sa)} mV; tolerance +/-{tol:.0%})"
                + (f"; {SEED_REF_ZERO_NOTE}" if not sa else "")
            ),
        },
        {
            "name": f"seed_sample_differs[{vector}]",
            "pass": sample_differs,
            "detail": (
                f"worst-sample {sample_label} differs between the two seeds "
                f"{sample_pair}, i.e. the draw really did change"
                if sample_differs
                else f"worst-sample {sample_label} did not change between the two seeds "
                f"{sample_pair}"
            ),
        },
    ]


SEED_REF_ZERO_NOTE = (
    "reference sigma is zero, so the relative change is undefined and cannot be "
    "compared with the tolerance"
)


def _vector_key_label(entry: str | tuple[str, str]) -> tuple[str, str]:
    return (entry, entry) if isinstance(entry, str) else entry


def render_mc_controls(
    r: dict,
    *,
    ctrl_vectors: Sequence[str | tuple[str, str]],
    seed_vectors: Sequence[str | tuple[str, str]],
    seed_label: str,
    ctrl_unit: str = " V",
    ctrl_deck_note: str = "identical deck with `MC_MM_SWITCH=0`",
) -> list[str]:
    """Shared `## Controls` heading plus the MC-off and second-seed bullets
    for the three Monte Carlo mismatch runners (issue #691).

    Each bullet derives its outcome clause from the run's recorded checks
    (`ctrl["checks"]`'s `sigma_zero[*]` and `r["cross_point_checks"]`'s
    `seed_sigma_stable[*]` / `seed_sample_differs[*]`) so a failed control or
    seed check never renders as a confirmation above a failing `## Checks` row.
    """
    lines = ["## Controls", ""]
    ctrl = next((p for p in r["points"] if p["role"] == "control"), None)
    if ctrl:
        ctrl_pairs = [_vector_key_label(v) for v in ctrl_vectors]
        ctrl_n = min(ctrl["stats"][key]["n"] for key, _ in ctrl_pairs)
        ctrl_insufficient = ctrl_n < 2
        if ctrl_insufficient:
            sig = "σ not estimable"
        else:
            sig = ", ".join(
                f"σ({label}) = {ctrl['stats'][key]['sigma']:.3g}{ctrl_unit}"
                for key, label in ctrl_pairs
            )
        zero_checks = [c for c in ctrl.get("checks", []) if c["name"].startswith("sigma_zero[")]
        failed_zero = [c["name"] for c in zero_checks if not c["pass"]]
        nonzero_displayed = any(ctrl["stats"][key]["sigma"] != 0.0 for key, _ in ctrl_pairs)
        undefined_displayed = any(math.isnan(ctrl["stats"][key]["sigma"]) for key, _ in ctrl_pairs)
        if ctrl_insufficient:
            ctrl_outcome = (
                f"**FAIL**: only {ctrl_n} usable draw(s); a sample standard deviation needs "
                "at least 2, so the control did not establish zero spread "
                "(see `## Checks` below)."
            )
        elif undefined_displayed:
            names = ", ".join(f"`{name}`" for name in failed_zero)
            ctrl_outcome = (
                f"**FAIL** ({names}): spread is undefined (non-finite σ), so the control "
                "did not establish zero spread (see `## Checks` below)."
            )
        elif zero_checks and not failed_zero and not nonzero_displayed:
            ctrl_outcome = (
                "exactly zero, so the spread reported above comes from the mismatch "
                "switch rather than solver noise or a re-randomised bias point."
            )
        elif failed_zero:
            names = ", ".join(f"`{name}`" for name in failed_zero)
            ctrl_outcome = (
                f"**FAIL** ({names}): non-zero spread with `MC_MM_SWITCH=0` "
                "(see `## Checks` below), so mismatch spread is not isolated from "
                "deterministic drift."
            )
        else:
            ctrl_outcome = (
                "non-zero spread with `MC_MM_SWITCH=0` or missing `sigma_zero` check "
                "(see `## Checks` below), so mismatch spread is not isolated from "
                "deterministic drift."
            )
        lines.append(
            f"- **MC-off control** (`{ctrl['corner_id']}`, section `{ctrl['section']}`, "
            f"N = {ctrl['parsed_samples']}): {ctrl_deck_note}. {sig} — {ctrl_outcome}"
        )

    seedb = next((p for p in r["points"] if p["role"] == "seed-check"), None)
    if seedb:
        ref_point = next(
            (p for p in r["points"] if p["corner_id"] + "_seed-b" == seedb["corner_id"]), None
        )
        seed_n = min(
            [seedb["stats"][key]["n"] for key, _ in map(_vector_key_label, seed_vectors)]
            + (
                [ref_point["stats"][key]["n"] for key, _ in map(_vector_key_label, seed_vectors)]
                if ref_point
                else []
            )
        )
        seed_insufficient = seed_n < 2
        if seed_insufficient:
            sig = "σ not estimable"
        else:
            sig = "; ".join(
                f"σ({label}) = {mv(seedb['stats'][key]['sigma'])} mV"
                for key, label in (_vector_key_label(v) for v in seed_vectors)
            )
        cross = r.get("cross_point_checks", [])
        sigma_checks = [c for c in cross if c["name"].startswith("seed_sigma_stable[")]
        sample_checks = [c for c in cross if c["name"].startswith("seed_sample_differs[")]
        failed_sigma = [c["name"] for c in sigma_checks if not c["pass"]]
        failed_sample = [c["name"] for c in sample_checks if not c["pass"]]
        if seed_insufficient:
            seed_outcome = (
                f"**FAIL** — only {seed_n} usable draw(s) at one of the two seeds; a sample "
                "standard deviation needs at least 2, so seed stability was not established "
                "(see `## Checks` below)."
            )
        elif not sigma_checks or not sample_checks:
            seed_outcome = "seed-stability checks were not emitted (see `## Checks` below)."
        elif not failed_sigma and not failed_sample:
            seed_outcome = (
                "see the seed-stability checks below: individual samples differ "
                "between seeds while σ stays within tolerance."
            )
        else:
            ref_stats = next(
                (p["stats"] for p in r["points"] if p["corner_id"] + "_seed-b" == seedb["corner_id"]),
                {},
            )
            failures: dict[str, list[str]] = {}
            for name in failed_sigma:
                vector = name.removeprefix("seed_sigma_stable[").removesuffix("]")
                ref_sigma = ref_stats.get(vector, {}).get("sigma")
                if ref_sigma == 0:
                    reason = "first-seed σ is zero, so the relative change is undefined"
                elif ref_sigma is None:
                    reason = "seed stability could not be established"
                else:
                    reason = "σ drifted outside the seed-stability tolerance"
                failures.setdefault(reason, []).append(name)
            if failed_sample:
                failures["worst-sample draw did not change between seeds"] = failed_sample
            clauses = []
            for reason, names in failures.items():
                checks = ", ".join(f"`{name}`" for name in names)
                clauses.append(f"{checks} ({reason})")
            seed_outcome = f"**FAIL** — {'. '.join(clauses)}. See `## Checks` below."
        lines.append(
            f"- **Second-seed point** (`{seedb['corner_id']}`, {seed_label}, "
            f"N = {seedb['parsed_samples']}): {sig} — {seed_outcome}"
        )
    return lines


# --------------------------------------------------------------------------
# batch-fleet request builders whose only callers are the psrr-injector
# scripts (issue #410). The Monte Carlo runners
# (`sim/monte-carlo-untrimmed/run_mc_untrimmed.py`,
# `sim/error-amp-offset-mc/run_amp_offset_mc.py`) define their own
# same-named `batch_netlist` / `build_batch_groups` locals, with different
# signatures and jobs, and do not use these. The psrr-injector-only
# batch/log/record surface lives in `injector_common.py` (issue #557).
# --------------------------------------------------------------------------


def batch_netlist(
    slug: str, script: str, deck_options, variant, supply_v: float, variant_lines: list[str]
) -> str:
    """The circuit file one batch request `.include`s: the preamble a local
    `build_deck()` puts before `.temp`/`.lib`, then the variant body (klt adds
    `.lib`, `.temp`, `save all`, the analysis and the measurement `let`s)."""
    head = [
        f"* {slug} batch netlist -- variant {variant.name} ({variant.what}); "
        f"generated by sim/{slug}/{script}, do not edit",
        f".param vsup={supply_v}",
    ]
    head += [f".option {opt}" for opt in deck_options]
    return "\n".join(head + variant_lines + [""])


def build_batch_groups(
    pin, base_body, variants, points, run_dir, timeout, args, *, batch_sim, netlist, requests_for
) -> list:
    """One `batch_sim.Group` (a written `request.json` + netlist, nothing submitted)
    per (variant, supply, analysis). `netlist(variant, supply, base_body)` builds a
    request's circuit file; `requests_for(variant)` gives its `(kind, analysis,
    measurements)` tuples. Raises `batch_sim.BatchError` for a point set that is not
    a process x temperature cross product at each supply."""
    cr = _cr()
    spiceinit = (SIM_DIR / "spiceinit").read_text()
    corners = [cr.Corner(p, t, s) for p, t, s in points]
    supplies = list(dict.fromkeys(c.supply_v for c in corners))
    groups = []
    for v in variants:
        for supply in supplies:
            members = [c for c in corners if c.supply_v == supply]
            for kind, analysis, meas in requests_for(v):
                groups.append(batch_sim.build_adhoc_group(
                    f"{v.name}-{kind}-v{supply:.2f}", run_dir,
                    netlist(v, supply, base_body), pin, members, analysis,
                    [{"name": n, "expr": e} for n, e in meas], spiceinit, timeout,
                    capacity_wait_s=args.batch_capacity_wait_s,
                    runner_version_check=args.batch_runner_version_check,
                    poll_interval_s=30.0, hosts=args.batch_hosts,
                ))
    return groups
