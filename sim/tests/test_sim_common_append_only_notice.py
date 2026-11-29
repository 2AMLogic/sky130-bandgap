#!/usr/bin/env python3
"""Coverage for `sim_common.append_only_notice()` -- the closing
`Written by ... Append-only: never edit this file ...` sentence every record
writer under `sim/` shares (issue #725).

Until #725 each writer carried a private copy of that sentence -- nine
sites: `corner-run.py`, `mc_common.py` and six bespoke runners
(`run_trim_lsb_chained.py` twice) -- so a wording change had to be kept in
lockstep across all of them, and three of the copies had drifted to `--`
where the rest used an em dash. The helper is pinned against committed
evidence rather than a fixture it could agree with itself about:

  * The exact sentence for a given runner path, and verbatim pass-through of
    the path (a mode suffix such as ` --qualify-dr005` included).
  * The closing line of every committed record under `sim/*/records/` is
    reproduced from the runner path it names -- byte for byte, except for the
    three writers whose committed `--` form the helper normalises to an em
    dash. That normalisation touches future records only; committed evidence
    is append-only and is never edited.
  * Every non-MC writer, run on its own committed record, emits that closing
    line through the helper: the five record-JSON-re-renderable entry points,
    `psrr-injector-candidates`' `_results`-backed renderer, the
    `--qualify-dr005` mint (sandboxed beside a temp copy of its source
    record), `corner-run.py`, and `mc_common.render_mc_footer()`.
  * No record writer under `sim/` outside this test directory carries the
    sentence inline any more: it lives in `sim_common.py` alone.
"""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SIM_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SIM_DIR / "bin"))
sys.path.insert(0, str(SIM_DIR.parent / "scripts" / "ci"))

import mc_common  # noqa: E402
import sim_common  # noqa: E402
from script_module import load_script_module  # noqa: E402

cr = sim_common.load_corner_run()

NOTICE_PREFIX = "Written by `"

#: Everything after the runner path. A literal on purpose: it is what 150+
#: committed records close with, so a drift in the helper's wording trips
#: here instead of in the next minted record.
NOTICE_TAIL = (
    "`. Append-only: never edit this file — "
    "a correction is a new record with a `Supersedes` field (see "
    "`sim/README.md`)."
)

#: The four committed records (relative to `sim/`) that close with `--` where
#: the canonical sentence has an em dash.  Keyed to the records, not the
#: writers: every record minted after this change, from any writer, must carry
#: the canonical footer.
LEGACY_DOUBLE_DASH_RECORDS = {
    "monte-carlo-untrimmed/records/20260817-121131-d7d85b6-dr005-qualification.md",
    "psrr-injector-candidates/records/20261002-200944-fe334b1.md",
    "psrr-injector-candidates/records/20261113-052755-9402fb82.md",
    "trim-lsb-chained/records/20261008-163545-ffa415c-dr005-qualification.md",
}


def expected_footer(record_rel: str, runner: str) -> str:
    """The footer a committed record must carry: canonical unless grandfathered."""
    notice = sim_common.append_only_notice(runner)
    if record_rel in LEGACY_DOUBLE_DASH_RECORDS:
        return notice.replace("file — a", "file -- a")
    return notice


#: One committed record per writer that renders from its record JSON alone:
#: (slug, script, render entry point, record stem).
JSON_RENDERABLE = (
    ("res-array-resize", "run_res_array_resize.py", "render_record", "20260805-204809-2c83c7a"),
    (
        "res-array-head-resistance",
        "run_res_array_head_resistance.py",
        "render_record",
        "20260805-113409-6caa9f8",
    ),
    ("trim-range-monotonicity", "run_trim_sweep.py", "render_record", "20260803-170704-b976d0f"),
    ("trim-lsb-chained", "run_trim_lsb_chained.py", "render_record", "20261112-224417-24a14a1"),
    (
        "monte-carlo-untrimmed",
        "qualify_dr005.py",
        "render_md",
        "20260817-121131-d7d85b6-dr005-qualification",
    ),
)

RUNNERS = {
    slug: load_script_module(SIM_DIR / slug / script, f"{Path(script).stem}_append_only_notice")
    for slug, script, _render, _stem in JSON_RENDERABLE
}

INJECTOR = load_script_module(
    SIM_DIR / "psrr-injector-candidates" / "run_psrr_injector_candidates.py",
    "psrr_candidates_append_only_notice",
)
#: A committed four-variant x 45-corner record of that bench.
INJECTOR_RECORD = SIM_DIR / "psrr-injector-candidates" / "records" / "20261113-052755-9402fb82.json"
INJECTOR_RUNNER = "sim/psrr-injector-candidates/run_psrr_injector_candidates.py"

#: The source measurement record the committed `--qualify-dr005` record was
#: minted from; the mint writes beside its source and refuses to overwrite.
DR005_SOURCE = SIM_DIR / "trim-lsb-chained" / "records" / "20261008-163545-ffa415c.json"
DR005_RUNNER = "sim/trim-lsb-chained/run_trim_lsb_chained.py --qualify-dr005"

PDK_SMOKE_RECORD = SIM_DIR / "pdk-smoke" / "records" / "20260924-052258-95b5717.json"


def notice_lines(md: str) -> list[str]:
    """Every `Written by ...` line of a rendered or committed record."""
    return [ln for ln in md.splitlines() if ln.startswith(NOTICE_PREFIX)]


def runner_path_of(line: str) -> str:
    """The path a `Written by `<path>`.` line names."""
    return line[len(NOTICE_PREFIX) :].split("`", 1)[0]


class AppendOnlyNoticeTests(unittest.TestCase):
    """The helper itself."""

    def test_exact_sentence(self) -> None:
        self.assertEqual(
            sim_common.append_only_notice("sim/x/run.py"),
            f"{NOTICE_PREFIX}sim/x/run.py{NOTICE_TAIL}",
        )

    def test_runner_path_passes_through_verbatim(self) -> None:
        for path in (
            "sim/bin/corner-run.py",
            "sim/res-array-resize/run_res_array_resize.py",
            DR005_RUNNER,
            "sim/psrr-injector-candidates/run_psrr_injector_candidates.py",
        ):
            with self.subTest(runner=path):
                self.assertEqual(
                    sim_common.append_only_notice(path),
                    f"{NOTICE_PREFIX}{path}{NOTICE_TAIL}",
                )


class CommittedEvidenceTests(unittest.TestCase):
    """Committed records are what the old inline copies actually emitted."""

    def _check_corpus(self, sim_dir: Path) -> tuple[int, set[str], list[str]]:
        seen = 0
        legacy_seen: set[str] = set()
        problems: list[str] = []
        for md in sorted(sim_dir.glob("*/records/*.md")):
            text = md.read_text()
            lines = notice_lines(text)
            if not lines:
                continue  # e.g. a `-klt-yield` record minted by another harness
            rel = md.relative_to(sim_dir).as_posix()
            if rel in LEGACY_DOUBLE_DASH_RECORDS:
                legacy_seen.add(rel)
            if len(lines) != 1:
                problems.append(f"{rel}: expected 1 notice line, got {len(lines)}")
            else:
                path = runner_path_of(lines[0])
                want = expected_footer(rel, path)
                if lines[0] != want:
                    problems.append(f"{rel}: footer {lines[0]!r} != {want!r}")
                last = [ln for ln in text.splitlines() if ln.strip()][-1]
                if lines[0] != last:
                    problems.append(f"{rel}: notice is not the last non-empty line")
            seen += 1
        return seen, legacy_seen, problems

    def test_every_committed_record_closes_with_the_sentence_for_its_runner(self) -> None:
        seen, legacy_seen, problems = self._check_corpus(SIM_DIR)
        self.assertEqual(problems, [])
        self.assertGreaterEqual(seen, 150)
        self.assertEqual(legacy_seen, LEGACY_DOUBLE_DASH_RECORDS)

    def test_new_record_from_a_legacy_writer_needs_the_canonical_footer(self) -> None:
        # Both generations coexist in a corpus: grandfathered `--` records pass
        # alongside a freshly rendered em-dash record from the same writer, while
        # a new record using `--` is rejected.
        baseline, _, base_problems = self._check_corpus(SIM_DIR)
        self.assertEqual(base_problems, [])
        src_json = (
            SIM_DIR
            / "monte-carlo-untrimmed"
            / "records"
            / "20260817-121131-d7d85b6-dr005-qualification.json"
        )
        rendered_md = RUNNERS["monte-carlo-untrimmed"].render_md(json.loads(src_json.read_text()))
        with tempfile.TemporaryDirectory() as td:
            sandbox = Path(td).resolve()
            for bench in sorted(SIM_DIR.iterdir()):
                rec_dir = bench / "records"
                if not rec_dir.is_dir():
                    continue
                if bench.name == "monte-carlo-untrimmed":
                    shutil.copytree(rec_dir, sandbox / bench.name / "records")
                else:
                    (sandbox / bench.name).mkdir()
                    (sandbox / bench.name / "records").symlink_to(rec_dir)
            new_rel = "monte-carlo-untrimmed/records/29990101-000000-new-dr005-qualification.md"
            new_md = sandbox / new_rel
            new_md.write_text(rendered_md)
            seen, legacy_seen, problems = self._check_corpus(sandbox)
            self.assertEqual(problems, [])
            self.assertEqual(seen, baseline + 1)
            self.assertEqual(legacy_seen, LEGACY_DOUBLE_DASH_RECORDS)

            new_md.write_text(rendered_md.replace("file — a", "file -- a"))
            _, _, bad_problems = self._check_corpus(sandbox)
            self.assertEqual(len(bad_problems), 1)
            self.assertTrue(bad_problems[0].startswith(f"{new_rel}:"))


class WriterDelegationTests(unittest.TestCase):
    """Each former private copy now calls the helper."""

    def assert_notice(self, md: str, runner: str) -> None:
        (line,) = notice_lines(md)
        self.assertEqual(line, f"{NOTICE_PREFIX}{runner}{NOTICE_TAIL}")

    def test_json_renderable_writers(self) -> None:
        for slug, _script, render, stem in JSON_RENDERABLE:
            with self.subTest(writer=slug):
                rec_dir = SIM_DIR / slug / "records"
                rec = json.loads((rec_dir / f"{stem}.json").read_text())
                rendered = getattr(RUNNERS[slug], render)(rec)
                committed = notice_lines((rec_dir / f"{stem}.md").read_text())[0]
                self.assert_notice(rendered, runner_path_of(committed))

    def test_psrr_injector_candidates_renderer(self) -> None:
        # `render_record()` reads the in-memory `_results` / `_points` the
        # runner passes and the JSON does not hold; rebuild them from the
        # committed `points` list.
        src = json.loads(INJECTOR_RECORD.read_text())
        src["_results"] = {(p["variant"], p["corner_id"]): p for p in src.pop("points")}
        src["_points"] = INJECTOR.matrix()
        self.assert_notice(INJECTOR.render_record(src), INJECTOR_RUNNER)

    def test_trim_lsb_chained_dr005_mint(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            sandbox = Path(td).resolve()
            src_json = sandbox / DR005_SOURCE.name
            shutil.copy(DR005_SOURCE, src_json)
            shutil.copy(DR005_SOURCE.with_suffix(".md"), src_json.with_suffix(".md"))
            # The mint resolves its provenance links against the module's
            # REPO_ROOT; point that at the sandbox so nothing lands in the repo.
            with mock.patch.object(RUNNERS["trim-lsb-chained"], "REPO_ROOT", sandbox):
                out_md, _out_json = RUNNERS["trim-lsb-chained"].mint_dr005_record(
                    src_json, author="agent@example.com"
                )
            self.assert_notice(out_md.read_text(), DR005_RUNNER)

    def test_corner_run_record(self) -> None:
        rec = json.loads(PDK_SMOKE_RECORD.read_text())
        self.assert_notice(cr.render_record(rec), "sim/bin/corner-run.py")

    def test_mc_footer(self) -> None:
        rec = {
            "links": {},
            "timestamp": "2026-11-28T00:00:00Z",
            "author": "agent@example.com",
            "supersedes": None,
        }
        lines = mc_common.render_mc_footer(rec, runner_path="sim/x/run.py")
        self.assertEqual(lines[-2], sim_common.append_only_notice("sim/x/run.py"))


class NoPrivateCopiesTest(unittest.TestCase):
    def test_no_writer_under_sim_carries_the_sentence_inline(self) -> None:
        # `sim/tests/` is excluded: there the literal is the golden value.
        inline = sorted(
            str(p.relative_to(SIM_DIR))
            for p in SIM_DIR.rglob("*.py")
            if "tests" not in p.relative_to(SIM_DIR).parts
            and "Append-only: never" in p.read_text(encoding="utf-8")
        )
        self.assertEqual(
            inline,
            ["bin/sim_common.py"],
            "private copy of the append-only sentence; call "
            "sim_common.append_only_notice() instead",
        )


if __name__ == "__main__":
    unittest.main()
