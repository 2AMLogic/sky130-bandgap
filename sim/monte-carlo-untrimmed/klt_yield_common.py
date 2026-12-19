#!/usr/bin/env python3
"""The `monte-carlo-untrimmed` bench's shared `all`-config contract and
`klt yield` artifact resolvers (issue #811).

A leaf module imported by the three scripts in this directory -- the runner
(`run_mc_untrimmed.py`), the envelope emitter (`emit_klt_yield.py`) and the
DR-005 qualifier (`qualify_dr005.py`) -- so each contract below is written
once instead of hand-mirrored in two or three places:

  1. The `all`-config constants and naming: `MM_SECTION`, `TEMPS_C`,
     `SUPPLY_V`, `OPERATING_VOUT_V`, `corner_id_for()` and
     `measurement_name()`. `emit_klt_yield.py` carried a copy of the four
     constants "kept in sync by hand" with the runner's own; the runner now
     imports them from here too.
  2. The sample-file selector and loaders: `resolve_sample_file()`,
     `read_draws()`, `read_sample_file()` and `load_vout_samples()`. The
     selector is the ONE rule for `<corner_id>.log` vs `<corner_id>.samples.json`;
     `qualify_dr005.py` kept a second copy of it so its digest could name
     the file the loader read (issue #738), and now digests the one byte
     buffer `read_sample_file()` parsed instead of opening the file again
     (issue #944).
  3. The `klt yield` artifact resolvers: `klt_yield_paths()`,
     `klt_yield_source()`, `complete_pair()`, `klt_yield_pair()`,
     `latest_prior_envelope()`, `klt_yield_links()` and
     `render_klt_yield_section()`. Path building, the `Source record` note
     regex and the re-mint envelope/pair resolution were each written out two
     or three times across the three scripts.
   4. The yield campaign's negative control (issue #435): `NEGATIVE_CONTROL_*`,
      `negative_control_corner_id_for()`, `negative_control_description()` and
      `negative_control_points()`. The runner writes the control's points and
      its declaration into the record; the emitter reads both back to declare
      the control on the sample set, so the two never disagree on what the
      seeded known-bad variant is.

Every resolver takes the `records/` directory it reads (and, for the links,
the `REPO_ROOT` it relativizes against) as an argument rather than reading a
module-level `HERE`, so each script binds them to its own `HERE` /
`REPO_ROOT` through a one-line wrapper.

Stdlib + `sim/bin/mc_common.py`'s `parse_samples` / `partition_by_window`
only. It imports none of its siblings -- the runner pulls in the fleet
request/collection code and the emitter the `klt` subprocess -- so importing
`emit_klt_yield.py` or `qualify_dr005.py` loads neither.
"""

from __future__ import annotations

import json
import locale
import re
import sys
from pathlib import Path

SIM_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SIM_DIR / "bin"))
from mc_common import parse_samples, partition_by_window  # noqa: E402


# --------------------------------------------------------------------------
# the `all`-config constants and naming
# --------------------------------------------------------------------------

MM_SECTION = "tt_mm"  # nominal process + MC_MM_SWITCH=1 (local mismatch on)
TEMPS_C = [-40.0, 27.0, 125.0]  # full CLAUDE.md temperature axis (both extremes + nominal)
SUPPLY_V = 3.3

# A Monte Carlo sample only counts if the core actually came up. bandgap_core
# is bistable by construction (no startup circuit -- issue #10) and the
# testbench's `.nodeset` is a solver hint, not a forced solution. A draw that
# converged to the degenerate zero-current branch is a startup datum, not a
# mismatch one; folding it into sigma(VOUT) would report a spurious
# hundreds-of-millivolts spread. Same convention and thresholds as
# sim/error-amp-offset-mc.
OPERATING_VOUT_V = (0.9, 1.5)


def corner_id_for(temp_c: float) -> str:
    return f"{MM_SECTION}_all_{temp_c:g}c_{SUPPLY_V:.2f}v"


def measurement_name(temp_c: float) -> str:
    sign = "m" if temp_c < 0 else ""
    return f"vout_all_{sign}{abs(temp_c):g}c"


# --------------------------------------------------------------------------
# the yield campaign's negative control (issue #435)
# --------------------------------------------------------------------------
#
# `klt yield` grades a campaign's own self-report, and a yield statistic that
# has never been shown to detect a bad design is not evidence (klayout-tools
# `docs/cli/yield.md#negative-control`). A `--yield-campaign` record therefore
# carries, per temperature, a *known-bad variant's own draws*: the nominal
# `all` deck with one deliberate defect injected, at the same seed, so the
# envelope can show the statistics flag it (`negative_control.verdict`).

#: Role of the negative-control points in a `--yield-campaign` record.
NEGATIVE_CONTROL_ROLE = "negative-control"

#: Appended to the nominal `all` corner id: the control is the same point.
NEGATIVE_CONTROL_SUFFIX = "_negctl"

#: The deliberate defect: every device family's local mismatch at this multiple
#: of the PDK sigma. In the pinned PDK every local-mismatch term of the three
#: families this circuit is built from is
#: ``<sw_mm_*> * mismatch_factor * MC_MM_SWITCH * AGAUSS(0,1,1)/sqrt(<area>)``
#: -- PNP (`continuous/models_bjt.spice`), `res_high_po` / its contact head
#: (`continuous/models_resistors.spice`) and the `g5v0d10v5` FETs
#: (`continuous/models_fet/sky130_fd_pr__{n,p}fet_g5v0d10v5.spice`); verified
#: by grep against the pinned tree, not assumed -- and every `.lib` section
#: declares `mismatch_factor=1`. A trailing `.param mismatch_factor=<K>` is the
#: same last-definition-wins lever the runner's `config` axis uses, and scales
#: all three families at once, so no PDK coefficient value is copied into this
#: repo. Matching sigma scales as 1/sqrt(area) (Pelgrom), so K x mismatch is
#: the spread of every device drawn at 1/K^2 its area: a layout-matching
#: failure, the failure mode this untrimmed accuracy row is exposed to.
NEGATIVE_CONTROL_MISMATCH_FACTOR = 3.0


def negative_control_corner_id_for(temp_c: float) -> str:
    return corner_id_for(temp_c) + NEGATIVE_CONTROL_SUFFIX


def negative_control_description() -> str:
    """What the control is, for the record's control points and for the
    `description` the sample set declares beside their draws."""
    k = NEGATIVE_CONTROL_MISMATCH_FACTOR
    return (
        f"the same deck, section, supply and seed with every device family's local "
        f"mismatch at {k:g}x the PDK sigma (`.param mismatch_factor={k:g}`), i.e. the "
        f"spread of every device drawn at 1/{k * k:g} its area"
    )


def negative_control_points(record: dict) -> tuple[dict, dict[str, dict]]:
    """``(declaration, {corner_id: point})`` for a yield-campaign record's
    negative control.

    ``record`` is the parsed record JSON. A record that declares no campaign
    (every record before issue #435, and a default run) returns ``({}, {})``:
    the emitter then declares no control, exactly as before. A record that
    does declare one must carry, in ``experiment.yield_campaign``, a
    ``negative_control`` declaration scaling mismatch by more than 1 and one
    ``points[]`` entry of role `NEGATIVE_CONTROL_ROLE` per temperature with
    that same scale -- anything else is a `ValueError`, because an envelope
    minted from it would either silently drop the control or declare as
    known-bad a variant that is not degraded.
    """
    campaign = (record.get("experiment") or {}).get("yield_campaign")
    if campaign is None:
        return {}, {}
    declaration = campaign.get("negative_control")
    if not isinstance(declaration, dict) or not declaration.get("description"):
        raise ValueError(
            "the record declares experiment.yield_campaign but no negative_control "
            "description; the envelope cannot name a control the record does not state"
        )
    scale = declaration.get("mismatch_factor")
    if not isinstance(scale, (int, float)) or not scale > 1.0:
        raise ValueError(
            "the record's negative control scales mismatch by "
            f"{scale!r}; a known-bad variant must scale it by more than 1"
        )
    points = {}
    for point in record.get("points") or []:
        if point.get("role") != NEGATIVE_CONTROL_ROLE:
            continue
        if point.get("mismatch_factor") != scale:
            raise ValueError(
                f"negative-control point {point.get('corner_id')!r} scaled mismatch by "
                f"{point.get('mismatch_factor')!r} but the record declares {scale!r}"
            )
        points[point["corner_id"]] = point
    missing = [
        negative_control_corner_id_for(t)
        for t in TEMPS_C
        if negative_control_corner_id_for(t) not in points
    ]
    if missing:
        raise ValueError(
            "the record declares a yield campaign but has no "
            f"{NEGATIVE_CONTROL_ROLE} point for: {', '.join(missing)}"
        )
    return declaration, points


# --------------------------------------------------------------------------
# sample files
# --------------------------------------------------------------------------


def resolve_sample_file(log_path: Path) -> Path:
    """The ONE file `load_vout_samples()` reads for a point's nominal
    `<corner_id>.log` path: the log when it exists, else the
    `<corner_id>.samples.json` a `--backend batch` record wrote beside it;
    `SystemExit` when neither exists. An existing file resolves to itself,
    so `load_vout_samples(resolve_sample_file(log))` reads exactly the path
    resolved here (issue #738); a caller that also needs that file's digest
    takes it from `read_sample_file()` rather than opening the path again
    (issue #944)."""
    if log_path.is_file():
        return log_path
    batch_path = log_path.with_suffix(".samples.json")
    if batch_path.is_file():
        return batch_path
    raise SystemExit(f"error: missing corner log: {log_path}")


def read_draws(log_path: Path) -> tuple[Path, bytes, list[float], int]:
    """The file `resolve_sample_file()` picks for a point, its raw bytes, the
    converged `vout` draws parsed from *those* bytes and the number of draws
    that did not converge, in that order.

    One resolution and one read (issue #944): a caller that digests the
    buffer -- `qualify_dr005.py`'s `source.logs` -- cites the very bytes its
    draws came from, where hashing a second read of the path (issue #738)
    cited whatever a working directory held by then. The buffer is decoded
    as `Path.read_text()` decodes a file, so the draws are those the
    sample-only loader has always returned. `SystemExit` when no sample
    parsed.

    The fourth element is the count `read_sample_file()` used to discard: the
    draws outside `OPERATING_VOUT_V`. A `klt yield` sample set declares it as
    the measurement's `censored` count (issue #435), so the envelope discloses
    how many draws reached the operating solution beside how many passed."""
    source = resolve_sample_file(log_path)
    data = source.read_bytes()
    text = data.decode(locale.getpreferredencoding(False))
    if source.suffix == ".log":
        parsed = parse_samples(text, ("vout", "vgdrv"))
    else:
        parsed = json.loads(text)["samples"]
    if not parsed:
        raise SystemExit(f"error: no Monte Carlo samples parsed from {source}")
    converged, excluded = partition_by_window(parsed, "vout", OPERATING_VOUT_V)
    return source, data, [s["vout"] for s in converged], len(excluded)


def read_sample_file(log_path: Path) -> tuple[Path, bytes, list[float]]:
    """The first three elements of `read_draws()`: the file
    `resolve_sample_file()` picks for a point, its raw bytes and the
    converged `vout` draws parsed from *those* bytes."""
    source, data, converged, _censored = read_draws(log_path)
    return source, data, converged


def load_vout_samples(log_path: Path) -> list[float]:
    """Converged `vout` draws for one point, from whichever file
    `resolve_sample_file()` picks (a local `<corner_id>.log` parsed with
    `parse_samples`, or a batch record's `<corner_id>.samples.json`).
    The draws of `read_sample_file()`, without the file they came from."""
    return read_sample_file(log_path)[2]


# --------------------------------------------------------------------------
# `klt yield` artifacts
# --------------------------------------------------------------------------

#: The `Source record` line of a re-mint's `<id>-klt-yield.md` note, as
#: `emit_klt_yield.render_remint_note` writes it.
SOURCE_RECORD_RE = re.compile(r"^- \*\*Source record\*\*: \[`([^`]+)`\]", re.MULTILINE)


def klt_yield_paths(records_dir: Path, record_id: str) -> tuple[Path, Path, Path]:
    """Where the `klt yield` envelope minted under ``record_id`` lives:
    ``(<id>-klt-yield-input.json``, ``<id>-klt-yield.json``,
    ``<id>-klt-yield.md``) -- the sample-set input, the envelope and the
    re-mint note (only an ``--envelope-id`` re-mint writes the note)."""
    return (
        records_dir / f"{record_id}-klt-yield-input.json",
        records_dir / f"{record_id}-klt-yield.json",
        records_dir / f"{record_id}-klt-yield.md",
    )


def klt_yield_source(envelope: Path) -> str | None:
    """An original envelope takes its source ID from its filename. A re-mint's
    note identifies the record that supplied its samples.
    """
    note = envelope.with_suffix(".md")
    if not note.is_file():
        return envelope.name.removesuffix("-klt-yield.json")
    match = SOURCE_RECORD_RE.search(note.read_text())
    return match.group(1) if match else None


def complete_pair(records_dir: Path, envelope_id: str) -> tuple[Path, Path] | None:
    """``(<id>-klt-yield-input.json``, ``<id>-klt-yield.json``) under
    ``records_dir`` when both files exist, else ``None``: an incomplete pair
    is no pair."""
    input_path, envelope_path, _note_path = klt_yield_paths(records_dir, envelope_id)
    return (input_path, envelope_path) if input_path.is_file() and envelope_path.is_file() else None


def latest_prior_envelope(records_dir: Path, record_id: str) -> Path | None:
    """The newest envelope on file derived from ``record_id``.

    Candidates are the source record's own ``<record_id>-klt-yield.json`` and
    every ``--envelope-id`` re-mint whose note names ``record_id`` as its
    source record. Newest by record id wins -- its ``<YYYYMMDD>-<HHMMSS>-``
    prefix is chronological -- so a second re-mint supersedes the first rather
    than the original. ``None`` when no envelope for that source record exists.
    """
    envelopes = (
        path
        for path in records_dir.glob("*-klt-yield.json")
        if path.is_file() and klt_yield_source(path) == record_id
    )
    return max(envelopes, key=lambda path: path.name, default=None)


def klt_yield_pair(records_dir: Path, record_id: str) -> tuple[Path, Path] | None:
    """The ``klt yield`` sample-set input and envelope on file for ``record_id``.

    A re-mint (``emit_klt_yield.py --envelope-id``) outranks the record's own
    pair: the newest complete ``<id>-klt-yield-input.json`` /
    ``<id>-klt-yield.json`` pair whose sibling ``<id>-klt-yield.md`` note (the
    producer's ``render_remint_note``) names ``record_id`` exactly as its
    **Source record**. Newest by record id: its ``<YYYYMMDD>-<HHMMSS>-`` prefix
    is chronological and the rest breaks ties. Failing that, the complete pair
    named for ``record_id`` itself. Both files always come from one id, and an
    incomplete pair is no pair. ``None`` when neither rule finds one.
    """
    remints = []
    for note in records_dir.glob("*-klt-yield.md"):
        if not note.is_file():
            continue
        match = SOURCE_RECORD_RE.search(note.read_text())
        if match is None or match.group(1) != record_id:
            continue
        envelope_id = note.name.removesuffix("-klt-yield.md")
        pair = complete_pair(records_dir, envelope_id)
        if pair is not None:
            remints.append((envelope_id, pair))
    if remints:
        return max(remints, key=lambda item: item[0])[1]
    return complete_pair(records_dir, record_id)


def klt_yield_links(records_dir: Path, record_id: str, repo_root: Path) -> list[tuple[str, str]]:
    """Extra `- **Links**:` rows for the `klt yield` envelope minted for
    ``record_id``, if it was emitted and is that record's own; else ``[]``."""
    input_path, output_path, _note_path = klt_yield_paths(records_dir, record_id)
    if not (input_path.is_file() and output_path.is_file()):
        return []
    if klt_yield_source(output_path) != record_id:
        return []
    return [
        ("klt_yield_input", str(input_path.relative_to(repo_root))),
        ("klt_yield_envelope", str(output_path.relative_to(repo_root))),
    ]


def render_klt_yield_section(records_dir: Path, record_id: str) -> list[str]:
    """`## klt yield envelope` section: the machine-checkable envelope
    `emit_klt_yield.py` produces from this record's own converged `all`-config
    samples, per issue #180's acceptance criteria ("if the pinned klt build
    exposes klt yield, emit its JSON envelope alongside the ngspice-driven
    record ... If it does not, say so in the record rather than silently
    omitting it"). `emit_klt_yield.py` runs as a separate, later step (it
    re-parses this record's own corner logs, no new simulation), so this
    function reads whatever is on disk at render time rather than assuming
    order -- calling it again after `emit_klt_yield.py` has run re-renders
    this section with the real numbers.
    """
    L: list[str] = []
    add = L.append
    input_path, output_path, _note_path = klt_yield_paths(records_dir, record_id)
    add("## klt yield envelope (klayout-tools, issue #180)")
    add("")
    has_input = input_path.is_file()
    has_output = output_path.is_file()
    if not (has_input and has_output):
        add(
            f"Beside this source record, `{input_path.name}` is {'present' if has_input else 'missing'} "
            f"and `{output_path.name}` is {'present' if has_output else 'missing'}. "
            "Both files are needed to display the `klt yield` cross-check here. "
            "The yield figures in the table above are ngspice empirical in-window fractions."
        )
        add("")
        return L
    source = klt_yield_source(output_path)
    if source != record_id:
        attribution = f"names `{source}` as its source" if source else "has no source record attribution"
        add(f"The re-mint note for `{output_path.name}` {attribution}.")
        add("")
        return L
    payload = json.loads(output_path.read_text())
    add(
        "Machine-checkable envelope emitted by "
        "`sim/monte-carlo-untrimmed/emit_klt_yield.py` from this record's own converged "
        "`all`-config `vout` samples (the spec-relevant row; see the yield table above) "
        "-- combined with, not instead of, the process-corner evidence "
        "(`sim/output-voltage-tc`, issue #11), per klayout-tools#344. `klt yield` reports "
        "its own confidence interval, Cp/Cpk, sigma-to-spec, and a required-sample-size "
        "verdict alongside the point estimate."
    )
    add("")
    add("| measurement | n | klt empirical yield | 95% CI | Cpk | sample-size verdict |")
    add("|---|---|---|---|---|---|")
    for m in payload.get("measurements", []):
        emp = m.get("yield", {}).get("empirical", {}) or {}
        ci = emp.get("confidence_interval", {}) or {}
        cap = m.get("capability", {}) or {}
        size = m.get("sample_size", {}) or {}
        add(
            f"| `{m.get('name')}` | {m.get('n')} | "
            f"{emp.get('estimate', float('nan')):.4f} | "
            f"[{ci.get('low', float('nan')):.4f}, {ci.get('high', float('nan')):.4f}] | "
            f"{cap.get('cpk', float('nan')):.4f} | {size.get('verdict', '?')} |"
        )
    L.extend(render_negative_control_rows(payload))
    warnings = [w for m in payload.get("measurements", []) for w in m.get("warnings", [])]
    if warnings:
        add("")
        add(
            "`klt yield` warnings (carried through verbatim, not summarized away): "
            + " ".join(warnings)
        )
    add("")
    return L


def render_negative_control_rows(payload: dict) -> list[str]:
    """The negative-control table of `render_klt_yield_section()`: one row per
    measurement whose envelope declares a control, each with the verdict `klt
    yield` gave it. Empty for an envelope that declares none, so a record
    minted before a control existed re-renders exactly as it was written.

    `klt yield` reports `detected` only when the control's empirical yield is
    lower than the nominal's *and* the two exact confidence intervals do not
    overlap; the point estimates are shown beside the verdict so a
    `not_detected` reads as what it is -- intervals that overlap -- and not
    as a pass. `not_applicable` is a measurement's own declared exemption and
    carries no yield, so its reason is printed in place of the figures."""
    declared = [
        (m, m["negative_control"])
        for m in payload.get("measurements", [])
        if m.get("negative_control")
        and isinstance(m["negative_control"], dict)
        and m["negative_control"].get("verdict")
    ]
    if not declared:
        return []
    L: list[str] = []
    # A blank line first: this block follows the measurement table's last row.
    L.append("")
    L.append(
        "Negative control: each temperature's seeded known-bad variant, drawn by this "
        "same record and graded by `klt yield` against the same limits. `detected` means "
        "the control's yield is lower with a confidence interval clear of the nominal's."
    )
    L.append("")
    L.append("| measurement | control n | control yield | 95% CI | nominal yield | negative-control verdict |")
    L.append("|---|---|---|---|---|---|")
    for m, control in declared:
        name = f"| `{m.get('name')}` |"
        if control.get("verdict") == "not_applicable":
            L.append(f"{name} not applicable | | | | not_applicable |")
            continue
        emp = (control.get("yield") or {}).get("empirical", {}) or {}
        ci = emp.get("confidence_interval", {}) or {}
        L.append(
            f"{name} {control.get('n')} | "
            f"{emp.get('estimate', float('nan')):.4f} | "
            f"[{ci.get('low', float('nan')):.4f}, {ci.get('high', float('nan')):.4f}] | "
            f"{control.get('nominal_empirical_estimate', float('nan')):.4f} | "
            f"{control.get('verdict', '?')} |"
        )
    for m, control in declared:
        if control.get("verdict") == "not_applicable" and control.get("reason"):
            L.append("")
            L.append(f"- `{m.get('name')}` is exempt because: {control['reason']}")
    descriptions = sorted({str(c.get("description")) for _m, c in declared if c.get("description")})
    for description in descriptions:
        L.append("")
        L.append(f"- Control variant: {description}.")
    return L
