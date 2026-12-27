#!/usr/bin/env python3
"""The generic per-bench runner for the post-layout (extracted-netlist)
`sim/*-post-layout/run_*.py` experiment scripts: the flag set every bench
accepts (`parse_post_layout_args`), the claim and LVS-verdict guards
(`resolve_record_claim_and_title`, `check_claim_matches_lvs_verdict`), the
runner itself (`run_post_layout_experiment`: record minting, the append-only
refusal, the corner loop and the `provenance: extracted` record schema) and
the `__main__` dispatch (`main_wrapper`) -- moved verbatim out of
`sim/bin/post_layout_common.py` (issue #803). That module keeps the layer
these sit on top of: layout-record resolution, `klt extract --parasitics`,
the cross-bench parasitics-snapshot lookup, the SPICE netlist translation
and `build_extracted_body()`.

Follows `sim/bin/sim_common.py`'s sibling-module rule for bench families
(alongside `post_layout_common.py`, `injector_common.py`, `mc_common.py` and
`res_array_common.py`). The boundary is one-way: this module takes
`PostLayoutError`, `SIM_DIR`, `REPO_ROOT`, `build_extracted_body` and the
injector guard `require_layout_draws_injector` from `post_layout_common`, and
nothing there imports this module, so the extraction/translation layer's
other consumers (`sim/pex-native/`, `scripts/ci/tests/test_mos_flavour.py`)
no longer pull in `argparse` or `batch_sim` to reach it.

Three preconditions are `sim_common`'s single implementations, delegated to
rather than copied: the PDK-pin / `ngspice` check
(`sim_common.check_pdk_and_ngspice()`, issue #247), the append-only record-path
guard (`sim_common.check_record_paths()`, issue #932) and the `__main__` error
dispatch (`sim_common.run_cli()`, issue #753).

The per-bench CLI is parsed here and only here (issue #884): a bench hands
its `run()` the original `argv`, and `run_post_layout_experiment()` parses it
once. The two guarded startup benches used to parse it themselves as well,
ahead of the injector guard, so that `--help` and a malformed flag never
needed the layout record; the runner now runs that guard for a bench that
declares `requires_drawn_injector=True`, first thing after its own parse, so
the ordering holds without a second parser.
"""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

import batch_sim  # noqa: E402
import sim_common  # noqa: E402
from post_layout_common import (  # noqa: E402  (importers put sim/bin on sys.path first)
    EXTRACTION_MODE_GRAPH,
    EXTRACTION_MODE_STAR,
    PostLayoutError,
    REPO_ROOT,
    SIM_DIR,
    build_extracted_body,
    require_layout_draws_injector,
)


def parse_post_layout_args(argv: list[str], doc: str = "") -> argparse.Namespace:
    """The flag set every `sim/*-post-layout/run_*.py` accepts (the subset of
    `corner-run.py`'s flags that is meaningful when the matrix, measurements
    and deck all come from the wrapped experiment's own manifest).

    `--process` / `--temp` / `--supply` / `--subset-reason` mirror
    `corner-run.py`'s flags of the same names and exist for the same reason
    (issue #284): a post-layout bench that declares a full matrix in its own
    runner script previously had NO way to be re-run over fewer points without
    editing that script, so a host too slow to carry the full matrix serially
    left the bench un-re-runnable rather than re-runnable-with-a-stated-reason.
    They are opt-in and change no default: omit them and the bench resolves
    exactly the matrix it always did. `sim/README.md`'s subset rule is enforced
    on this path the same way it is on `corner-run.py`'s -- `--subset-reason` is
    REQUIRED as soon as the resolved matrix is a subset, and the reason is
    written into the record body.

    Note the argparse gotcha these flags inherit from `corner-run.py`: a
    negative temperature must be passed as `--temp=-40` (with the `=`), because
    a bare `--temp -40` is read as a missing argument followed by an unknown
    option.

    `-j`/`--jobs` is `corner-run.py`'s flag of the same name, declared by the
    shared `sim_common.add_jobs_arg()` (issues #308, #720): default `1` runs
    the matrix serially (today's unchanged behavior), `> 1` runs that many
    corners concurrently via `run_matrix_and_write_record()`'s shared
    implementation, and `--backend batch` refuses `> 1` through
    `sim_common.reject_batch_jobs()`.
    """
    p = argparse.ArgumentParser(description=doc)
    p.add_argument("--supersedes", default="")
    p.add_argument("--author", default="")
    p.add_argument(
        "--timeout",
        type=int,
        default=None,
        help=(
            "per-corner ngspice timeout in seconds (default: 300 locally, "
            f"{batch_sim.POST_LAYOUT_BATCH_TIMEOUT_S} with --backend batch). With "
            "--backend batch a value whose per-shard job bound cannot fit the fleet's "
            f"whole-job ceiling ({batch_sim.FLEET_JOB_CEILING_S} s, i.e. more than "
            f"{batch_sim.FLEET_JOB_CEILING_S - batch_sim.FLEET_JOB_OVERHEAD_S} s per corner) "
            "is an error, not a warning"
        ),
    )
    sim_common.add_batch_args(
        p,
        backend_help=(
            "where corners run (default: local). 'batch' sends the matrix to the Spot batch "
            "fleet through `klt sim --backend batch`; available for "
            f"{sorted(batch_sim.POST_LAYOUT_BATCH_ENABLED_SLUGS)} only (see sim/README.md). "
            "A failed batch submission is an error -- it never falls back to a local run"
        ),
    )
    sim_common.add_jobs_arg(p)
    p.add_argument("--allow-pdk-mismatch", action="store_true")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument(
        "--resistance-network",
        action="store_true",
        help=(
            "resolve the parasitics snapshot under the graph-derived extraction identity "
            "(issue #613): `klt pex --extract-only --resistance-graph --resistance-network` "
            "on the pinned klt release writes each multi-terminal net's reduced terminal "
            "network in place of the star. Every bench given this flag resolves the same "
            "snapshot (`<layout-record-id>-pdk-klt<version>-graph`); without it the "
            "historical `klt extract --parasitics` star snapshot is resolved, unchanged"
        ),
    )
    p.add_argument(
        "--process",
        type=sim_common.csv_list,
        default=None,
        help="process corners (default: the wrapped manifest's, or this bench's own pin)",
    )
    p.add_argument(
        "--temp",
        type=sim_common.csv_floats,
        default=None,
        help="temperatures in C, e.g. --temp=-40,125 (default: as above)",
    )
    p.add_argument(
        "--supply",
        type=sim_common.csv_floats,
        default=None,
        help="supply voltages (default: as above)",
    )
    p.add_argument(
        "--subset-reason",
        default="",
        help="why a subset of the full PVT matrix is acceptable (required for subsets)",
    )
    args = p.parse_args(argv)
    if args.timeout is None:
        args.timeout = (
            batch_sim.POST_LAYOUT_BATCH_TIMEOUT_S if args.backend == "batch" else 300
        )
    return args


def resolve_record_claim_and_title(
    *,
    slug: str,
    wrapped_experiment: str,
    raw: dict,
    fallback_title: str,
    claim_tail: str | None,
    claim_split: str | None,
    error,
) -> tuple[str, str, bool]:
    """Decide the `claim` and `title` an `extracted`-provenance record carries,
    for either of the two manifest shapes `run_post_layout_experiment` supports.

    Extracted from that function so the rule is testable without a PDK, ngspice
    or `klt` on PATH -- every branch below is a mislabeling guard, which is
    exactly the kind of thing that should not first be exercised at the moment
    a record is being written. `error` is the exception class to raise (the
    caller passes `cr.HarnessError`; a test can pass anything).

    Returns `(claim_text, title, owns_its_manifest)`.

    - **Wrapping shape** (`claim_tail` is a string): the manifest belongs to
      the SCHEMATIC-level bench and its claim's trailing sentence describes
      that DUT ("Measures design/bandgap_core.sch ..."), which is accurate for
      that manifest's own records and misleading for this one. Keep the
      spec-line identification up to `claim_split` (default `"Measures "`),
      replace the provenance tail with `claim_tail`, and mark the title
      `-- POST-LAYOUT (extracted netlist)`. Passing `claim_split` explicitly
      makes its presence mandatory, so a manifest that does not contain the
      marker fails loudly instead of silently keeping its schematic-level
      sentence.
    - **Own-manifest shape** (`claim_tail is None`, issue #299): the manifest
      is the post-layout bench's own, already written for the extracted DUT.
      Claim and title are used verbatim. Legal only when the manifest IS this
      bench's own -- otherwise the result would be another bench's
      schematic-level claim copied verbatim into an extracted-provenance
      record, the same mislabeling the `claim_split` guard prevents.
    """
    if claim_tail is not None:
        marker = claim_split if claim_split is not None else "Measures "
        if claim_split is not None and claim_split not in raw["claim"]:
            raise error(
                f"{slug}: claim_split {claim_split!r} does not occur in "
                f"{wrapped_experiment}'s own claim -- the post-layout record would keep "
                "that manifest's schematic-level provenance sentence verbatim"
            )
        claim_head = raw["claim"].split(marker)[0].rstrip()
        title = raw.get("title", fallback_title) + " -- POST-LAYOUT (extracted netlist)"
        return claim_head + " " + claim_tail, title, False

    if wrapped_experiment != slug:
        raise error(
            f"{slug}: claim_tail=None means 'this manifest is already written for "
            f"the post-layout DUT', but this bench wraps {wrapped_experiment}'s "
            "manifest -- using another bench's claim verbatim in an "
            "extracted-provenance record is exactly the mislabeling the "
            "claim_split guard exists to prevent; supply a claim_tail instead"
        )
    if claim_split is not None:
        raise error(
            f"{slug}: claim_split is meaningless with claim_tail=None (nothing is "
            "being replaced) -- pass one or the other, not both"
        )
    if raw.get("provenance") != "extracted":
        raise error(
            f"{slug}: claim_tail=None uses this manifest's claim verbatim in an "
            "extracted-provenance record, so the manifest must declare "
            f"\"provenance\": \"extracted\" itself -- it declares "
            f"{raw.get('provenance')!r}"
        )
    return raw["claim"], raw.get("title", fallback_title), True


def check_claim_matches_lvs_verdict(
    slug: str,
    claim_text: str,
    layout_provenance: dict,
    error,
) -> None:
    """Refuse a claim that asserts an "LVS-clean" layout while the selected
    record's own combined LVS report disagrees (issue #621).

    Extracted from `run_post_layout_experiment` so the rule is testable
    without a PDK, ngspice or `klt` on PATH -- the same reason
    `resolve_record_claim_and_title` exists. `error` is the exception class
    to raise (callers pass `cr.HarnessError`; a test can pass anything).

    The historical claims this guard retired said "the ROUTED, LVS-clean
    bandgap-core layout" at a time when the graded record's LVS verdict was
    `mismatch_count: 0`. The thick-oxide record's verdict is 5 disclosed
    mismatches, and a claim is a sentence about the DUT -- it must not
    assert a verdict the record's own evidence contradicts. Records carry
    the actual verdict in `layout_provenance["layout_lvs"]` and cite it
    under 'Netlist provenance' instead. A record with no `lvs.combined.json`
    (predating it) has no verdict to contradict, so the guard passes.
    """
    lvs = layout_provenance.get("layout_lvs") or {}
    if "lvs-clean" in claim_text.lower() and lvs.get("mismatch_count"):
        raise error(
            f"{slug}: the claim text asserts an 'LVS-clean' layout, but layout record "
            f"{layout_provenance.get('layout_record_id')}'s combined LVS report carries "
            f"mismatch_count={lvs.get('mismatch_count')} (status {lvs.get('status')!r}). "
            "Cite the record's actual LVS verdict under 'Netlist provenance' instead of "
            "asserting cleanliness (issue #621)"
        )


def run_post_layout_experiment(
    cr,
    here: Path,
    slug: str,
    wrapped_experiment: str,
    claim_tail: str | None,
    argv: list[str],
    temp_override: list[float] | None = None,
    supply_override: list[float] | None = None,
    process_override: list[str] | None = None,
    subset_reason: str = "",
    claim_split: str | None = None,
    requires_drawn_injector: bool = False,
) -> int:
    """Run one bench's whole post-layout re-verification and write its record.

    `here` is the `sim/<slug>/` directory of the POST-LAYOUT experiment (the
    caller's own `Path(__file__).parent`); `wrapped_experiment` is the slug
    under `sim/` whose `experiment.json` supplies the corner matrix, deck
    options and measurement limits. The testbench netlisted to carry them is
    that manifest's own `schematic` (issue #942): the runner takes no
    separate path, so a wrapper cannot pair a manifest's measurements with a
    testbench other than the one the manifest declares. The same
    repository-relative path goes to `build_extracted_body()`, the record's
    `links.testbench` and its `provenance_source` sentence.

    Two shapes, both supported here:

    - **Wrapping** (the usual one, and what "wrapped" in these parameter names
      means): `wrapped_experiment` is the SCHEMATIC-level bench whose manifest
      and testbench are reused UNCHANGED -- never edited, so the only variable
      between its records and this one is the DUT body. Pass a `claim_tail`
      (and, where the manifest's claim needs it, a `claim_split`).
    - **Own-manifest** (issue #299): `wrapped_experiment == slug` and the
      post-layout bench carries its own `experiment.json` + `testbench/`
      because the schematic-level bench's measurements cannot be reused at
      all. Pass `claim_tail=None`; see below.

    `temp_override`/`supply_override`/`process_override` restrict the runner's
    outer temperature/supply/process axis. Two distinct reasons a bench does
    this, both ending in the same `is_subset` bookkeeping:

    - the deck sweeps that axis INTERNALLY, so outer points would be identical
      reruns (`output-voltage-tc`'s box TC collapses temperature;
      `line-regulation`'s in-deck `dc v1 2.97 3.63 ...` sweep collapses supply,
      since ngspice's `.dc <source>` sweep overrides the outer `vsup` value for
      that source regardless of the corner loop);
    - issue #16's Acceptance Criteria ask for a bench "at worst corners"
      rather than over the full matrix -- which is what `process_override`
      (added by the startup increment) exists for, alongside the temperature
      and supply extremes.

    Any of the three makes the run a subset, so `subset_reason` is then
    REQUIRED -- there is no `--subset-reason` flag on this path, and
    `sim/README.md` makes the justification a prose obligation for bespoke
    scripts.

    `claim_split` names the phrase in the wrapped manifest's own `claim` at
    which its schematic-level provenance description begins; everything from
    there is dropped and `claim_tail` is appended instead. It defaults to
    `"Measures "` (what the first three post-layout benches' manifests all
    use). Passing it EXPLICITLY also makes its presence mandatory: a manifest
    whose claim does not contain the marker would otherwise silently keep its
    "... design/bandgap_core.sch ..." sentence in an `extracted`-provenance
    record, which is exactly the mislabeling issue #16 is guarding against.

    `requires_drawn_injector` declares that this bench's DUT is the COMPOSED
    cell -- core plus the drawn startup injector -- so the layout record
    under test must draw the injector. The runner then runs the existing
    guard, `post_layout_common.require_layout_draws_injector()`, itself
    (issue #884): first thing after the one parse of `argv` and before every
    other precondition, which is where the two startup benches' own wrappers
    used to run it. So `--help` and a malformed flag are still answered by
    the parser alone, without touching the layout record, and a core-only
    record is still refused before the PDK, `klt`, the wrapped manifest or
    any parasitics are looked at. The guard returns the record it checked,
    and that selection -- not a second read of `reports/LATEST` -- is what
    `build_extracted_body()` extracts and cites (issue #869): a pointer
    advanced after the check cannot hand the extraction a record the check
    never saw. The two own-manifest startup benches declare it; the other
    five have no record precondition and leave `build_extracted_body()` to
    resolve `LATEST` as they always did.

    `claim_tail=None` selects the OTHER manifest shape this runner supports
    (issue #299): a bench that owns its own post-layout manifest instead of
    wrapping a schematic-level one. There is then no schematic-level
    provenance sentence to split off -- the manifest's `claim` is already
    written for the extracted DUT -- so it is used verbatim and the title is
    taken verbatim too (no `-- POST-LAYOUT (extracted netlist)` suffix, since
    the manifest says it itself). This is only legal when the manifest IS this
    bench's own (`wrapped_experiment == slug`); passing `claim_tail=None`
    while wrapping somebody else's manifest would copy that bench's
    schematic-level claim into an `extracted`-provenance record verbatim,
    which is the same mislabeling the `claim_split` guard above exists to
    prevent, so it raises instead.

    Two benches need that shape rather than the wrapping one:
    `sim/startup-stability-post-layout/` and `sim/startup-ramp-post-layout/`.
    Their schematic-level manifests measure control-dependent quantities
    (`imin_off_bare`, `i_off_bare`, `ncross_bare`, `dvref`, `i_standing`,
    `i_su_standing`, `vref_n`, `gn_n`) against a bare-core control instance
    the drawn cell cannot express since issue #285 drew the injector into it,
    so reusing those manifests unchanged is not possible at all -- see either
    manifest's own "WHY THIS MANIFEST EXISTS" note.

    Exit status matches `corner-run.py`: 0 all checks passed, 2 a record was
    written but something failed (raises otherwise, so the caller maps
    HarnessError/PostLayoutError to 1).
    """
    args = parse_post_layout_args(argv)
    # The injector guard for a bench that declared `requires_drawn_injector`
    # (see the docstring) runs right after the parse, before anything else:
    # `--help` / a bad flag never need the layout record, the refusal precedes
    # every other precondition, and what it checked is what gets extracted
    # (#869, #884).
    layout_selection = (
        require_layout_draws_injector(slug) if requires_drawn_injector else None
    )
    batch = args.backend == "batch"
    sim_common.reject_batch_jobs(args, cr.HarnessError)
    if batch:
        try:
            batch_sim.require_batch_enabled(
                slug, batch_sim.POST_LAYOUT_BATCH_ENABLED_SLUGS, dry_run=args.dry_run
            )
            # Refuse an unenforceable per-corner budget here, before any work:
            # a `--timeout` whose single-unit job bound already exceeds the
            # fleet ceiling cannot be fixed by any `remote.hosts` split, so
            # klt would warn and submit a job that is killed at the ceiling
            # with every unit reported `batch_job_timeout` (issue #510).
            # `build_groups()` re-checks each request's real unit count.
            batch_sim.require_job_bound_fits(1, args.timeout, what=f"{slug} --timeout")
        except batch_sim.BatchError as err:
            raise cr.HarnessError(str(err)) from err

    # CLI axis overrides (issue #284) may only fill in an axis this bench's own
    # runner script leaves open. An axis the script pins deliberately -- because
    # the deck sweeps it INTERNALLY, or because the bench's acceptance criteria
    # scope it to worst corners -- is not negotiable from the command line: a
    # caller who "restored" line-regulation's supply axis here would silently be
    # re-running ngspice's own .dc sweep 3 times, and the record would not say so.
    for axis, caller_value, cli_value in (
        ("process", process_override, args.process),
        ("temp", temp_override, args.temp),
        ("supply", supply_override, args.supply),
    ):
        if cli_value is not None and caller_value is not None:
            raise cr.HarnessError(
                f"{slug}: --{axis} given on the command line, but this bench's own "
                f"runner script already pins its {axis} axis to {caller_value!r} for a "
                "reason stated in that script; edit the script (and its stated reason) "
                "rather than overriding it per-invocation"
            )
    process_override = args.process if process_override is None else process_override
    temp_override = args.temp if temp_override is None else temp_override
    supply_override = args.supply if supply_override is None else supply_override
    if args.subset_reason:
        subset_reason = (
            f"{subset_reason.rstrip()} {args.subset_reason}".strip()
            if subset_reason
            else args.subset_reason
        )

    pin = cr.load_pin()
    pdk = sim_common.check_pdk_and_ngspice(
        pin, args.allow_pdk_mismatch, verbose=False, require_ngspice=not batch
    )
    # Batch requests name `models.pdk` from the pin dict: hand them the RESOLVED
    # variant so a `PDK=` override reaches the fleet, same as extraction.
    batch_pin = {**pin, "variant": pdk.variant}
    if not shutil.which("klt"):
        raise cr.HarnessError("klt (klayout-tools) not found on PATH")

    wrapped_dir = SIM_DIR / wrapped_experiment
    exp = cr.load_experiment(wrapped_dir)
    # The testbench is the manifest's `schematic`, cited repository-relative
    # like the manifest link below (#942).
    wrapped_schematic = str((wrapped_dir / exp.raw["schematic"]).relative_to(REPO_ROOT))
    claim_text, title, owns_its_manifest = resolve_record_claim_and_title(
        slug=slug,
        wrapped_experiment=wrapped_experiment,
        raw=exp.raw,
        fallback_title=exp.slug,
        claim_tail=claim_tail,
        claim_split=claim_split,
        error=cr.HarnessError,
    )
    if args.resistance_network:
        # Every manifest's claim names the star extraction it was written
        # for; a graph-mode record measured the graph-derived netlist, so the
        # claim says what it measured (issue #613).
        claim_text = claim_text.replace(
            "klt extract --parasitics",
            "klt pex --extract-only --resistance-graph --resistance-network",
        )

    class _Args:
        quick = False
        process = process_override
        temp = temp_override
        supply = supply_override

    matrix, is_subset = cr.build_matrix(exp, _Args(), pin)
    if is_subset and not subset_reason:
        raise cr.HarnessError(
            f"{slug}: the resolved matrix is a subset of {wrapped_experiment}'s own "
            "corners but no subset_reason was supplied -- sim/README.md requires the "
            "justification in the record body"
        )
    reason = subset_reason if is_subset else ""

    record_id, git_info, now = sim_common.new_record_id()

    records_dir, _, corners_dir, record_md, record_json, snapshot = sim_common.check_record_paths(
        here, record_id, error=cr.HarnessError
    )

    run_dir = SIM_DIR / "build" / slug / record_id
    run_dir.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(SIM_DIR / "spiceinit", run_dir / ".spiceinit")

    body, layout_provenance = build_extracted_body(
        cr, pdk, run_dir, here / "parasitics-snapshot", wrapped_schematic,
        layout_selection=layout_selection,
        extraction_mode=(
            EXTRACTION_MODE_GRAPH if args.resistance_network else EXTRACTION_MODE_STAR
        ),
    )

    # Claim-vs-verdict guard (issue #621): see
    # `check_claim_matches_lvs_verdict` -- the record's actual verdict is
    # carried in layout_provenance (layout_lvs) and cited under 'Netlist
    # provenance'; the claim text has to say that instead.
    check_claim_matches_lvs_verdict(slug, claim_text, layout_provenance, cr.HarnessError)

    print(f"experiment      : {slug}")
    print(f"record id       : {record_id}")
    print(f"layout record   : {layout_provenance['layout_record_id']}")
    print(f"layout gds      : {layout_provenance['layout_gds_source']['kind']}")
    print(f"parasitics      : {layout_provenance['parasitics_snapshot']['source']}")
    print(f"corner points   : {len(matrix)}" + (" (SUBSET)" if is_subset else " (full matrix)"))

    spiceinit_text = (SIM_DIR / "spiceinit").read_text()

    if args.dry_run and batch:
        try:
            groups = batch_sim.build_groups(
                exp, batch_pin, matrix, body, spiceinit_text, run_dir / "batch", args.timeout,
                capacity_wait_s=args.batch_capacity_wait_s,
                runner_version_check=args.batch_runner_version_check,
                poll_interval_s=30.0, gate_slug=slug, allow_step_requests=True,
                enforce_job_ceiling=True,
            )
        except batch_sim.BatchError as err:
            raise cr.HarnessError(str(err)) from err
        batch_sim.print_batch_dry_run(groups)
        return 0

    if args.dry_run:
        print("\n-- corner list --")
        for corner in matrix:
            print(f"  {corner.id}")
        print(f"\n-- deck for {matrix[0].id} --")
        print(cr.build_deck(exp, pdk, matrix[0], body))
        print("\n(dry run: nothing written under sim/)")
        return 0

    gds_source = layout_provenance["layout_gds_source"]
    if gds_source["kind"] == "artifact-store":
        gds_citation = (
            f"{gds_source['manifest']}#{gds_source['entry']} "
            f"(sha256 {str(gds_source.get('sha256'))[:16]}..., fetched via `klt artifact get` "
            f"to {layout_provenance['layout_gds']})"
        )
    else:
        gds_citation = layout_provenance["layout_gds"]
    # The extraction the record measured, as the snapshot resolver reports it
    # (issue #613): the star model or the pinned wheel's graph-derived network.
    if layout_provenance["parasitics_snapshot"].get("extraction_mode") == EXTRACTION_MODE_GRAPH:
        extraction_citation = (
            "via `klt pex --extract-only --resistance-graph --resistance-network` "
            f"(klt {layout_provenance['parasitics_snapshot'].get('klt_version')})"
        )
    else:
        extraction_citation = "via `klt extract --parasitics`"
    experiment_fields = {
        "slug": slug,
        "title": title,
        "claim": claim_text,
        "provenance": "extracted",
        "provenance_source": (
            f"{gds_citation} {extraction_citation} "
            f"(layout record {layout_provenance['layout_record_id']}), translated by "
            "sim/bin/post_layout_common.py, "
            + ("over this bench's own " if owns_its_manifest else "wrapped over the unmodified ")
            + f"{wrapped_schematic}"
        ),
        "statistical_convention": exp.raw.get("statistical_convention", "N/A"),
    }
    execute_matrix = None
    if batch:
        execute_matrix = batch_sim.make_matrix_executor(
            cr,
            exp=exp,
            pin=batch_pin,
            pdk=pdk,
            body=body,
            spiceinit_text=spiceinit_text,
            work_dir=run_dir / "batch",
            repo_root=REPO_ROOT,
            args=args,
            gate_slug=slug,
            enforce_job_ceiling=True,
        )

    _record, overall = sim_common.run_matrix_and_write_record(
        cr,
        exp=exp,
        matrix=matrix,
        is_subset=is_subset,
        subset_reason=reason,
        pdk=pdk,
        pin=pin,
        body=body,
        run_dir=run_dir,
        corners_dir=corners_dir,
        records_dir=records_dir,
        record_md=record_md,
        record_json=record_json,
        snapshot=snapshot,
        record_id=record_id,
        git_info=git_info,
        now=now,
        args=args,
        experiment_fields=experiment_fields,
        links={
            "testbench": wrapped_schematic,
            "manifest": str((wrapped_dir / "experiment.json").relative_to(REPO_ROOT)),
        },
        record_extra={"layout_provenance": layout_provenance},
        execute_matrix=execute_matrix,
    )
    return 0 if overall else 2


def main_wrapper(cr, run) -> None:
    """`if __name__ == "__main__":` body shared by the per-bench scripts --
    maps the two harness exception types to exit status 1 (no record written),
    the same convention `corner-run.py` uses."""
    sim_common.run_cli(run, prog=Path(sys.argv[0]).name, error=(cr.HarnessError, PostLayoutError))
