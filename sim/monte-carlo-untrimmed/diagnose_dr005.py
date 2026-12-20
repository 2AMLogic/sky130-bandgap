#!/usr/bin/env python3
"""Derived DR-005 row-1c failure diagnosis from committed evidence (issue #956).

`qualify_dr005.py` grades the literal DR-005 Output-reference row (mean +/- 3
sample sigma inside [1.176, 1.224] V) from a campaign's converged draws and
records FAIL at every temperature. This script asks *why* it fails and *what
correction would close it*, from committed evidence only -- no new simulation
-- and mints an append-only diagnosis record beside the qualification it
explains. It changes no verdict: the qualification's convention (sample sigma,
N >= 300 converged, inclusive limits) is reused verbatim through
``qualify_dr005.qualify()``, and the baseline it derives must equal the
committed qualification's own rows.

What it establishes, each from a cited, hash-pinned source
----------------------------------------------------------
* window demand -- the cold-to-hot excursion of the mean plus the 3-sigma
  spread at the two binding temperatures, against the 48 mV window. The excess
  equals the sum of the binding excesses the qualification reports, when the
  mean's extremes are the binding temperatures;
* mean versus temperature -- each Monte Carlo mean against the deterministic
  nominal of the corner-matrix record (report row 1a) at the same point, with
  the shift's standard error;
* spread by contributor -- the offset-budget record's per-family terms, their
  variance shares, and whether the 3-sigma spread alone fits a centred window;
* the censored cold set -- its shape (skew, kurtosis, robust sigmas) and the
  uncensored sibling deck's statistics at the same point;
* the correction frontier -- the largest spread scale that fits the window at
  the three qualification temperatures once the nominal is re-centred.

Statistical convention (stated in every record it mints)
--------------------------------------------------------
* the baseline is ``qualify_dr005``'s: sample sigma (n-1) of the converged
  draws, 3-sigma bounds mean +/- 3 sigma, inclusive limits;
* a mean shift is called significant at |z| >= 3, z = shift / (sigma / sqrt(n));
* robust sigmas are the IQR / 1.349 and 1.4826 x MAD estimates: they agree with
  the sample sigma on a normal set and fall below it when a tail carries the
  variance; a trimmed sigma drops that fraction of draws from each end;
* the frontier scales every temperature's sigma by one factor and shifts every
  mean by one offset -- a nominal re-centring, not a per-part trim. It assumes
  the spread is unchanged by a mean correction. Where endpoint voltages are
  unavailable, it evaluates an explicit scenario pairing the sweep maximum
  with the cold sigma and the minimum with the hot sigma;
* nothing here is measured conformance: ``tt_mm`` is local mismatch at the
  nominal process point, joint process x mismatch coverage is unavailable, and
  a corrected design needs its own authorized qualification campaign.

Usage
-----
    sim/monte-carlo-untrimmed/diagnose_dr005.py <campaign_record_id>
        [--budget-record ID] [--corner-record ID] [--tc-candidate PATH ...]
        [--author WHO] [--diagnosis-id ID] [--supersedes ID] [--source-revision REV]

Writes ``records/<diagnosis_id>.{json,md}``, with a default ID of
``<campaign_record_id>-dr005-diagnosis``. Stdlib + the sibling ``klt_yield_common`` resolvers,
``qualify_dr005``, ``scripts/ci/content_hash`` and ``sim/bin/sim_common`` only.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import statistics
import subprocess
import sys
from datetime import datetime, timezone
from itertools import combinations
from pathlib import Path

HERE = Path(__file__).resolve().parent
SIM_DIR = HERE.parent
REPO_ROOT = SIM_DIR.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(SIM_DIR / "bin"))
sys.path.insert(0, str(REPO_ROOT / "scripts" / "ci"))
from klt_yield_common import OPERATING_VOUT_V, TEMPS_C, measurement_name  # noqa: E402
from content_hash import sha256_bytes  # noqa: E402
from qualify_dr005 import SIGMAS, qualify  # noqa: E402
from sim_common import RATIFIED_VREF_WINDOW_V, append_only_notice  # noqa: E402

SUFFIX = "dr005-diagnosis"
SIGNIFICANT_Z = 3.0
TAIL_SIGMAS = 2.5
TC_ROW_LIMIT_PPM = 50.0
TC_SPAN_C = 165.0
CURVE_PROCESS = "tt"
CURVE_SUPPLY_V = 3.3
CURVE_OUTER_TEMP_C = 27.0
STOCK_CURVE = "stock, deterministic (row 1a)"
CAMPAIGN_CURVE = "campaign means"
EXTREMA_SCENARIO = "assumed endpoint pairing"

BUDGET_RECORDS = SIM_DIR / "error-amp-offset-mc" / "records"
CORNER_RECORDS = SIM_DIR / "output-voltage-tc" / "records"
TC_RECORDS = SIM_DIR / "tc-curvature-candidates" / "records"
DEFAULT_BUDGET_RECORD = "20261113-140022-64c42cad"
DEFAULT_CORNER_RECORD = "20261112-072452-f9871d93"
UNIT_PAIR_RECORD = TC_RECORDS / "20261219-223436-efe6d058-unit-pair-output-voltage-tc.json"
DEFAULT_TC_RECORDS = (
    TC_RECORDS / "20261219-223436-efe6d058-hot-pnp-output-voltage-tc.json",
    UNIT_PAIR_RECORD,
    TC_RECORDS / "20261219-223436-efe6d058-mixed-r1-output-voltage-tc.json",
)
TC_DECISION = REPO_ROOT / "spec" / "decision-records" / (
    "DR-026-tc-correction-screen-three-candidates-none-clears-row-3a-as-measured.md"
)
# DR-026's local replay documents the unit-pair endpoints for this specific record.
UNIT_PAIR_ENDPOINTS_RE = re.compile(
    r"at `tt`, 3\.30 V, VREF starts at ([\d.]+) V\s+at −40 °C, "
    r"peaks at [\d.]+ V at −7 °C and ends at ([\d.]+) V at 125 °C"
)
AMP_OFFSET_GROUPS = {
    "input_pair": ("XMP1", "XMP2"),
    "nmos_load_mirror": ("XMN1", "XMN2", "XMN3", "XMN4"),
    "pmos_mirror": ("XMP3", "XMP4"),
}

NODESET_RE = re.compile(r"^\.nodeset\s+v\(vref\)=([\d.]+)\s+v\(gdrv\)=([\d.]+)", re.M)
DEVICE_RE = re.compile(r"^(X\w+)\s+.*?\bL=([\d.]+)\s+W=([\d.]+)\s.*\bmult='(\w+)'")
PARAM_RE = re.compile(r"^\.param\s+(\w+)=(\d+(?:\.\d+)?)", re.M)


# --------------------------------------------------------------------------
# statistics
# --------------------------------------------------------------------------
def _mv(v: float) -> float:
    return v * 1e3


def box_tc_ppm(span_mv: float, vref_27_v: float) -> float:
    """Box-method TC of a span, normalised as the corner bench normalises it."""
    return span_mv * 1e3 / (vref_27_v * TC_SPAN_C)


def trimmed_stdev(samples: list[float], fraction: float) -> float:
    """Sample sigma after dropping ``fraction`` of the draws from each end."""
    xs = sorted(samples)
    k = int(len(xs) * fraction)
    core = xs[k:len(xs) - k] if k else xs
    return statistics.stdev(core) if len(core) > 1 else 0.0


def shape_stats(samples: list[float]) -> dict:
    """Distribution shape of one temperature's converged draws."""
    n = len(samples)
    mean = statistics.fmean(samples)
    sigma = statistics.stdev(samples)
    q25, median, q75 = statistics.quantiles(samples, n=4, method="inclusive")
    mad = statistics.median(abs(x - median) for x in samples)
    m3 = math.fsum((x - mean) ** 3 for x in samples) / n
    m4 = math.fsum((x - mean) ** 4 for x in samples) / n
    tail = TAIL_SIGMAS * sigma
    p_tail = 0.5 * math.erfc(TAIL_SIGMAS / math.sqrt(2.0))
    return {
        "n": n,
        "mean_v": mean,
        "sigma_v": sigma,
        "skew": round(m3 / sigma ** 3, 12),
        "excess_kurtosis": round(m4 / sigma ** 4 - 3.0, 12),
        "sigma_iqr_v": (q75 - q25) / 1.349,
        "sigma_mad_v": 1.4826 * mad,
        "sigma_trimmed_1pct_v": trimmed_stdev(samples, 0.01),
        "sigma_trimmed_2pct_v": trimmed_stdev(samples, 0.02),
        "n_below_2p5sd": sum(1 for x in samples if x < mean - tail),
        "n_above_2p5sd": sum(1 for x in samples if x > mean + tail),
        "normal_expect_per_tail_2p5sd": n * p_tail,
    }


def _offsets(means: dict[float, float], sigmas: dict[float, float], window: tuple[float, float],
             sigma_scale: float) -> tuple[dict[float, float], dict[float, float]]:
    """Per temperature, the nominal shift that just touches the lower and the upper limit."""
    lower = {t: window[0] + SIGMAS * sigmas[t] * sigma_scale - means[t] for t in means}
    upper = {t: window[1] - SIGMAS * sigmas[t] * sigma_scale - means[t] for t in means}
    return lower, upper


def binding_temperatures(means: dict[float, float], sigmas: dict[float, float],
                         window: tuple[float, float], sigma_scale: float = 1.0) -> tuple[float, float]:
    """``(t_low, t_high)``: the temperatures that leave the least room to the lower and the upper limit."""
    lower, upper = _offsets(means, sigmas, window, sigma_scale)
    t_low = max(means, key=lambda t: (lower[t], -t))
    t_high = min(means, key=lambda t: (upper[t], t))
    return t_low, t_high


def centring_interval(means: dict[float, float], sigmas: dict[float, float],
                      window: tuple[float, float], sigma_scale: float = 1.0) -> tuple[float, float] | None:
    """Every nominal shift that keeps mean +/- 3 sigma inside the window, or ``None``."""
    lower, upper = _offsets(means, sigmas, window, sigma_scale)
    a, b = max(lower.values()), min(upper.values())
    return None if a > b else (a, b)


def window_demand(means: dict[float, float], sigmas: dict[float, float],
                  window: tuple[float, float]) -> dict:
    """How much of the window the mean excursion and the 3-sigma pair demand."""
    t_low, t_high = binding_temperatures(means, sigmas, window)
    span = _mv(means[t_high] - means[t_low])
    pair = _mv(SIGMAS * (sigmas[t_low] + sigmas[t_high]))
    width = _mv(window[1] - window[0])
    demand = span + pair
    return {
        "window_width_mv": width,
        "t_low_c": t_low,
        "t_high_c": t_high,
        "mean_span_mv": span,
        "three_sigma_low_mv": _mv(SIGMAS * sigmas[t_low]),
        "three_sigma_high_mv": _mv(SIGMAS * sigmas[t_high]),
        "spread_pair_mv": pair,
        "demand_mv": demand,
        "excess_mv": demand - width,
        "excursion_share": span / demand,
        "spread_share": pair / demand,
        "extremes_are_mean_min_max": (
            t_low == min(means, key=means.get) and t_high == max(means, key=means.get)
        ),
    }


def sigma_scale_frontier(means: dict[float, float], sigmas: dict[float, float],
                         window: tuple[float, float]) -> dict:
    """The largest common factor on sigma that still fits once the nominal is re-centred."""
    t_low, t_high = binding_temperatures(means, sigmas, window)
    lower, upper = _offsets(means, sigmas, window, 1.0)
    at_one = centring_interval(means, sigmas, window, 1.0)
    out = {
        "mean_range_mv": _mv(max(means.values()) - min(means.values())),
        "binding_mean_difference_mv": _mv(means[t_high] - means[t_low]),
        "fits_at_current_spread": at_one is not None,
        "recentre_interval_v": list(at_one) if at_one is not None else None,
        "excess_at_current_spread_mv": max(0.0, _mv(max(lower.values()) - min(upper.values()))),
    }
    if centring_interval(means, sigmas, window, 0.0) is None:
        out.update(feasible=False, sigma_scale_max=None, all_contributors_area_factor=None, recentre_v=None)
        return out
    s_lo, s_hi = 0.0, 1.0
    while centring_interval(means, sigmas, window, s_hi) is not None:
        s_lo = s_hi
        s_hi *= 2.0
        if s_hi > 1e9:
            break
    for _ in range(200):
        mid = 0.5 * (s_lo + s_hi)
        if centring_interval(means, sigmas, window, mid) is None:
            s_hi = mid
        else:
            s_lo = mid
    a, b = centring_interval(means, sigmas, window, s_lo)
    out.update(
        feasible=True,
        sigma_scale_max=s_lo,
        all_contributors_area_factor=1.0 / s_lo ** 2 if s_lo > 0 else None,
        recentre_v=0.5 * (a + b),
    )
    return out


def mean_shift(mean_v: float, sigma_v: float, n: int, nominal_v: float) -> dict:
    """A Monte Carlo mean against the deterministic nominal, in standard errors."""
    se = sigma_v / math.sqrt(n)
    z = (mean_v - nominal_v) / se
    return {
        "nominal_v": nominal_v,
        "delta_mv": _mv(mean_v - nominal_v),
        "se_mv": _mv(se),
        "z": z,
        "significant": abs(z) >= SIGNIFICANT_Z,
    }


# --------------------------------------------------------------------------
# sources
# --------------------------------------------------------------------------
def contributor_rows(budget_points: dict[float, dict]) -> list[dict]:
    """Per temperature, the offset budget's output-referred terms and variance shares."""
    half = 0.5 * _mv(RATIFIED_VREF_WINDOW_V[1] - RATIFIED_VREF_WINDOW_V[0])
    rows = []
    for t in TEMPS_C:
        point = budget_points[t]
        terms = point["budget"]["terms_v"]
        rss = point["budget"]["predicted_sigma_vout_v"]
        measured = point["budget"]["measured_sigma_vout_v"]
        vout = point["stats"]["vout"]
        three = SIGMAS * measured
        rows.append({
            "temperature_c": t,
            "terms_mv": {k: _mv(v) for k, v in terms.items()},
            "rss_mv": _mv(rss),
            "measured_sigma_mv": _mv(measured),
            "closure_ratio": measured / rss,
            "variance_share": {k: (v / rss) ** 2 for k, v in terms.items()},
            "three_sigma_v": three,
            "half_window_mv": half,
            "centred_margin_mv": half - _mv(three),
            "fits_centred": _mv(three) <= half,
            "mean_vout_v": vout["mean"],
            "sigma_vout_v": vout["sigma"],
            "n": vout["n"],
            "excluded": point["excluded_samples"],
        })
    return rows


def _measurements(corner: dict) -> dict[str, float]:
    return {m["name"]: m["value"] for m in corner["measurements"]}


def corner_curve(record: dict, process: str = CURVE_PROCESS, supply: float = CURVE_SUPPLY_V,
                 outer_temp: float = CURVE_OUTER_TEMP_C) -> dict | None:
    """One (process, supply) point's sweep summary: the outer-temperature entry at ``outer_temp``."""
    for corner in record["corners"]:
        if (corner["process"] == process and float(corner["supply_v"]) == float(supply)
                and float(corner["temperature_c"]) == float(outer_temp)):
            m = _measurements(corner)
            values = (m["vref_27"], m["vref_min"], m["vref_max"])
            return {
                "process": process,
                "supply_v": supply,
                "vref_27_v": m["vref_27"],
                "min_v": m["vref_min"],
                "max_v": m["vref_max"],
                "tc_ppm": m["tc_ppm"],
                "on_branch": all(OPERATING_VOUT_V[0] <= v <= OPERATING_VOUT_V[1] for v in values),
            }
    return None


def candidate_coverage(record: dict) -> dict:
    """How many of a TC-candidate record's corners stay on the operating point and clear the TC row."""
    on_branch, tc_clear, points = [], [], {}
    for corner in record["corners"]:
        m = _measurements(corner)
        ok = all(OPERATING_VOUT_V[0] <= m[k] <= OPERATING_VOUT_V[1]
                 for k in ("vref_27", "vref_min", "vref_max"))
        on_branch.append(ok)
        tc_clear.append(ok and m["tc_ppm"] < TC_ROW_LIMIT_PPM)
        points.setdefault((corner["process"], float(corner["supply_v"])), []).append(ok)
    return {
        "n_corners": len(on_branch),
        "on_branch_n": sum(on_branch),
        "tc_clear_n": sum(tc_clear),
        "n_points": len(points),
        "on_branch_points": sum(1 for flags in points.values() if all(flags)),
        "tc_limit_ppm": TC_ROW_LIMIT_PPM,
    }


def read_nodeset(text: str) -> dict | None:
    """The testbench's ``.nodeset`` seeds for ``vref`` and ``gdrv``, or ``None``."""
    m = NODESET_RE.search(text)
    return {"vref_v": float(m.group(1)), "gdrv_v": float(m.group(2))} if m else None


def amp_offset_area_um2(text: str) -> dict:
    """Drawn gate area of the amplifier's offset-contributing devices, from its netlist."""
    text = re.sub(r"\n\+", " ", text)
    params = {k: float(v) for k, v in PARAM_RE.findall(text)}
    devices = {}
    for line in text.splitlines():
        m = DEVICE_RE.match(line)
        if m:
            devices[m.group(1)] = (float(m.group(2)), float(m.group(3)), params.get(m.group(4), 1.0))
    out = {"per_device_um2": {}, "per_group_um2": {}, "total_um2": 0.0}
    for group, names in AMP_OFFSET_GROUPS.items():
        total = 0.0
        for name in names:
            length, width, mult = devices[name]
            out["per_device_um2"][name] = length * width * mult
            total += length * width * mult
        out["per_group_um2"][group] = total
        out["total_um2"] += total
    return out


def _rel(p: Path) -> str:
    return str(p.resolve().relative_to(REPO_ROOT))


def _git_bytes(revision: str, path: str) -> bytes:
    result = subprocess.run(["git", "cat-file", "blob", f"{revision}:{path}"],
                            cwd=REPO_ROOT, capture_output=True)
    if result.returncode:
        raise SystemExit(f"error: cannot read committed source {path} at {revision}")
    return result.stdout


def _cite(path: Path, revision: str, *, snapshot: bool = False) -> dict:
    name = _rel(path)
    data = _git_bytes(revision, name)
    item = {"path": name, "sha256": sha256_bytes(data)}
    if snapshot:
        item["snapshot_text"] = data.decode("utf-8")
    return item


def cited_bytes(item: dict, revision: str | None = None) -> bytes:
    """Read exactly the cited bytes, including pre-snapshot records with a Git revision."""
    if "snapshot_text" in item:
        data = item["snapshot_text"].encode("utf-8")
    else:
        path = REPO_ROOT / item["path"]
        if path.is_file():
            data = path.read_bytes()
            if sha256_bytes(data) == item["sha256"]:
                return data
        if revision is None:
            raise SystemExit(f"error: cannot reproduce cited SHA-256 for {item['path']}")
        data = _git_bytes(revision, item["path"])
    if sha256_bytes(data) != item["sha256"]:
        raise SystemExit(f"error: cannot reproduce cited SHA-256 for {item['path']}")
    return data


def campaign_sources(campaign_id: str, revision: str) -> dict:
    records = HERE / "records"
    qualification = _cite(records / f"{campaign_id}-dr005-qualification.json", revision)
    evidence = json.loads(cited_bytes(qualification, revision))["source"]
    cited_input = evidence.get("klt_yield_input")
    if not cited_input:
        raise SystemExit(f"error: qualification {campaign_id} cites no `klt yield` sample set")
    return {
        "campaign_record": _cite(records / f"{campaign_id}.json", revision),
        "qualification_record": qualification,
        "klt_yield_input": cited_input,
    }


def run_snapshot_path(record: dict) -> str:
    """Locate the saved simulation deck named in a measured record."""
    path = record.get("links", {}).get("netlist_snapshot")
    if not path:
        raise SystemExit(f"error: {record['record_id']} has no saved netlist snapshot")
    return path


def gather(campaign_id: str, budget_id: str, corner_id: str, tc_records: tuple[Path, ...],
           revision: str = "HEAD") -> dict:
    """Pin the measured records, their saved simulation decks and DR-026."""
    source = campaign_sources(campaign_id, revision)
    source["budget_record"] = _cite(BUDGET_RECORDS / f"{budget_id}.json", revision)
    run_records = {"campaign_deck": source["campaign_record"], "sibling_deck": source["budget_record"]}
    return {
        **source,
        "corner_record": _cite(CORNER_RECORDS / f"{corner_id}.json", revision),
        "tc_candidate_records": [_cite(p, revision) for p in tc_records],
        "tc_decision_record": _cite(TC_DECISION, revision, snapshot=True),
        "run_netlist_snapshots": {
            k: _cite(REPO_ROOT / run_snapshot_path(json.loads(cited_bytes(item, revision))), revision)
            for k, item in run_records.items()
        },
    }


def load_sources(source: dict, revision: str | None = None) -> dict:
    """Verify each citation before passing its contents to the analysis."""
    def load(item: dict) -> dict:
        return json.loads(cited_bytes(item, revision))

    campaign = load(source["campaign_record"])
    budget = load(source["budget_record"])
    if "run_netlist_snapshots" in source:
        decks = {}
        for key, record in (("campaign_deck", campaign), ("sibling_deck", budget)):
            item = source["run_netlist_snapshots"][key]
            if item["path"] != run_snapshot_path(record):
                raise SystemExit(f"error: cited deck does not match {record['record_id']}'s netlist snapshot")
            decks[key] = cited_bytes(item, revision).decode("utf-8")
        amp = re.search(r"^\.subckt error_amp\b.*?^\.ends\b", decks["campaign_deck"], re.M | re.S)
        if amp is None:
            raise SystemExit("error: campaign netlist snapshot has no error_amp subcircuit")
        amp_text = amp.group()
    else:
        # Reproduce earlier append-only diagnoses using the sources they cited.
        decks = {k: cited_bytes(v, revision).decode("utf-8") for k, v in source["nodeset_testbenches"].items()}
        amp_text = cited_bytes(source["amplifier_netlist"], revision).decode("utf-8")
    nodesets = {k: read_nodeset(deck) for k, deck in decks.items()}
    for key, nodeset in nodesets.items():
        if nodeset is None:
            raise SystemExit(f"error: {key} does not record the expected vref/gdrv nodeset")
    points = {float(pt["temperature_c"]): pt for pt in campaign["points"]
              if pt.get("config") == "all" and pt.get("role") == "mismatch"
              and "seed_b" not in pt["corner_id"]}
    by_name = {measurement_name(t): t for t in TEMPS_C}
    samples = {}
    for m in load(source["klt_yield_input"])["measurements"]:
        t = by_name[m["name"]]
        censored = m.get("censored", points[t].get("excluded_samples"))
        if censored is None:
            raise SystemExit(f"error: no censored or excluded sample count for {t:g} C")
        samples[t] = {"samples": m["samples"], "censored": censored}
    endpoints = UNIT_PAIR_ENDPOINTS_RE.search(cited_bytes(source["tc_decision_record"], revision).decode("utf-8"))
    if endpoints is None:
        raise SystemExit("error: DR-026 no longer gives the expected unit-pair endpoints")
    unit_pair_endpoints = tuple(map(float, endpoints.groups()))
    return {
        "campaign": campaign,
        "requested_n": {t: pt["requested_samples"] for t, pt in points.items()},
        "samples": samples,
        "qualification": load(source["qualification_record"]),
        "budget": budget,
        "corner": load(source["corner_record"]),
        "candidates": [
            {"variant": rec.get("variant") or Path(item["path"]).name, "record": rec,
             "endpoints_v": unit_pair_endpoints if item["path"] == _rel(UNIT_PAIR_RECORD) else None}
            for item, rec in ((item, load(item)) for item in source["tc_candidate_records"])
        ],
        "nodesets": nodesets,
        "amp_area": amp_offset_area_um2(amp_text),
    }


# --------------------------------------------------------------------------
# the diagnosis
# --------------------------------------------------------------------------
def _assumed_endpoint_means(curve: dict) -> dict[float, float]:
    return {-40.0: curve["max_v"], 27.0: curve["vref_27_v"], 125.0: curve["min_v"]}


def _curve_row(name: str, means: dict[float, float], tc_ppm: float, sigmas: dict[float, float],
               *, voltage_basis: str, sweep_span_mv: float | None = None) -> dict:
    row = {"curve": name, "means_v": means, "box_tc_ppm": tc_ppm, "voltage_basis": voltage_basis,
           "sweep_span_mv": sweep_span_mv}
    row.update(sigma_scale_frontier(means, sigmas, RATIFIED_VREF_WINDOW_V))
    return row


def comparison_pdk(data: dict) -> dict:
    """Require an identified, shared installed PDK for the quantitative comparisons."""
    def installed(record: dict) -> tuple[str, str]:
        pdk = record.get("pdk") or {}
        variant, commit = pdk.get("variant"), pdk.get("installed_commit")
        if not variant or not re.fullmatch(r"[0-9a-f]{40}", commit or ""):
            raise SystemExit(f"error: unknown installed PDK for {record['record_id']}")
        return variant, commit

    campaign = data["campaign"]
    expected = installed(campaign)
    comparisons = [data["budget"], data["corner"], *(c["record"] for c in data["candidates"])]
    for record in comparisons:
        actual = installed(record)
        if actual != expected:
            raise SystemExit(f"error: PDK mismatch: {record['record_id']} uses {' '.join(actual)}, "
                             f"campaign {campaign['record_id']} uses {' '.join(expected)}")
    return {"variant": expected[0], "installed_commit": expected[1]}


def analyse(data: dict) -> dict:
    window = RATIFIED_VREF_WINDOW_V
    pdk = comparison_pdk(data)
    committed = data["qualification"]["qualification"]
    samples = data["samples"]
    requested = data["requested_n"]
    per_temp = [{"temperature_c": t, "requested_n": requested.get(t), "samples": samples[t]["samples"]}
                for t in TEMPS_C]
    graded = qualify(per_temp)
    rows = graded["temperatures"]
    by_t = {r["temperature_c"]: r for r in rows}
    means = {t: by_t[t]["mean_v"] for t in TEMPS_C}
    sigmas = {t: by_t[t]["sigma_v"] for t in TEMPS_C}
    demand = window_demand(means, sigmas, window)
    committed_by_t = {r["temperature_c"]: r for r in committed["temperatures"]}
    reported = -(committed_by_t[demand["t_high_c"]]["margin_upper_mv"]
                 + committed_by_t[demand["t_low_c"]]["margin_lower_mv"])

    half = demand["window_width_mv"] / 2.0
    counterfactuals = {
        "centred_spread_margin_mv": [half - _mv(SIGMAS * sigmas[t]) for t in TEMPS_C],
        "zero_spread_margin_mv": [min(_mv(means[t] - window[0]), _mv(window[1] - means[t])) for t in TEMPS_C],
    }
    counterfactuals["centred_fits"] = all(m >= 0 for m in counterfactuals["centred_spread_margin_mv"])
    counterfactuals["zero_spread_fits"] = all(m >= 0 for m in counterfactuals["zero_spread_margin_mv"])

    stock = corner_curve(data["corner"])
    if stock is None:
        raise SystemExit("error: the corner record has no tt / 3.30 V point")
    nominal = _assumed_endpoint_means(stock)
    budget_points = {float(p["temperature_c"]): p for p in data["budget"]["points"]
                     if p.get("role") == "mismatch" and p.get("section") == "tt_mm"}
    contributors = contributor_rows(budget_points)

    mean_vs_t = []
    for t in TEMPS_C:
        r = by_t[t]
        sibling = budget_points[t]["stats"]["vout"]
        mean_vs_t.append({
            "temperature_c": t,
            "campaign_mean_v": r["mean_v"],
            "campaign_n": r["converged_n"],
            "campaign_shift": mean_shift(r["mean_v"], r["sigma_v"], r["converged_n"], nominal[t]),
            "sibling_mean_v": sibling["mean"],
            "sibling_sigma_v": sibling["sigma"],
            "sibling_n": sibling["n"],
            "sibling_excluded": budget_points[t]["excluded_samples"],
            "sibling_shift": mean_shift(sibling["mean"], sibling["sigma"], sibling["n"], nominal[t]),
        })

    shapes = []
    for t in TEMPS_C:
        n = len(samples[t]["samples"])
        censored = samples[t]["censored"]
        shape = shape_stats(samples[t]["samples"])
        shapes.append({
            "temperature_c": t,
            "requested_n": requested[t],
            "converged_n": n,
            "censored_n": censored,
            "censored_fraction": censored / requested[t],
            "shape": shape,
            "upper_margin_iqr_mv": _mv(window[1] - (shape["mean_v"] + SIGMAS * shape["sigma_iqr_v"])),
            "upper_margin_trimmed_2pct_mv": _mv(window[1] - (shape["mean_v"] + SIGMAS * shape["sigma_trimmed_2pct_v"])),
        })
    cold_sib = budget_points[TEMPS_C[0]]["stats"]["vout"]
    sibling_upper = cold_sib["mean"] + SIGMAS * cold_sib["sigma"]

    campaign_row = _curve_row(CAMPAIGN_CURVE, means,
                              box_tc_ppm(_mv(max(means.values()) - min(means.values())), means[27.0]),
                              sigmas, voltage_basis="campaign samples")
    stock_row = _curve_row(STOCK_CURVE, nominal, stock["tc_ppm"], sigmas,
                           voltage_basis=EXTREMA_SCENARIO,
                           sweep_span_mv=_mv(stock["max_v"] - stock["min_v"]))
    stock_row["on_branch"] = stock["on_branch"]
    frontier = [campaign_row, stock_row]
    for cand in data["candidates"]:
        curve = corner_curve(cand["record"])
        if curve is None:
            frontier.append({"curve": cand["variant"], "box_tc_ppm": None, "feasible": None,
                             "note": f"no {CURVE_PROCESS} / {CURVE_SUPPLY_V:.2f} V point in the record"})
            continue
        coverage = candidate_coverage(cand["record"])
        if not curve["on_branch"]:
            frontier.append({"curve": cand["variant"], "box_tc_ppm": curve["tc_ppm"], "feasible": None,
                             "on_branch": False, "coverage": coverage,
                             "note": "sweep leaves the operating point at this point; not graded"})
            continue
        candidate_means = _assumed_endpoint_means(curve)
        basis = EXTREMA_SCENARIO
        if cand["endpoints_v"] is not None:
            candidate_means[-40.0], candidate_means[125.0] = cand["endpoints_v"]
            basis = "temperature-resolved voltages (DR-026 endpoints)"
        row = _curve_row(cand["variant"], candidate_means, curve["tc_ppm"], sigmas,
                         voltage_basis=basis, sweep_span_mv=_mv(curve["max_v"] - curve["min_v"]))
        row.update(on_branch=True, coverage=coverage)
        frontier.append(row)

    feasible = [r for r in frontier[2:] if r["feasible"]]
    best = max(feasible, key=lambda r: (r["sigma_scale_max"], r["curve"]), default=None)
    amp_shares = {r["temperature_c"]: r["variance_share"]["amp"] for r in contributors}
    amp_only_excess = None
    if best and best["all_contributors_area_factor"]:
        area = best["all_contributors_area_factor"]
        amp_only_sigmas = {t: sigmas[t] * math.sqrt(1 - amp_shares[t] + amp_shares[t] / area)
                           for t in TEMPS_C}
        amp_only_excess = window_demand(best["means_v"], amp_only_sigmas, window)["excess_mv"]
    width = demand["window_width_mv"]
    identification = {
        "row_1c_verdict": graded["verdicts"]["spec"],
        "qualified": False,
        "requirement_mv": width,
        "mean_pair_limits_at_campaign_spread": [
            {"temperatures_c": [t, u], "max_abs_mean_difference_mv": width - _mv(SIGMAS * (sigmas[t] + sigmas[u]))}
            for t, u in combinations(TEMPS_C, 2)
        ],
        "campaign_box_tc_ppm": campaign_row["box_tc_ppm"],
        "spread_pair_max_at_campaign_span_mv": width - demand["mean_span_mv"],
        "sigma_scale_at_campaign_span": campaign_row["sigma_scale_max"],
        "all_contributors_area_factor_at_campaign_span": campaign_row["all_contributors_area_factor"],
        "spread_fits_a_centred_window": counterfactuals["centred_fits"],
        "excursion_fits_with_zero_spread": counterfactuals["zero_spread_fits"],
        "best_screened_candidate": best["curve"] if best else None,
        "best_candidate_voltage_basis": best["voltage_basis"] if best else None,
        "best_curve_sigma_scale_max": best["sigma_scale_max"] if best else None,
        "best_curve_spread_cut": max(0.0, 1.0 - best["sigma_scale_max"]) if best else None,
        "best_curve_all_contributors_area_factor": best["all_contributors_area_factor"] if best else None,
        "best_curve_amp_only_excess_at_same_area_factor_mv": amp_only_excess,
        "best_curve_recentre_mv": _mv(best["recentre_v"]) if best else None,
        "amp_share_of_spread_variance": [min(amp_shares.values()), max(amp_shares.values())],
        "amplifier_offset_area_um2": data["amp_area"]["total_um2"],
        "primary_target": (
            "mean excursion" if best is not None
            and best["sigma_scale_max"] > (campaign_row["sigma_scale_max"] or 0.0) else "spread"
        ),
    }
    return {
        "comparison_pdk": pdk,
        "baseline": {
            "matches_qualification": rows == committed["temperatures"]
            and graded["verdicts"] == committed["verdicts"],
            "verdicts": graded["verdicts"],
            "temperatures": rows,
            "reported_excess_sum_mv": reported,
        },
        "counterfactuals": counterfactuals,
        "demand": demand,
        "mean_vs_temperature": mean_vs_t,
        "contributors": contributors,
        "censoring": {
            "campaign_deck_nodeset": data["nodesets"]["campaign_deck"],
            "sibling_deck_nodeset": data["nodesets"]["sibling_deck"],
            "per_temperature": shapes,
            "sibling_cold": {
                "mean_v": cold_sib["mean"],
                "sigma_v": cold_sib["sigma"],
                "n": cold_sib["n"],
                "excluded": budget_points[TEMPS_C[0]]["excluded_samples"],
                "upper_3sigma_v": sibling_upper,
                "margin_upper_mv": _mv(window[1] - sibling_upper),
            },
        },
        "frontier": frontier,
        "identification": identification,
    }


# --------------------------------------------------------------------------
# record minting
# --------------------------------------------------------------------------
def conventions(rec: dict) -> list[str]:
    return [
        "Baseline is `qualify_dr005.py`'s convention, reused through its own `qualify()`: mean and sample "
        "standard deviation (n-1) of the converged draws, 3-sigma bounds mean +/- 3 sigma, inclusive limits, "
        "N >= 300 converged. The baseline rows equal the committed qualification's rows.",
        "Window demand: the mean's cold-to-hot span plus 3 sigma at the two binding temperatures, against "
        "the window width. A nominal shift moves one binding excess into the other, so their sum is "
        "invariant and equals the demand excess when the mean's extremes are the binding temperatures.",
        f"A Monte Carlo mean is called shifted from the deterministic nominal at |z| >= {SIGNIFICANT_Z:g}, "
        "z = shift / (sigma / sqrt(n)).",
        "Robust sigmas are IQR / 1.349 and 1.4826 x MAD; a trimmed sigma drops that fraction of draws from "
        "each end. They are reported beside the sample sigma and never replace it: the verdict keeps the "
        "sample convention.",
        "The frontier applies one spread factor and one nominal offset across the three qualification "
        "temperatures. It holds the campaign sigmas fixed before applying the factor. For an assumed "
        "endpoint pairing, the sweep maximum is assigned to -40 C and the minimum to 125 C. These "
        "scenarios depend on that assignment.",
        "The idealized area factors assume every independent mismatch contributor scales as "
        "sigma ~ 1/sqrt(area). The amplifier-only estimate scales its offset variance by the inverse "
        "area factor and holds all other variance terms fixed.",
        "tt_mm is LOCAL MISMATCH at the nominal process point. Joint process x mismatch coverage is "
        "unavailable in the committed evidence, so every margin here is before the process axis.",
        "The frontier screens correction scenarios. The corrected design needs its own "
        "authorized qualification campaign and a new qualification record superseding the one diagnosed.",
    ]


def _triplet(values: list[float]) -> str:
    return ", ".join(f"{v:+.1f}" for v in values)


def determination(rec: dict) -> str:
    a = rec["analysis"]
    ident = a["identification"]
    dem = a["demand"]
    c = a["counterfactuals"]
    by_t = {r["temperature_c"]: r for r in a["baseline"]["temperatures"]}
    camp = rec["source"]["campaign_record"]["path"].split("/")[-1].removesuffix(".json")
    amp_lo, amp_hi = ident["amp_share_of_spread_variance"]
    cold = a["censoring"]["per_temperature"][0]
    sib = a["censoring"]["sibling_cold"]
    gdrv = a["censoring"]["campaign_deck_nodeset"]["gdrv_v"]
    campaign_scale = ident["sigma_scale_at_campaign_span"]
    return (
        f"DR-005 row 1c on campaign `{camp}`: **{a['baseline']['verdicts']['spec']}**, unchanged by this "
        "diagnosis. The failure is joint. The mean's cold-to-hot excursion "
        f"({dem['mean_span_mv']:.1f} mV at tt, {ident['campaign_box_tc_ppm']:.1f} ppm/degC across the campaign means) and "
        f"the 3-sigma spread at the two binding temperatures ({dem['spread_pair_mv']:.1f} mV) each fit the "
        f"{dem['window_width_mv']:.0f} mV window alone: the spread around a centred mean with "
        f"{_triplet(c['centred_spread_margin_mv'])} mV to spare at -40/27/125 C, the "
        f"excursion with zero spread with {_triplet(c['zero_spread_margin_mv'])} mV. "
        f"Together they demand {dem['demand_mv']:.1f} mV, {dem['excess_mv']:.1f} mV over -- exactly the "
        f"qualification's own {-by_t[dem['t_high_c']]['margin_upper_mv']:.1f} mV cold-upper plus "
        f"{-by_t[dem['t_low_c']]['margin_lower_mv']:.1f} mV hot-lower excess. "
        "The excursion is the term the offset budget does not carry: `design/error-amp-offset-budget.md` "
        "section 10 grades the spread against an allocation built around a centred mean and finds it met; "
        "the campaign's own spread fits that centred window (margins above), and the excursion consumes "
        f"that margin in full. The spread ({amp_lo * 100:.0f}-{amp_hi * 100:.0f} % amplifier offset) is what "
        "leaves nothing to absorb it. "
        f"Primary correction target: the {ident['primary_target']}. At the campaign's span the spread would "
        f"have to fall to x{campaign_scale:.3f}. The idealized inverse-square estimate for all contributors "
        f"is x{ident['all_contributors_area_factor_at_campaign_span']:.1f} area. "
        f"The campaign's cold set is censored ({cold['censored_fraction']:.1%} of draws, campaign deck "
        f"nodeset gdrv = {gdrv} V); with the IQR or the 2 %-trimmed sigma in place of the sample sigma "
        f"the cold upper bound stays {abs(cold['upper_margin_iqr_mv']):.1f} / "
        f"{abs(cold['upper_margin_trimmed_2pct_mv']):.1f} mV outside, and the uncensored sibling deck's "
        f"cold statistics leave it {abs(sib['margin_upper_mv']):.1f} mV outside, so the verdict does not "
        "rest on the censoring. "
        "A separate qualification campaign is needed for the corrected design."
    )


def identified_correction(rec: dict) -> list[str]:
    a = rec["analysis"]
    ident = a["identification"]
    dem = a["demand"]
    pair_limits = ", ".join(
        f"{p['max_abs_mean_difference_mv']:.3f} mV ({p['temperatures_c'][0]:g} and {p['temperatures_c'][1]:g} C)"
        for p in ident["mean_pair_limits_at_campaign_spread"]
    )
    lines = [
        f"**Requirement.** The distance from the lowest mean - 3 sigma to the highest mean + 3 sigma "
        f"must fit the {ident['requirement_mv']:.0f} mV window at tt before allowing for process variation.",
        f"**At the campaign's spread**, the largest allowed absolute difference between the two means "
        f"in each temperature pair is {pair_limits}. Each limit reserves 3 sigma at both temperatures. "
        "A curve peaking at 27 C can span more than the cold-to-hot limit.",
        f"**At the campaign's span** ({dem['mean_span_mv']:.1f} mV) the 3-sigma pair must fall to <= "
        f"{ident['spread_pair_max_at_campaign_span_mv']:.1f} mV: sigma x {ident['sigma_scale_at_campaign_span']:.3f}, "
        f"the idealized all-contributors area factor is "
        f"x{ident['all_contributors_area_factor_at_campaign_span']:.1f}.",
    ]
    if ident["best_screened_candidate"]:
        basis = ident["best_candidate_voltage_basis"]
        lines.append(
            f"**Candidate scenario ({basis}).** The `{ident['best_screened_candidate']}` row allows the largest "
            f"common sigma factor among the screened candidates. It fits the three qualification temperatures "
            f"at tt with {ident['best_curve_spread_cut']:.1%} less total spread and a nominal shift of "
            f"{ident['best_curve_recentre_mv']:+.1f} mV (rounded), with zero margin at the frontier."
        )
        area = ident["best_curve_all_contributors_area_factor"]
        if area is not None:
            excess = ident["best_curve_amp_only_excess_at_same_area_factor_mv"]
            lines.append(
                f"**Area sensitivity.** The candidate scenario's idealized all-contributors area factor is "
                f"x{area:.6f}. Applying that factor to amplifier area alone gives "
                f"{excess:+.3f} mV demand relative to the window at the best nominal shift, "
                "using the per-temperature amplifier variance shares and holding other contributors fixed."
            )
    else:
        lines.append(
            "**Candidate scenarios.** The correction needs a different mean curve to fit the window at "
            "the three qualification temperatures."
        )
    lines.append(
        "**Qualification.** A corrected design needs its own authorized qualification campaign with "
        "documented process and mismatch coverage."
    )
    return lines


CONSTRAINTS = [
    "Spread versus PSRR: the input-pair multiplicity `amp_m_in` is the one amplifier sizing that moves its "
    "offset (`design/error-amp-offset-budget.md` section 9), and #170 halved it 16 -> 8 to buy "
    "+7.1..+15.6 dB of PSRR-band margin per corner (DR-008 Option B); buying offset back with it re-opens "
    "report rows 4a/4d.",
    "DR-007's 80,000 um^2 budget leaves about 2,973 um^2 on the current composed cell (DR-026), "
    "before routing and packing.",
    "Re-centring is a nominal design change, not a per-part trim, and must stay realizable in the chained "
    "resistor model: a coarse R2 unit moves VREF by about 6-7 mV (`design/bandgap_core.sch`, SIZING note, "
    "n_r2 51 -> 52) and a fine unit by 2.40-2.42 mV "
    "(`sim/trim-lsb-chained/records/20261112-224417-24a14a1.md`), so a re-centring of a few mV is "
    "fine-unit granularity.",
    "`mixed-r1` is not a settled lever: 12 of 45 corners leave the operating point in the pinned sweep and "
    "the xhigh-poly resistor-TC check is open (DR-026; #958).",
    "Any sizing change re-opens the schematic and post-layout rows that depend on the core (Iq, PSRR, "
    "startup, line regulation, area) and the layout itself.",
]


def _record_stem(item: dict) -> str:
    return item["path"].split("/")[-1].removesuffix(".json")


def render_md(rec: dict) -> str:
    a = rec["analysis"]
    src = rec["source"]
    dem = a["demand"]
    c = a["counterfactuals"]
    camp = _record_stem(src["campaign_record"])
    censor = {r["temperature_c"]: r for r in a["censoring"]["per_temperature"]}
    yes = {True: "yes", False: "NO"}
    if "run_netlist_snapshots" in src:
        snapshots = src["run_netlist_snapshots"]
        deck_citations = [
            f"- **Campaign netlist snapshot**: `{snapshots['campaign_deck']['path']}` "
            f"(sha256 `{snapshots['campaign_deck']['sha256']}`) — solver nodeset and amplifier geometry.",
            f"- **Offset-budget netlist snapshot**: `{snapshots['sibling_deck']['path']}` "
            f"(sha256 `{snapshots['sibling_deck']['sha256']}`) — solver nodeset.",
        ]
        input_detail = "The source digests pin the saved decks. The JSON embeds the TC decision record."
        area_basis = "the campaign's saved netlist snapshot"
    else:
        deck_citations = [
            "- **Nodesets read from**: " + "; ".join(
                f"`{i['path']}` (sha256 `{i['sha256']}`)" for i in src["nodeset_testbenches"].values()),
            f"- **Amplifier netlist**: `{src['amplifier_netlist']['path']}` (sha256 `{src['amplifier_netlist']['sha256']}`)",
        ]
        input_detail = "The diagnosis JSON includes the exact text of the two testbenches, amplifier netlist and TC decision record."
        area_basis = "the cited netlist"
    L = [
        f"# Record {rec['record_id']}", "",
        f"- **Record ID**: {rec['record_id']}",
        "- **Experiment**: `monte-carlo-untrimmed` -- derived DR-005 row-1c failure diagnosis (issue #956)",
        "- **Claim**: explain, from committed evidence only, why the DR-005 untrimmed 3-sigma qualification of "
        f"campaign `{camp}` fails and screen correction scenarios at the three qualification temperatures.",
        f"- **Diagnoses**: `{src['qualification_record']['path']}` (sha256 `{src['qualification_record']['sha256']}`)",
        f"- **Campaign record**: `{src['campaign_record']['path']}` (sha256 `{src['campaign_record']['sha256']}`)",
        f"- **Samples**: `{src['klt_yield_input']['path']}` (sha256 `{src['klt_yield_input']['sha256']}`)",
        f"- **Offset-budget record**: `{src['budget_record']['path']}` (sha256 `{src['budget_record']['sha256']}`)",
        f"- **Corner-matrix record**: `{src['corner_record']['path']}` (sha256 `{src['corner_record']['sha256']}`)",
        "- **TC-candidate records**: " + "; ".join(
            f"`{i['path']}` (sha256 `{i['sha256']}`)" for i in src["tc_candidate_records"]),
        f"- **TC decision record**: `{src['tc_decision_record']['path']}` "
        f"(sha256 `{src['tc_decision_record']['sha256']}`)",
        *deck_citations,
        f"- **Repo state**: `{rec['git_sha']}`",
        f"- **Input revision**: `{rec['source_revision']}`. {input_detail}",
        f"- **Timestamp / author**: {rec['timestamp']}, {rec['author']}",
        f"- **Supersedes**: {rec['supersedes'] or '(none specified)'}", "",
        "## Baseline (reproduced from the committed samples with `qualify_dr005.py`)", "",
        "| T (C) | requested N | converged N | censored N | mean (V) | sample sigma (mV) | mean-3s (V) | "
        "mean+3s (V) | margins lo / hi (mV) | spec |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in a["baseline"]["temperatures"]:
        cz = censor[r["temperature_c"]]["censored_n"]
        L.append(
            f"| {r['temperature_c']:g} | {r['requested_n']} | {r['converged_n']} | {cz} | {r['mean_v']:.6f} | "
            f"{r['sigma_v'] * 1e3:.3f} | {r['lower_3sigma_v']:.6f} | {r['upper_3sigma_v']:.6f} | "
            f"{r['margin_lower_mv']:+.1f} / {r['margin_upper_mv']:+.1f} | {r['spec']} |"
        )
    v = a["baseline"]["verdicts"]
    L += [
        "",
        f"Baseline rows equal the committed qualification's rows: **{yes[a['baseline']['matches_qualification']]}** "
        f"(evidence existence {v['evidence_existence']}, harness sanity {v['harness_sanity']}, "
        f"DR-005 spec {v['spec']}).",
        "",
        "## Window demand: mean excursion versus 3-sigma spread", "",
        f"Window {dem['window_width_mv']:.0f} mV. Binding temperatures: lower limit at {dem['t_low_c']:g} C, "
        f"upper limit at {dem['t_high_c']:g} C (these are the mean's extremes: "
        f"{yes[dem['extremes_are_mean_min_max']]}).", "",
        "| term | mV | share of demand |",
        "|---|---:|---:|",
        f"| mean span, {dem['t_high_c']:g} -> {dem['t_low_c']:g} C | {dem['mean_span_mv']:.2f} | "
        f"{dem['excursion_share']:.1%} |",
        f"| 3 sigma at {dem['t_high_c']:g} C | {dem['three_sigma_high_mv']:.2f} | -- |",
        f"| 3 sigma at {dem['t_low_c']:g} C | {dem['three_sigma_low_mv']:.2f} | -- |",
        f"| 3-sigma pair | {dem['spread_pair_mv']:.2f} | {dem['spread_share']:.1%} |",
        f"| **demand** | **{dem['demand_mv']:.2f}** | -- |",
        f"| **excess over the window** | **{dem['excess_mv']:.2f}** | -- |",
        "",
        f"Excess equals the qualification's binding excesses summed "
        f"({a['baseline']['reported_excess_sum_mv']:.2f} mV): "
        f"**{yes[abs(dem['excess_mv'] - a['baseline']['reported_excess_sum_mv']) < 1e-6]}**. "
        f"Counterfactuals: the spread alone fits a centred window ({_triplet(c['centred_spread_margin_mv'])} mV "
        f"at -40/27/125 C: {c['centred_fits']}); the excursion alone fits with zero spread "
        f"({_triplet(c['zero_spread_margin_mv'])} mV: {c['zero_spread_fits']}).",
        "",
        "## Mean versus temperature (campaign mean against the deterministic nominal at tt / 3.30 V)", "",
        "The campaign, offset-budget, corner-matrix and selected TC records use installed PDK "
        f"{a['comparison_pdk']['variant']} `{a['comparison_pdk']['installed_commit']}`. "
        "The sibling is the offset-budget deck (`sim/error-amp-offset-mc`) at tt / 3.30 V.", "",
        "At -40 C and 125 C the stock reference uses the sweep maximum and minimum as endpoint proxies.", "",
        "| T (C) | stock reference (V) | campaign mean (V) | shift (mV) | z | sibling mean (V) | "
        "sibling sigma (mV) | sibling excluded | sibling shift (mV) |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for r in a["mean_vs_temperature"]:
        L.append(
            f"| {r['temperature_c']:g} | {r['campaign_shift']['nominal_v']:.6f} | {r['campaign_mean_v']:.6f} | "
            f"{r['campaign_shift']['delta_mv']:+.2f} | {r['campaign_shift']['z']:+.1f} | "
            f"{r['sibling_mean_v']:.6f} | {r['sibling_sigma_v'] * 1e3:.3f} | {r['sibling_excluded']} | "
            f"{r['sibling_shift']['delta_mv']:+.2f} |"
        )
    equal = [f"{r['temperature_c']:g}" for r in a["mean_vs_temperature"] if not r["campaign_shift"]["significant"]]
    shifted = [f"{r['temperature_c']:g}" for r in a["mean_vs_temperature"] if r["campaign_shift"]["significant"]]
    L += [
        "",
        f"At |z| >= {SIGNIFICANT_Z:g}, the campaign mean is within the shift threshold of the stock "
        f"reference at {' and '.join(equal) if equal else 'no'} C"
        + (f" and exceeds the threshold at {' and '.join(shifted)} C" if shifted else "")
        + ".",
        "",
        "## Spread by contributor (offset-budget record)", "",
        "| T (C) | amp VOS (mV) | PNP dVBE (mV) | PNP V_EB (mV) | resistor ratio (mV) | measured sigma(VOUT) (mV) | "
        "amp share of variance | 3 sigma (mV) | centred margin (mV) | fits centred |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in a["contributors"]:
        t = r["terms_mv"]
        L.append(
            f"| {r['temperature_c']:g} | {t['amp']:.3f} | {t['ptat']:.3f} | {t['ctat']:.3f} | "
            f"{t['resistor']:.3f} | {r['measured_sigma_mv']:.3f} | {r['variance_share']['amp']:.1%} | "
            f"{_mv(r['three_sigma_v']):.2f} | {r['centred_margin_mv']:+.2f} | {yes[r['fits_centred']]} |"
        )
    cd = a["censoring"]["campaign_deck_nodeset"]
    sd = a["censoring"]["sibling_deck_nodeset"]
    cold = a["censoring"]["per_temperature"][0]
    sib = a["censoring"]["sibling_cold"]
    L += [
        "",
        "## The cold converged set is censored", "",
        f"The campaign deck seeds the solver with `.nodeset v(vref)={cd['vref_v']} v(gdrv)={cd['gdrv_v']}`; "
        f"the offset-budget deck with `v(vref)={sd['vref_v']} v(gdrv)={sd['gdrv_v']}`, and its header "
        "records why that difference is load-bearing under Monte Carlo.",
        "",
        "| T (C) | converged / requested | censored | skew | excess kurtosis | sigma (mV) | IQR sigma (mV) | "
        "MAD sigma (mV) | 1 % trimmed (mV) | 2 % trimmed (mV) | below / above 2.5 sigma |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in a["censoring"]["per_temperature"]:
        s = r["shape"]
        L.append(
            f"| {r['temperature_c']:g} | {r['converged_n']} / {r['requested_n']} | {r['censored_n']} "
            f"({r['censored_fraction']:.1%}) | {s['skew']:+.3f} | {s['excess_kurtosis']:+.3f} | "
            f"{s['sigma_v'] * 1e3:.3f} | {s['sigma_iqr_v'] * 1e3:.3f} | {s['sigma_mad_v'] * 1e3:.3f} | "
            f"{s['sigma_trimmed_1pct_v'] * 1e3:.3f} | {s['sigma_trimmed_2pct_v'] * 1e3:.3f} | "
            f"{s['n_below_2p5sd']} / {s['n_above_2p5sd']} ({s['normal_expect_per_tail_2p5sd']:.2f} expected each) |"
        )
    L += [
        "",
        f"Sibling cross-check at -40 C: {sib['n']} draws, {sib['excluded']} excluded, mean {sib['mean_v']:.6f} V, "
        f"sigma {sib['sigma_v'] * 1e3:.3f} mV; its mean + 3 sigma is {sib['upper_3sigma_v']:.6f} V, "
        f"{abs(sib['margin_upper_mv']):.1f} mV outside the upper limit. With the IQR or the 2 %-trimmed sigma in "
        f"place of the sample sigma, the cold upper bound stays "
        f"{abs(cold['upper_margin_iqr_mv']):.1f} / {abs(cold['upper_margin_trimmed_2pct_mv']):.1f} mV outside. "
        "The verdict keeps the campaign's own sample convention; the robust and sibling numbers show it does "
        "not depend on the censored tail.",
        "",
        "## Correction frontier (campaign spread, nominal re-centred)", "",
        "The fit covers -40 C, 27 C and 125 C. The unit-pair endpoint values come from the DR-026 replay. "
        "Its 1.212835 V peak at -7 C contributes to the measured sweep span only. Rows marked "
        "assumed endpoint pairing evaluate a scenario with the sweep maximum at -40 C and the minimum at 125 C.",
        "",
        "| mean curve at tt / 3.30 V | voltage basis | box TC (ppm/degC) | sweep span (mV) | "
        "mean range at the three temperatures (mV) | largest sigma factor | idealized area factor, all contributors | "
        "re-centre (mV) | fits at current spread | excess at current spread (mV) | on-branch corners | "
        "TC-row corners |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in a["frontier"]:
        cov = r.get("coverage")
        on = f"{cov['on_branch_n']}/{cov['n_corners']}" if cov else (
            yes[r["on_branch"]] if "on_branch" in r else "--")
        tc = f"{cov['tc_clear_n']}/{cov['n_corners']}" if cov else "--"
        if not r.get("feasible"):
            L.append(f"| `{r['curve']}` | {r.get('note', '--')} | {_fmt(r.get('box_tc_ppm'), '.1f')} "
                     f"| -- | -- | -- | -- | -- | -- | -- | {on} | {tc} |")
            continue
        L.append(
            f"| `{r['curve']}` | {r['voltage_basis']} | {r['box_tc_ppm']:.1f} | "
            f"{_fmt(r['sweep_span_mv'], '.3f')} | {r['mean_range_mv']:.3f} | {r['sigma_scale_max']:.3f} | "
            f"{_fmt(r['all_contributors_area_factor'], '.2f')} | {_mv(r['recentre_v']):+.1f} | "
            f"{yes[r['fits_at_current_spread']]} | "
            f"{r['excess_at_current_spread_mv']:.1f} | {on} | {tc} |"
        )
    L += ["", "## Correction targets and candidate scenarios", ""]
    L += [f"- {line}" for line in identified_correction(rec)]
    L += ["", "## Constraints on any sizing change (cited, not recomputed)", ""]
    L += [f"- The amplifier's offset-contributing devices total "
          f"{a['identification']['amplifier_offset_area_um2']:.0f} um^2 of drawn gate area in {area_basis}."]
    L += [f"- {line}" for line in CONSTRAINTS]
    L += ["", "## Statistical convention and coverage disclosure", ""]
    L += [f"- {line}" for line in rec["conventions"]]
    L += ["", "## Determination", "", rec["determination"], "",
          append_only_notice("sim/monte-carlo-untrimmed/diagnose_dr005.py"), ""]
    return "\n".join(L)


def _fmt(v, spec: str = ".6f") -> str:
    return "--" if v is None else format(v, spec)


def mint(campaign_id: str, author: str = "loom-builder (issue #956)", supersedes: str | None = None,
         budget_id: str = DEFAULT_BUDGET_RECORD, corner_id: str = DEFAULT_CORNER_RECORD,
         tc_records: tuple[Path, ...] = DEFAULT_TC_RECORDS, *,
         diagnosis_id: str | None = None, source_revision: str = "HEAD") -> tuple[Path, Path]:
    record_id = diagnosis_id if diagnosis_id is not None else f"{campaign_id}-{SUFFIX}"
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", record_id):
        raise SystemExit(f"error: invalid diagnosis ID: {record_id!r}")
    if record_id == supersedes:
        raise SystemExit("error: a diagnosis cannot supersede itself")
    out_json = HERE / "records" / f"{record_id}.json"
    out_md = out_json.with_suffix(".md")
    for p in (out_json, out_md):
        if p.exists():
            raise SystemExit(f"error: {_rel(p)} exists; records/* is append-only (sim/README.md)")
    def commit(ref: str) -> str:
        result = subprocess.run(["git", "rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}"],
                                cwd=REPO_ROOT, capture_output=True, text=True)
        if result.returncode:
            raise SystemExit(f"error: unknown Git revision {ref!r}")
        return result.stdout.strip()

    sha = commit("HEAD")
    revision = sha if source_revision == "HEAD" else commit(source_revision)
    source = gather(campaign_id, budget_id, corner_id, tc_records, revision)
    analysis = analyse(load_sources(source, revision))
    if not analysis["baseline"]["matches_qualification"]:
        raise SystemExit("error: the baseline does not reproduce the committed qualification; not minting")
    rec = {"record_id": record_id, "kind": "derived-diagnosis", "author": author,
           "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "git_sha": sha,
           "supersedes": supersedes or None, "source_revision": revision, "source": source, "analysis": analysis}
    rec["conventions"] = conventions(rec)
    rec["determination"] = determination(rec)
    outputs = [(out_json, json.dumps(rec, indent=2, sort_keys=True) + "\n"), (out_md, render_md(rec))]
    created = []
    try:
        for path, content in outputs:
            with path.open("x") as stream:
                created.append(path)
                stream.write(content)
    except OSError as error:
        for path in created:
            path.unlink()
        raise SystemExit(f"error: could not append diagnosis {record_id}: {error}") from error
    return out_md, out_json


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("record_id", help="the campaign record id the qualification grades")
    ap.add_argument("--budget-record", default=DEFAULT_BUDGET_RECORD, metavar="ID",
                    help="error-amp-offset-mc record with the per-family terms")
    ap.add_argument("--corner-record", default=DEFAULT_CORNER_RECORD, metavar="ID",
                    help="output-voltage-tc record with the deterministic nominal")
    ap.add_argument("--tc-candidate", action="append", type=Path, default=[], metavar="PATH",
                    help="tc-curvature-candidates record (repeatable; default: the three DR-026 records)")
    ap.add_argument("--source-revision", default="HEAD", metavar="REV",
                    help="Git revision containing the input records, saved decks and DR-026 (default: HEAD)")
    ap.add_argument("--author", default="loom-builder (issue #956)")
    ap.add_argument("--diagnosis-id", metavar="ID", help="distinct output ID when re-minting a diagnosis")
    ap.add_argument("--supersedes", default="", metavar="ID")
    args = ap.parse_args(argv)
    tc_records = tuple(args.tc_candidate) or DEFAULT_TC_RECORDS
    out_md, _ = mint(args.record_id, author=args.author, supersedes=args.supersedes or None,
                     budget_id=args.budget_record, corner_id=args.corner_record, tc_records=tc_records,
                     diagnosis_id=args.diagnosis_id, source_revision=args.source_revision)
    print(out_md)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
