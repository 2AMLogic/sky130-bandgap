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
     `read_sample_file()` and `load_vout_samples()`. The selector is the
     ONE rule for `<corner_id>.log` vs `<corner_id>.samples.json`;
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


def read_sample_file(log_path: Path) -> tuple[Path, bytes, list[float]]:
    """The file `resolve_sample_file()` picks for a point, its raw bytes and
    the converged `vout` draws parsed from *those* bytes, in that order.

    One resolution and one read (issue #944): a caller that digests the
    buffer -- `qualify_dr005.py`'s `source.logs` -- cites the very bytes its
    draws came from, where hashing a second read of the path (issue #738)
    cited whatever a working directory held by then. The buffer is decoded
    as `Path.read_text()` decodes a file, so the draws are those the
    sample-only loader has always returned. `SystemExit` when no sample
    parsed."""
    source = resolve_sample_file(log_path)
    data = source.read_bytes()
    text = data.decode(locale.getpreferredencoding(False))
    if source.suffix == ".log":
        parsed = parse_samples(text, ("vout", "vgdrv"))
    else:
        parsed = json.loads(text)["samples"]
    if not parsed:
        raise SystemExit(f"error: no Monte Carlo samples parsed from {source}")
    converged, _excluded = partition_by_window(parsed, "vout", OPERATING_VOUT_V)
    return source, data, [s["vout"] for s in converged]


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
    warnings = [w for m in payload.get("measurements", []) for w in m.get("warnings", [])]
    if warnings:
        add("")
        add(
            "`klt yield` warnings (carried through verbatim, not summarized away): "
            + " ".join(warnings)
        )
    add("")
    return L
