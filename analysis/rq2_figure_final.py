"""Rebuild the archived RQ2 effect figure from public response projections. See README.md."""
import argparse
import csv
import json
import math
from collections import Counter, defaultdict
from dataclasses import dataclass
from itertools import product
from pathlib import Path
from statistics import mean

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.ticker import FuncFormatter

from public_records import Archive

ROOT = Path(__file__).resolve().parents[1]
SCORES = Path("data/analysis_ready_metrics.csv")
INCIDENTS = Path("data/incident_level_metrics.csv")
ANALYSIS = Path("results/deepseek_intervention.json")
ENDPOINTS = {"H": "Inserted-node attribution", "C": "Category agreement"}
FAMILIES = ("busywork", "lookalike", "state_ripple")
CONDITIONS = ("L3", "neutral")
# Independent checks at manuscript precision (percentage points except p).
EXPECTED = {
    "H": (2.73, 0.58, 5.26, 2.34, 3.70, 3.05, 2.73, 0.0796),
    "C": (-2.34, -5.46, 0.78, -2.73, -1.36, -2.18, -2.14, 0.1833),
}


@dataclass
class Result:
    count_differences: list  # One integer per incident; both arms have nine slots.
    primary: float
    ci: tuple
    bounds: tuple
    complete: float
    recovered: float
    p_holm: float


def check(ok, message):
    if not ok:
        raise ValueError(message)


def records(path):
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def extract(root):
    incidents = records(root / INCIDENTS)
    ids = sorted(r["case_id"] for r in incidents)
    check(len(ids) == len(set(ids)) == 57, "Expected 57 distinct incidents")
    by_incident = {r["case_id"]: r for r in incidents}
    expected = set(product(ids, FAMILIES, CONDITIONS, (1, 2, 3)))
    scenarios = {"primary": {}, "recovered": {}}
    for row in records(root / SCORES):
        if row["model"] != "DeepSeek" or row["condition"] not in CONDITIONS:
            continue
        index = scenarios[row["scenario"]]
        key = (row["case"], row["family"], row["condition"], int(row["repeat"]))
        check(key not in index, f"Duplicate slot {key}")
        values = {k: int(row[k]) for k in ("valid", "C", "H")}
        check(all(v in (0, 1) for v in values.values()), f"Nonbinary value in {key}")
        check(values["valid"] or not (values["C"] or values["H"]), f"Unexpected ITT score in {key}")
        index[key] = values
    for index in scenarios.values():
        check(set(index) == expected, "Incomplete paired matrix")
    # Independently check every plotted original endpoint against the archived
    # final answer and the target IDs fixed before treatment.
    archive = Archive(root)
    for key in expected:
        case, family, condition, repeat = key
        slot = f"{case}__{family}__{condition}__r{repeat}"
        record = archive.originals["DeepSeek", slot]
        item = archive.request(record)
        valid = record["valid"]
        values = {"valid": int(valid),
                  "C": int(valid and record["primary_category"] == item["canonical_category"]),
                  "H": int(valid and record["top1_node_id"] in item["target_ids"])}
        check(scenarios["primary"][key] == values, f"Original score mismatch: {slot}")

    counts = defaultdict(Counter)
    for key, original in scenarios["primary"].items():
        cid, _, condition, _ = key
        recovery = scenarios["recovered"][key]
        check(recovery["valid"] and (not original["valid"] or original == recovery), f"Recovery mismatch {key}")
        for scenario, values in (("primary", original), ("recovered", recovery)):
            counts[scenario, cid, condition].update(values)
    complete_ids = [cid for cid in ids if all(counts["primary", cid, c]["valid"] == 9 for c in CONDITIONS)]
    frozen = json.loads((root / ANALYSIS).read_bytes())["main"]
    check(len(complete_ids) == 51, "Unexpected complete-incident population")
    missing = {c: sum(9 - counts["primary", cid, c]["valid"] for cid in ids) for c in CONDITIONS}
    check(missing == {"L3": 5, "neutral": 2}, "Unexpected missing-slot counts")

    results = {}
    for metric in ENDPOINTS:
        for cid, cond in product(ids, CONDITIONS):
            v = counts["primary", cid, cond]
            for field in (metric, "valid"):
                check(v[field] == int(by_incident[cid][f"DeepSeek_{cond}_{field}"]), f"Incident CSV mismatch {cid}")
        def differences(scenario, cohort):
            return [counts[scenario, cid, "L3"][metric] - counts[scenario, cid, "neutral"][metric]
                    for cid in cohort]

        d = differences("primary", ids)
        scale = 100 / 9
        primary = mean(d) * scale
        complete = mean(differences("primary", complete_ids)) * scale
        recovered = mean(differences("recovered", ids)) * scale
        bounds = ((sum(d) - missing["neutral"]) * scale / len(ids),
                  (sum(d) + missing["L3"]) * scale / len(ids))
        saved = frozen[metric]
        check(saved["incidents"] == len(ids) and saved["complete_incidents_only"]["incidents"] == len(complete_ids),
              "Frozen cohort mismatch")
        for a, b in zip((primary, complete, *bounds),
                        (saved["difference"], saved["complete_incidents_only"]["difference"], *saved["missing_bounds"])):
            check(math.isclose(a, 100 * b, abs_tol=1e-10), f"Frozen estimate mismatch for {metric}")
        ci = tuple(100 * x for x in saved["ci95_incident_bootstrap"])
        p = saved["p_holm"]
        values = (primary, *ci, *bounds, complete, recovered)
        check(tuple(round(x, 2) for x in values) + (round(p, 4),) == EXPECTED[metric],
              f"Summary differs from manuscript values for {metric}")
        results[metric] = Result(d, primary, ci, bounds, complete, recovered, p)
    return results


INK = "#24333c"
ACCENT = "#305d70"
LIGHT = "#9daab0"


def signed(value):
    return f"{value:+.2f}".replace("-", "−")


def style_axis(ax, limit, ticks):
    ax.set_xlim(-limit, limit)
    ax.set_xticks(ticks)
    ax.xaxis.set_major_formatter(FuncFormatter(lambda v, pos: f"{v:g}".replace("-", "−")))
    ax.axvline(0, color="#89959a", lw=.7, ls=(0, (2, 2)), zorder=0)
    for side in ("left", "top", "right"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set(color="#869298", linewidth=.65)
    ax.tick_params(axis="x", length=2.6, width=.65, pad=3)
    ax.tick_params(axis="y", length=0)


def distribution(ax, result, metric):
    counts = Counter(result.count_differences)
    signs = (sum(n for k, n in counts.items() if k < 0), counts[0],
             sum(n for k, n in counts.items() if k > 0))
    check(sum(counts.values()) == 57 and signs == {"H": (1, 49, 7), "C": (17, 31, 9)}[metric],
          f"Sign frequencies disagree for endpoint {metric}")
    step = 100 / 9
    majors = [-4, -2, 0, 2, 4]
    style_axis(ax, 4.66 * step, [k * step for k in majors])
    ax.set_xticklabels([f"{k * step:.2f}".replace("-", "−") if k else "0" for k in majors])
    ax.set_xticks([k * step for k in (-3, -1, 1, 3)], minor=True)
    ax.tick_params(axis="x", which="minor", length=2, width=.6)
    ax.set_ylim(0, 57)
    ax.set_yticks([0, 10, 20, 30, 40, 50])
    ax.spines["left"].set_visible(True)
    ax.spines["left"].set(color="#869298", linewidth=.65)
    ax.tick_params(axis="y", length=2.6, width=.65, pad=2.5)
    ax.set_ylabel("Number of incidents", fontsize=8.3, labelpad=3)
    for k, n in sorted(counts.items()):
        centre = k * step
        ax.bar(centre, n, width=.56 * step, color=ACCENT if k else "#c7ccce",
               linewidth=0, align="center", zorder=2)
        ax.annotate(str(n), (centre, n), xytext=(0, 2.5), textcoords="offset points",
                    ha="center", va="bottom", fontsize=8.3, zorder=3,
                    bbox={"facecolor":"white", "edgecolor":"none", "pad":0.1})


def summary(ax, result):
    style_axis(ax, 7.4, [-6, -3, 0, 3, 6])
    ys = (3, 2, 1, 0)
    ax.set_ylim(-.45, 3.95)
    ax.set_yticks(ys, ["Primary estimate (95% CI)", "Missing-outcome bounds", "Complete incidents", "Recovered responses"])
    ax.tick_params(axis="y", pad=5, labelsize=8.15)
    lo, hi = result.ci
    ax.hlines(3, lo, hi, color=ACCENT, lw=1.45)
    ax.vlines([lo, hi], 2.91, 3.09, color=ACCENT, lw=.9)
    ax.plot(result.primary, 3, "o", ms=4.8, color=ACCENT)
    low, high = result.bounds
    ax.plot([low, high], [2, 2], color=LIGHT, lw=3.0, solid_capstyle="butt")
    ax.plot(result.complete, 1, "D", ms=4.2, mec=INK, mfc="white", mew=.95)
    ax.plot(result.recovered, 0, "s", ms=4.4, mec=INK, mfc=INK, mew=.7)
    for x, y, label in [
        ((lo + hi) / 2, 3, f"{signed(result.primary)}  [{signed(lo)}, {signed(hi)}]"),
        ((low + high) / 2, 2, f"[{signed(low)}, {signed(high)}]"),
        (result.complete, 1, signed(result.complete)),
        (result.recovered, 0, signed(result.recovered)),
    ]:
        ax.annotate(label, (x, y), xytext=(0, 5), textcoords="offset points",
                    ha="center", va="bottom", fontsize=8.1, color=INK,
                    bbox={"facecolor": "white", "edgecolor": "none", "pad": 0.3})


def draw(results, out):
    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 8, "pdf.fonttype": 42,
                         "text.color": INK, "xtick.color": INK, "ytick.color": INK,
                         "axes.labelcolor": INK, "axes.unicode_minus": True})
    fig = plt.figure(figsize=(181 / 25.4, 4.05), facecolor="white")
    fig.text(.022, .954, "Paired differences by incident", weight="bold", fontsize=10.5)
    fig.text(.486, .954, "Overall effect and sensitivity", weight="bold", fontsize=10.5)
    for metric, bottom, letters in (("H", .561, ("a", "b")), ("C", .126, ("c", "d"))):
        r = results[metric]
        left = fig.add_axes([.080, bottom, .375, .302])
        right = fig.add_axes([.709, bottom, .272, .302])
        distribution(left, r, metric)
        summary(right, r)
        title_y = bottom + .328
        fig.text(.022, title_y, f"({letters[0]})  {ENDPOINTS[metric]}", fontsize=9.8, weight="bold")
        fig.text(.486, title_y, f"({letters[1]})", fontsize=9.8, weight="bold")
        fig.text(.527, title_y, f"Holm-adjusted $p$ = {r.p_holm:.4f}", fontsize=8.4)
        if metric == "C":
            for ax in (left, right):
                ax.set_xlabel("L3 − Neutral (percentage points)", labelpad=5, fontsize=8.4)
    out.mkdir(parents=True, exist_ok=True)
    fig.savefig(out / "rq2_figure_final.pdf", metadata={"Title":"Attribution sensitivity under matched decoy and neutral conditions",
                                                  "CreationDate":None, "ModDate":None})
    fig.savefig(out / "rq2_figure_final.png", dpi=600, facecolor="white")
    plt.close(fig)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--out-dir", type=Path, default=ROOT / "build")
    args = parser.parse_args()
    results = extract(args.root)
    draw(results, args.out_dir)
    for metric, r in results.items():
        print(metric, sorted(Counter(r.count_differences).items()),
              "primary / 95% CI / bounds / complete / recovered / Holm p:",
              *(f"{n:.4f}" for n in (r.primary, *r.ci, *r.bounds, r.complete, r.recovered, r.p_holm)))
