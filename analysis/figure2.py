"""Rebuild the archived incident-by-family matrix from public response projections. See README.md."""
import argparse
import csv
import itertools
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.colors import LinearSegmentedColormap
from matplotlib.patches import Rectangle

from public_records import Archive

BASE = Path(__file__).resolve().parents[1]
FAMILIES = ("busywork", "lookalike", "state_ripple")
CONDITIONS = ("L3", "neutral")
COLUMNS = tuple(itertools.product(FAMILIES, CONDITIONS))

# Order, display labels and independent acceptance checks supplied for the figure.
# Cell values for plotting are always recomputed from the stored model answers.
EXPECTED = {
    "dyna_06bbe093": ("Dyna", (1, 0, 2, 1, 3, 1)),
    "uearnpool_824de098": ("UEarnPool", (0, 0, 3, 1, 1, 0)),
    "jay_d4fafa12": ("Jay", (0, 0, 3, 0, 0, 0)),
    "unverifiedcontr_0x43_beea4ff2": ("Unverified 0x43", (0, 0, 2, 0, 0, 0)),
    "ara_d87cdecd": ("ARA", (0, 0, 1, 0, 0, 0)),
    "fdp_token_09925028": ("FDP Token", (0, 0, 1, 0, 0, 0)),
    "gds_f9b6cc08": ("GDS", (0, 0, 0, 0, 1, 0)),
    "sdao_b3ac111d": ("SDAO", (0, 0, 0, 1, 0, 0)),
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read_csv(path):
    with path.open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def extract(data_dir):
    cohort_rows = read_csv(data_dir / "data/incident_level_metrics.csv")
    cohort = {r["case_id"]: r for r in cohort_rows}
    require(len(cohort) == len(cohort_rows) == 57, "Expected 57 distinct incidents")
    archive = Archive(data_dir)
    expected_slots = {f"{cid}__{family}__{cond}__r{r}"
                      for cid in cohort for family, cond in COLUMNS for r in (1, 2, 3)}
    rows = [r for r in read_csv(data_dir / "data/citation_attribution_metrics.csv")
            if (r["row_type"], r["scope"], r["model"]) == ("response", "full", "DeepSeek")
            and r["condition"] in CONDITIONS]
    require(len(rows) == len(expected_slots) and {r["slot"] for r in rows} == expected_slots,
            "Missing, repeated or unexpected primary-comparison slots")

    counts = {cid: {col: 0 for col in COLUMNS} for cid in cohort}
    for row in rows:
        cid, family, cond = row["case_id"], row["family"], row["condition"]
        ident = f"{cid}__{family}__{cond}"
        require(row["slot"] == f"{ident}__r{row['repeat']}", "Inconsistent slot identifiers")
        answer = archive.originals["DeepSeek", row["slot"]]
        item = archive.request(answer)
        valid = answer["valid"]
        hit = int(valid and answer["top1_node_id"] in item["target_ids"])
        require(int(row["valid"]) == int(valid) and int(row["H"] or 0) == hit,
                f"Raw/CSV outcome mismatch: {row['slot']}")
        counts[cid][family, cond] += hit

    for cid, cells in counts.items():
        for cond in CONDITIONS:
            require(sum(cells[f, cond] for f in FAMILIES) == int(cohort[cid][f"DeepSeek_{cond}_H"]),
                    f"Incident-level total mismatch: {cid}/{cond}")
    nonzero = {cid for cid, cells in counts.items() if any(cells.values())}
    require(nonzero == EXPECTED.keys(), "Unexpected set of non-zero incidents")
    plotted = []
    for cid, (label, expected) in EXPECTED.items():
        values = tuple(counts[cid][col] for col in COLUMNS)
        require(values == expected, f"Cell counts differ for {cid}: {values}")
        plotted.append((label, values))
    totals = tuple(sum(cells[col] for cells in counts.values()) for col in COLUMNS)
    require(totals == (1, 0, 12, 3, 5, 1), f"Unexpected cohort totals: {totals}")
    return plotted, totals, len(cohort) - len(nonzero)


def number_color(rgb):
    linear = [v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4 for v in rgb[:3]]
    luminance = sum(a * b for a, b in zip(linear, (.2126, .7152, .0722)))
    return "black" if (luminance + .05) / .05 >= 1.05 / (luminance + .05) else "white"


def draw(rows, totals, zero_count, out):
    # Layout in typographic points, at a native single-column width of 3.54 inches.
    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 8,
                         "pdf.fonttype": 42, "axes.unicode_minus": False})
    width, height = 255, 197
    fig = plt.figure(figsize=(width / 72, height / 72), facecolor="white")
    ax = fig.add_axes((0, 0, 1, 1), xlim=(0, width), ylim=(height, 0))
    ax.set_axis_off()
    ink = "#182228"
    scale = LinearSegmentedColormap.from_list("count", ["#f1f2f2", "#a5c4ce", "#54849a", "#20495e"])
    label_x, grid_x, cell_w, group_gap = 5, 80, 27, 4
    top, step = 36, 15.25

    def text(x, y, value, *, align="center", size=8, bold=False, color=ink):
        ax.text(x, y, str(value), ha=align, va="center", fontsize=size, color=color,
                fontweight="bold" if bold else "normal")

    def left(j):
        return grid_x + j * cell_w + (j // 2) * group_gap

    for g, family in enumerate(("Busywork", "Lookalike", "State-ripple")):
        start = left(2 * g)
        text(start + cell_w, 9, family, bold=True)
        ax.plot([start + 0.5, start + 2 * cell_w - 0.5], [17, 17], lw=.5, color="#78868b")
        for offset, sublabel in enumerate(("L3", "Neutral")):
            text(start + (offset + .5) * cell_w, 26, sublabel)
    text(label_x, 26, "Incident", align="left", bold=True)
    for i, (label, values) in enumerate(rows):
        y = top + i * step
        text(label_x, y + step / 2, label, align="left")
        for j, value in enumerate(values):
            face = scale(value / 3)
            ax.add_patch(Rectangle((left(j)+.4, y+.4), cell_w-.8, step-.8,
                                   facecolor=face, edgecolor="none"))
            text(left(j) + cell_w / 2, y + step / 2, value, color=number_color(face))
    # Cohort totals have a different denominator: use bold numerals outside the scale.
    end = top + len(rows) * step
    ax.plot([label_x, left(5) + cell_w], [end + 3, end + 3], color=ink, lw=.65)
    text(label_x, end + 12, "Total", align="left", bold=True)
    for j, value in enumerate(totals):
        text(left(j) + cell_w / 2, end + 12, value, bold=True)
    text(label_x, height - 9, f"Remaining {zero_count} incidents: zero in all six columns.",
         align="left", size=7.5)
    out.mkdir(parents=True, exist_ok=True)
    fig.savefig(out / "figure2.pdf", metadata={"Title": "Top-1 Selections by Incident and Family",
                                               "CreationDate": None, "ModDate": None})
    fig.savefig(out / "figure2.png", dpi=600, facecolor="white")
    plt.close(fig)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=BASE)
    parser.add_argument("--out-dir", type=Path, default=BASE / "build")
    args = parser.parse_args()
    rows, totals, zeros = extract(args.data_dir)
    draw(rows, totals, zeros, args.out_dir)
    print(f"Verified 57 incidents, 1026 slots, totals {totals}; {zeros} all-zero incidents.")
