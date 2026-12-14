#!/usr/bin/env python3
"""Monte Carlo adapter for the Spot-batch execution boundary (issue #808).

The Monte Carlo layer `batch_sim.py` carried until #808, moved out along a
one-way edge: everything the two Monte Carlo runners
(`sim/error-amp-offset-mc/run_amp_offset_mc.py`,
`sim/monte-carlo-untrimmed/run_mc_untrimmed.py`) do between "a point's
netlist, section and seed are ready" and "the klt reports are folded back
into the sample list their local `.control` loops would have parsed":

  1. `build_mc_group()` / `build_mc_batch_groups()`
     -- one `klt sim` Monte Carlo request per point (`monte_carlo`
        `{n, seed, vary}` instead of a bespoke `setseed` / `reset` loop).
  2. `add_mc_batch_args()` / `parse_mc_args()`
     -- the flag block both runners share, and the backend-dependent
        `--timeout` default (issue #528).
  3. `handle_mc_dry_run()` / `print_mc_batch_dry_run()`
     -- the `--dry-run` short-circuit both runners share (moved here from
        `mc_common.py` by issue #811) and what `--backend batch --dry-run`
        prints.
  4. `samples_from_report()` / `shard_loss()`
     -- one klt report -> `(parsed samples, dropped)`.
  5. `collect_mc_batch()`, with `record_tools()` and `samples_path()`
     -- submit, wait, validate, write the per-point sidecars.
  6. `is_batch()` / `seed_mechanism()` / `seed_label()` / `seed_convention()`
     -- the seed contract's prose, so a batch record never names the
        `setseed` mechanism that did not run (issue #523).

Follows `sim/bin/sim_common.py`'s sibling-module rule. `batch_sim.py` stays
the PVT-corner boundary and imports nothing else under `sim/bin/`; this
module depends on it one way (`batch_sim.collect()` is called through the
module, so a test can still stub the submission) and on `sim_common` for
`add_common_args()` / `add_batch_args()`. It is separate from `mc_common.py`
on purpose: that module's local-only consumers (`sim/pnp-mismatch`,
`emit_klt_yield.py`, `qualify_dr005.py`) do not pull in the fleet
request/collection code, which is also why `handle_mc_dry_run()` lives here
and not there: only the two batch-capable runners call it, so `mc_common.py`
imports no `sim/bin` sibling but `sim_common`.

Nothing here ever falls back to running a point locally: a failed
submission, an interrupted job, a short report or a skewed runner is a
`BatchError` the runner turns into its harness error, and never a record.
"""

from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path
from typing import Callable

import batch_sim  # noqa: E402  (importers put sim/bin on sys.path first)
import sim_common  # noqa: E402


#: The same default for the Monte Carlo benches (`build_mc_group()`'s two
#: callers, `sim/monte-carlo-untrimmed` and `sim/error-amp-offset-mc`), which
#: is where their local `--timeout` defaults do not fit: locally `--timeout`
#: bounds one *point* -- all N samples in one ngspice `.control` loop -- but on
#: the fleet the same number becomes `options.timeout_s`, which bounds one
#: *sample*. At the local defaults (3600 s / 7200 s) a single sample already
#: exceeds the whole-job ceiling, so no `remote.hosts` split fits and every
#: request asked for one Spot host per sample: the three committed
#: `monte-carlo-untrimmed` batch attempts asked for 280 hosts each and lost
#: 174 / 177 / 170 shards (issue #528). The slowest sample measured across
#: both benches' batch records is 38.8 s (`monte-carlo-untrimmed`,
#: `20261105-061037-ef9df345`; the error-amp bench's worst is 3.9 s in
#: `20261113-140022-64c42cad`), so 90 s is ~2.3x the worst case (the
#: complete 280-draw run `20261214-053054-83424b7a` averaged 3.3 s, worst 4.5 s),
#: and `mc_shard_hosts()` packs a 300-sample point into one job.
MC_BATCH_TIMEOUT_S = 90

#: ngspice processes one fleet job runs at once. Sent as `options.max_workers`
#: so the sizing below does not depend on the instance's own default, which is
#: the same 8 (the physical cores of the fleet's 16-vCPU types).
MC_JOB_WORKERS = 8


def mc_shard_hosts(samples: int, timeout_s: float) -> int:
    """Fewest fleet jobs for which every job still fits the whole-job ceiling
    when every sample runs to `timeout_s`.

    `batch_sim.shard_hosts()` sizes a job as if its units ran one at a time, so
    a 300-sample point asked for 22 Spot instances to do about two minutes of
    work on one. A job runs `MC_JOB_WORKERS` samples at once, so it holds that
    many times more and the bound stays a worst case."""
    budget = batch_sim.FLEET_JOB_CEILING_S - batch_sim.FLEET_JOB_OVERHEAD_S
    per_job = MC_JOB_WORKERS * max(1, int(budget // max(1, timeout_s)))
    return max(1, -(-max(1, samples) // per_job))


def mc_job_bound_s(samples: int, timeout_s: float, hosts: int) -> float:
    """Worst-case wall clock of the largest job: rounds of `MC_JOB_WORKERS`
    samples, each at `timeout_s`, plus klt's fixed overhead."""
    per_shard = -(-samples // hosts)
    return timeout_s * -(-per_shard // MC_JOB_WORKERS) + batch_sim.FLEET_JOB_OVERHEAD_S


# --------------------------------------------------------------------------
# request construction and the shared flag block
# --------------------------------------------------------------------------


def build_mc_group(
    label: str,
    out_dir: Path,
    netlist: str,
    pin: dict,
    process: str,
    temp_c: float,
    supply_v: float,
    samples: int,
    seed: int,
    measurements: list[dict],
    spiceinit_text: str,
    timeout_s: int,
    *,
    capacity_wait_s: float,
    runner_version_check: str,
    poll_interval_s: float,
    analysis: dict | None = None,
    hosts: int | None = None,
    max_concurrent_jobs: int | None = None,
    resume: bool = False,
) -> batch_sim.Group:
    """One request for a Monte Carlo point: `samples` draws of one (process
    section, temperature), the sampling done by klt's `monte_carlo` seed contract
    (one ngspice run per sample, `.options seed=` derived from `seed`) instead of
    a bespoke `.control` `setseed`/`reset` loop. `process` is a `.lib` section, so a
    `*_mm` name turns the PDK's local-mismatch switch on and a plain one is the
    sigma == 0 control. `netlist` is the complete pre-`.lib` text. `analysis`
    defaults to `.op`. `resume` makes `run_klt` pass `--resume`, so klt reuses a
    matching `<point dir>/klt-out/checkpoint.json` and runs only the shards the
    earlier attempt did not finish. Written to `out_dir/<label>/`; the corner list is empty
    because the point is not a PVT cross product.

    `timeout_s` bounds one *sample* here, not the whole point: an MC request's
    units are its `monte_carlo.n` draws, so a per-point budget passed straight
    through is `n` times the bound klt actually enforces. A budget whose
    single-sample bound already exceeds the fleet's whole-job ceiling is
    refused before anything is written -- unconditionally, because both
    callers need it. That is the case that submitted 280 one-sample Spot jobs
    for samples finishing in 14-39 s (issue #528). Only `hosts > 1` overrides
    automatic sizing. The largest job in that split must also fit the ceiling."""
    batch_sim.require_job_bound_fits(
        samples, timeout_s, what=f"{label} --timeout",
        hint=f"the Monte Carlo batch default is {MC_BATCH_TIMEOUT_S}s",
    )
    if hosts is None or hosts <= 1:
        hosts = mc_shard_hosts(samples, timeout_s)
    job_timeout_s = mc_job_bound_s(samples, timeout_s, hosts)
    if job_timeout_s > batch_sim.FLEET_JOB_CEILING_S:
        raise batch_sim.BatchError(
            f"{label}: splitting {samples} samples across {hosts} hosts gives a job bound of "
            f"{job_timeout_s:g}s, above the fleet ceiling of {batch_sim.FLEET_JOB_CEILING_S}s. "
            f"Use at least {mc_shard_hosts(samples, timeout_s)} hosts at --timeout {timeout_s:g}s."
        )
    gdir = out_dir / label
    gdir.mkdir(parents=True, exist_ok=True)
    netlist_path = gdir / "netlist.cir"
    netlist_path.write_text(netlist)
    temp = int(temp_c) if float(temp_c).is_integer() else temp_c
    request = batch_sim.build_request(
        netlist_path.name, pin, [process], [temp], analysis or {"kind": "op", "args": ""},
        measurements, spiceinit_text, timeout_s, capacity_wait_s=capacity_wait_s,
        runner_version_check=runner_version_check, poll_interval_s=poll_interval_s,
        monte_carlo={"n": samples, "seed": seed, "vary": "mismatch"},
        max_concurrent_jobs=max_concurrent_jobs,
    )
    # klt's own bound is serial; state the pooled one, or it warns that the job
    # cannot fit and sizes its poll budget from a run that never happens.
    request["remote"] = {"hosts": hosts}
    request["options"]["max_workers"] = MC_JOB_WORKERS
    request["batch"]["job_timeout_s"] = job_timeout_s
    request_path = gdir / "request.json"
    request_path.write_text(json.dumps(request, indent=2, sort_keys=True) + "\n")
    return batch_sim.Group(supply_v, gdir, netlist_path, request_path, [], request, label, resume)


def build_mc_batch_groups(
    pin, supply_v, points, spiceinit_text, out_dir, args, *, netlist_for, measurements
) -> list[batch_sim.Group]:
    """One `klt sim` request per Monte Carlo point: the point's `.lib` section is
    the request's process and `monte_carlo` `{n, seed}` replaces the bespoke
    `setseed` / `reset` / `dowhile` loop, so a point that must keep sigma == 0
    (a plain-`tt` control) or pin its draw stream (a seed-check) stays its own
    separate request. klt derives each sample's `.options seed=` from
    `monte_carlo.seed` itself, so the draws are a different (equally valid)
    stream from `setseed N` -- the statistics, not the samples, are what match
    the local record. In particular `convergence_series()`'s "first K samples
    of the N-sample run are the K-sample run" still holds: klt's per-sample
    seeds are a function of `(seed, sample index)`, and the first 20 of a
    300-sample `--dry-run` equal a 20-sample run's.

    `netlist_for(point)` returns the point's complete pre-`.lib` netlist text:
    a bench whose netlist varies per point (a `config` axis riding in as
    `.param` overrides) builds it per point; one whose netlist is constant
    hoists it and returns the same text for every point. `measurements` is the
    bench's `[{"name", "expr"}]` list. `max_concurrent_jobs` / `resume` are
    forwarded whenever `args` carries them (`--batch-max-concurrent-jobs` /
    `--batch-resume`); a bench whose argparse defines neither keeps the
    `build_mc_group` defaults, so its request is unchanged.

    A refused `--timeout` (one whose per-shard job bound cannot fit the fleet's
    whole-job ceiling, issue #528) is raised here as `BatchError`; each bench's
    `build_batch_groups` wrapper re-raises it as its harness error so it
    reaches the user as a normal error on both the submit path and `--dry-run`
    rather than a traceback."""
    return [
        build_mc_group(
            p.corner_id, out_dir, netlist_for(p), pin, p.section, p.temp_c, supply_v,
            p.samples, p.seed, measurements, spiceinit_text, args.timeout,
            capacity_wait_s=args.batch_capacity_wait_s,
            runner_version_check=args.batch_runner_version_check, poll_interval_s=30.0,
            max_concurrent_jobs=getattr(args, "batch_max_concurrent_jobs", None),
            resume=getattr(args, "batch_resume", False),
        )
        for p in points
    ]


def add_mc_batch_args(
    parser: argparse.ArgumentParser, *, samples_default: int, local_timeout_s: int
) -> None:
    """Register on `parser` the flag block both Monte Carlo runners share:
    `sim_common.add_common_args()` with `--samples`, then
    `sim_common.add_batch_args()`. Each is delegated to, never spelled out
    here, so the two fleet-wide batch flags stay declared in `sim_common`
    alone (issue #544) and a wording fix to either lands once.

    `--timeout` is left unset: locally it bounds a whole point but on the fleet
    it bounds one sample, so no single default serves both and
    `parse_mc_args()` resolves it from the backend (issue #528).
    `local_timeout_s` is the bench's own local default (its `LOCAL_TIMEOUT_S`),
    which the help names beside the batch default `MC_BATCH_TIMEOUT_S`.

    A bench with batch flags of its own (`run_mc_untrimmed.py`'s
    `--batch-max-concurrent-jobs`, `--batch-resume`) adds them after this call
    and before parsing, so `--help` keeps listing them last.

    Both runners carried this block as a byte-for-byte private copy until
    issue #653; the help text is frozen, and
    `sim/tests/test_mc_batch.py::MonteCarloCli` holds it against the
    pre-#653 wording."""
    sim_common.add_common_args(
        parser, timeout_default=None, samples_default=samples_default,
        timeout_help=(
            "ngspice timeout in seconds. Locally this bounds one point (the whole "
            f"`.control` loop over its samples; default {local_timeout_s}). With "
            "--backend batch it becomes the request's per-SAMPLE budget (default "
            f"{MC_BATCH_TIMEOUT_S}); a value whose per-shard job bound cannot "
            f"fit the fleet's whole-job ceiling ({batch_sim.FLEET_JOB_CEILING_S} s, i.e. "
            f"more than {batch_sim.FLEET_JOB_CEILING_S - batch_sim.FLEET_JOB_OVERHEAD_S} s "
            "per sample) is an error, not a warning"
        ),
    )
    sim_common.add_batch_args(
        parser,
        backend_help=(
            "where the points run (default: local ngspice `.control` loops). 'batch' builds "
            "one `klt sim` Monte Carlo request per point for the Spot batch fleet, collects "
            "the per-sample reports and writes the normal record; `--dry-run` prints the "
            "requests instead. A submit/collect failure is an error -- it never falls back "
            "to a local run"
        ),
    )


def parse_mc_args(
    parser: argparse.ArgumentParser, argv: list[str], *, local_timeout_s: int
) -> argparse.Namespace:
    """Parse `argv` with a parser `add_mc_batch_args()` has filled and resolve
    the `--timeout` that block leaves unset: `MC_BATCH_TIMEOUT_S` per sample
    under `--backend batch`, the bench's `local_timeout_s` per point otherwise,
    and an explicit value always wins (issue #528)."""
    args = parser.parse_args(argv)
    if args.timeout is None:
        # Batch and local mean different things by `--timeout` (see the flag's
        # help and issue #528), so the default has to follow the backend.
        args.timeout = (
            MC_BATCH_TIMEOUT_S if args.backend == "batch" else local_timeout_s
        )
    return args


def print_mc_batch_dry_run(groups: list[batch_sim.Group], slug: str) -> None:
    """Print what `--backend batch --dry-run` shows for a Monte Carlo runner:
    one line per request, the first request's file in full, then the notice
    that nothing was submitted or written under `sim/<slug>/`.

    `groups` are what `build_mc_batch_groups()` wrote; this only reads their
    request files back and prints. `slug` is the bench's own `SLUG`, so the
    notice names the bench the operator ran. Both runners printed these lines
    from identical private copies until issue #653."""
    print("\n-- batch requests (one klt sim Monte Carlo request per point) --")
    for g in groups:
        mc = g.request["monte_carlo"]
        print(f"  {g.request_path}  (n={mc['n']} seed={mc['seed']} vary={mc['vary']})")
    print(f"\n-- request for {groups[0].label} --")
    print(groups[0].request_path.read_text())
    print(f"(dry run: nothing submitted, nothing written under sim/{slug}/)")


def handle_mc_dry_run(
    args,
    *,
    slug: str,
    pin,
    pdk,
    body,
    points,
    build_dir: Path,
    build_batch_groups,
    build_deck,
    control_block,
    deck_head_lines: int,
) -> bool:
    """Handle `--dry-run` for a batch-capable Monte Carlo runner.

    Returns `True` when `args.dry_run` is set (caller should `return 0`) and
    `False` otherwise. Batch dry runs build the `klt sim` requests and print
    through `print_mc_batch_dry_run()`; local dry runs print the first
    `deck_head_lines` lines of `points[0]`'s deck plus its control block.

    Lives here, not in `mc_common.py`, because only the two batch-capable
    runners call it: `sim/pnp-mismatch/run_pnp_mismatch.py` is local-only and
    never does, and this was `mc_common.py`'s one reason to import the fleet
    request/collection code (issue #811).
    """
    if not args.dry_run:
        return False
    if args.backend == "batch":
        groups = build_batch_groups(
            pin, body, points, sim_common.SPICEINIT_FILE.read_text(), build_dir / "batch", args
        )
        print_mc_batch_dry_run(groups, slug)
        return True
    print("\n-- deck head + control block for the first point --")
    deck = build_deck(pdk, points[0], body)
    print("\n".join(deck.splitlines()[:deck_head_lines]))
    print("...")
    print(control_block(points[0]))
    print(f"(dry run: nothing written under sim/{slug}/)")
    return True


# --------------------------------------------------------------------------
# Monte Carlo report parsing (shared by the bespoke MC runners)
# --------------------------------------------------------------------------
#
# `build_mc_group()`'s counterpart on the way back: both MC benches
# (`sim/error-amp-offset-mc`, `sim/monte-carlo-untrimmed`) turn one klt report
# per point into the same `list[{vector: value}]` their local `.control` loops
# produce via `mc_common.parse_samples()`. They live here, not in either
# runner, so a defect in how a klt Monte Carlo report is read shows up in one
# place for both benches (issue #514).


def samples_from_report(
    report: dict, request: dict, vectors: tuple[str, ...] | list[str]
) -> tuple[list[dict[str, float]], int]:
    """One group's klt report -> `(parsed samples, dropped)`: the same
    `list[{vector: value}]` `mc_common.parse_samples()` returns from a local
    log, restricted to `vectors`.

    klt reports each Monte Carlo draw as one `corners[]` entry carrying
    `monte_carlo.sample_index`; ordering by it restores the draw order a
    first-K-of-N convergence series depends on. A draw missing any vector
    (the engine failed or timed out on it) is dropped, as `parse_samples()`
    drops an incomplete block, and counted so the record can say so."""
    drawn = []
    for kc in report["corners"]:
        values = {
            batch_sim.plain_name(m["name"], request): m["value"]
            for m in kc.get("measurements") or []
            if m.get("value") is not None
        }
        idx = (kc.get("monte_carlo") or {}).get("sample_index")
        drawn.append((idx if idx is not None else len(drawn), values))
    drawn.sort(key=lambda t: t[0])
    parsed = [
        {v: float(vals[v]) for v in vectors} for _, vals in drawn if set(vectors) <= set(vals)
    ]
    return parsed, len(drawn) - len(parsed)


def shard_loss(report: dict) -> str:
    """`unlaunched_shards` / `lost_shard` counts of one klt report, as a suffix
    for an incomplete-point error (empty when the report records neither)."""
    remote = (report.get("environment") or {}).get("remote") or {}
    unlaunched = remote.get("unlaunched_shards") or 0
    lost = sum(
        1 for c in report.get("corners") or [] for d in c.get("diagnostics") or []
        if d.get("code") == "lost_shard"
    ) + sum(1 for d in report.get("diagnostics") or [] if d.get("code") == "lost_shard")
    if not (unlaunched or lost):
        return ""
    return f" ({unlaunched} unlaunched_shards, {lost} lost_shard diagnostics in the klt report)"


# --------------------------------------------------------------------------
# Monte Carlo batch collection (shared by the bespoke MC runners)
# --------------------------------------------------------------------------
#
# The whole submit -> wait -> validate -> write-sidecars sequence both MC
# benches (`sim/error-amp-offset-mc`, `sim/monte-carlo-untrimmed`) run after
# `build_mc_group()`. It lives here, not in either runner, so a collector
# defect -- or a fix -- lands once for both (issues #514, #522). Each runner
# keeps only the part that is actually bench-specific: building its own
# groups, and translating `BatchError` to its harness error type.


def record_tools(tools: dict, execution: dict | None) -> dict:
    """`sim_common.tool_versions()`, with the engine line naming the fleet's
    ngspice (not the dispatch host's) for a batch run. `tools` is copied, not
    mutated."""
    tools = dict(tools)
    if execution:
        versions = sorted({str(j["engine_version"]) for j in execution["jobs"]})
        tools["ngspice"] = f"ngspice-{'/'.join(versions)} (remote, batch fleet; not this host's ngspice)"
    return tools


def samples_path(corners_dir: Path, corner_id: str) -> Path:
    """Where a batch run keeps a point's parsed draws: the stand-in for the
    local `<corner_id>.log` the local path writes (and `emit_klt_yield.py`
    re-parses). The name is load-bearing -- readers derive it themselves with
    `log_path.with_suffix(".samples.json")`."""
    return corners_dir / f"{corner_id}.samples.json"


def collect_mc_batch(
    groups: list[batch_sim.Group],
    points: list,
    lib_sha: str,
    vectors: tuple[str, ...] | list[str],
    corners_dir: Path,
    extra_fields: Callable[[object], dict] | None = None,
) -> tuple[dict[str, list], dict]:
    """Submit one request per Monte Carlo point, wait for every report and fold
    them into `{corner_id: parsed samples}` plus the record's `execution` block.

    `groups` and `points` are positionally paired. Every point must expose
    `corner_id`, `section`, `temp_c`, `seed` and `samples`; `extra_fields(point)`
    adds bench-specific keys to that point's sidecar (the untrimmed bench's
    `config`), placed right after `section` so each bench's sidecar layout is
    what it has always been.

    Any submit/collect failure, wrong sample count, model-library mismatch or
    runner skew is a `BatchError` -- the caller translates it to its own harness
    error, and never falls back to a local run.

    Nothing is written under the bench directory until every point has passed
    those checks: an untrustworthy batch leaves no record and no half-populated
    `corners/` directory beside it, so the refusal's "no record was written" is
    literally true (issue #522; before it, only the amp-offset bench behaved
    this way). The klt reports stay in the runner's untracked build directory
    for debugging either way.
    """
    outcomes = batch_sim.collect(groups)
    blockers: list[str] = []
    parsed_by_point: dict[str, list] = {}
    jobs = []
    collected: list[tuple] = []
    for point, o in zip(points, outcomes):
        meta = batch_sim.job_meta(o, lib_sha, blockers)
        got = len(o.report["corners"])
        if got != point.samples:
            blockers.append(f"{point.corner_id}: requested {point.samples} samples, report has {got}"
                            f"{shard_loss(o.report)}")
        parsed, dropped = samples_from_report(o.report, o.group.request, vectors)
        meta["samples_dropped"] = dropped
        jobs.append(meta)
        parsed_by_point[point.corner_id] = parsed
        collected.append((point, o, meta, parsed, dropped))
    if blockers:
        raise batch_sim.BatchError(
            "batch results are not trustworthy; no record was written and nothing was run "
            "locally:\n  " + "\n  ".join(blockers)
        )
    corners_dir.mkdir(parents=True, exist_ok=True)
    for point, o, meta, parsed, dropped in collected:
        samples_path(corners_dir, point.corner_id).write_text(json.dumps({
            "point": point.corner_id, "section": point.section,
            **(extra_fields(point) if extra_fields else {}),
            "temp_c": point.temp_c, "seed": point.seed, "requested": point.samples,
            "dropped_without_values": dropped, "job_id": meta["job_id"],
            "job_ids": meta["job_ids"],
            "vectors": list(vectors), "samples": parsed,
        }, indent=1) + "\n")
        shutil.copyfile(o.group.request_path, corners_dir / f"{point.corner_id}.request.json")
    worker_environments = batch_sim.hoist_worker_environments(jobs)
    return parsed_by_point, {
        "backend": "batch",
        "mechanism": "klt sim --backend batch (2am EDA batch fleet, Spot)",
        "local_pinned_lib_sha256": lib_sha,
        "jobs": jobs,
        batch_sim.WORKER_ENVIRONMENTS_TABLE: worker_environments,
        "note": (
            "per-sample seeds come from klt's monte_carlo seed contract, not `setseed`: the "
            "statistics, not the individual draws, match a local run of the same seed"
        ),
    }


# The seed contract's own prose. These four describe how a record reports the
# way its draws were seeded -- shared behaviour, so a wording or logic
# correction to the seed note lands once for both benches rather than twice
# (issues #514, #522, #533). The two bench seed constants are injected rather
# than imported, the same dependency-injection shape `record_tools(tools, ...)`
# uses above: `SEED_A` / `SEED_B` stay each runner's own choice, so a future
# per-bench reseed is not a cross-module change.


def is_batch(execution: dict | None) -> bool:
    return (execution or {}).get("backend") == "batch"


def seed_mechanism(execution: dict | None, seed_a: int, seed_b: int) -> str:
    """How this run's draws were seeded, for the record's "Reproducible:" line.

    The local path runs a `.control` `setseed` / `reset` loop. The batch path
    has klt derive every sample's own `.options seed=` from the request's
    `monte_carlo.seed`, so a batch record that says `setseed` names a mechanism
    that did not run (issue #523). The local wording is unchanged."""
    if is_batch(execution):
        return (
            f"klt `monte_carlo` seed {seed_a} (second-seed point uses {seed_b}); klt derives "
            f"each sample's own `.options seed=` from it, so a batch run reproduces the "
            f"statistics of a local run of the same seed, not its individual draws"
        )
    return f"`setseed {seed_a}` (second-seed point uses {seed_b})"


def seed_label(execution: dict | None, seed: int) -> str:
    """One point's seed, named by the mechanism that actually drew it (#523)."""
    if is_batch(execution):
        return f"`monte_carlo` seed {seed}"
    return f"`setseed {seed}`"


def seed_convention(execution: dict | None, seed_a: int) -> str:
    """The seed clause of `experiment.statistical_convention` (#523)."""
    if is_batch(execution):
        return (
            f"klt monte_carlo seed {seed_a} (one ngspice run per sample, .options seed= "
            f"derived from it by klt, not a single ngspice PRNG stream)"
        )
    return f"fixed setseed {seed_a}"
