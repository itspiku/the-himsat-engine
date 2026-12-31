"""All figures of the paper, from the stored results. Run from the repository root:

    HIMSAT_RESEARCH_DIR=<folder with the image sums> PYTHONPATH=".;research" python paper/make_figures.py
"""

import json
import sys
import warnings
from pathlib import Path

import common as C
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.ticker import NullLocator

import himsat.detect.profiles as P

warnings.simplefilter("ignore")
RES, OUT = C.ROOT / "research" / "results", Path(__file__).parent / "figures"
BLUE, ORANGE, AQUA, INK, SOFT, GRID = "#257de0", "#f47230", "#00b894", "#191919", "#666666", "#e4e4e4"
plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 8, "axes.edgecolor": GRID, "axes.labelcolor": SOFT, "text.color": INK,
                     "xtick.color": SOFT, "ytick.color": SOFT, "axes.spines.top": False, "axes.spines.right": False, "axes.grid": True,
                     "grid.color": GRID, "grid.linewidth": 0.6, "axes.axisbelow": True, "axes.titlesize": 8.5, "axes.titlelocation": "left",
                     "legend.frameon": False, "pdf.fonttype": 42, "lines.solid_capstyle": "round", "xtick.major.size": 0, "ytick.major.size": 0})
EVENTS = {"rasuwa": ("lhende", "levelled", "Rasuwa 2026"), "chamoli": ("chamoli", "strict", "Chamoli 2021"),
          "blatten": ("blatten", "levelled", "Blatten 2025"), "scerscen": ("scerscen", "strict", "Piz Scerscen 2024"),
          "brienz": ("brienz", "strict", "Brienz 2023")}


def read(name: str):
    return json.loads((RES / f"{name}.json").read_text())


def save(fig, name: str) -> None:
    OUT.mkdir(exist_ok=True)
    fig.savefig(OUT / f"{name}.pdf", bbox_inches="tight")
    fig.savefig(OUT / f"{name}.png", dpi=170, bbox_inches="tight")
    plt.close(fig)


def slices() -> None:
    """False motion of image pairs against the distance between their slices."""
    pos = read("slices")
    fig, ax = plt.subplots(figsize=(4.6, 3.0))
    rng = np.random.default_rng(0)
    for name, colour, label, mark in (("lhende", ORANGE, "Lhende 2026", "s"), ("blatten", BLUE, "Blatten 2025", "o")):
        x, y, one = [], [], []
        for pairs in read(f"satellite_pairs_{name}")["pairs"].values():
            for p in pairs:
                runs = pos[name][f"R{p['track']}"]
                km = [[r["km"] for r in runs if r["from"] <= p[k] and r["sat"][-2:] == s[-2:]][-1:] for k, s in zip(("from", "to"), p["sats"].split(">"), strict=True)]
                if "spread_m" in p and all(km):
                    x.append(abs(km[0][0] - km[1][0]))
                    y.append(p["spread_m"])
                    one.append(p["sats"][:3] == p["sats"][-3:])
        x, y, one = np.array(x) + rng.uniform(-2, 2, len(x)), np.array(y), np.array(one)
        ax.scatter(x[one], y[one], s=20, marker=mark, color=colour, edgecolor="white", linewidth=0.5, label=f"{label}, same satellite", zorder=3)
        ax.scatter(x[~one], y[~one], s=20, marker=mark, facecolor="white", edgecolor=colour, linewidth=1.2, label=f"{label}, two satellites", zorder=4)
    ax.set_yscale("log")
    ax.set_yticks([0.2, 0.5, 1, 2, 5, 10], ["0.2", "0.5", "1", "2", "5", "10"])
    ax.yaxis.set_minor_locator(NullLocator())
    ax.set_xlabel("distance between the archive slices of the two images (km)")
    ax.set_ylabel("false motion (m)")
    ax.legend(loc="lower right")
    save(fig, "slices")


def audit() -> None:
    """Observed against allowed false alarms in 2024 - 2025."""
    fig, axes = plt.subplots(1, 2, figsize=(6.6, 2.9), sharex=True, sharey=True)
    loss = read("match_loss_audit")
    for ax, (area, title) in zip(axes, (("lhende", "Lhende"), ("khumbu", "Khumbu")), strict=True):
        slip = [r for r in read(f"audit_{area}") if r["rule"] == "network maximum"]
        for rows, colour, label, mark, dx in ((slip, BLUE, "motion", "o", 0.95), (loss[area]["false_alarms"], ORANGE, "loss of match", "s", 1.05)):
            rows = [r for r in rows if r["budget"] in (2, 5, 10, 20)]
            b, v = np.array([r["budget"] for r in rows]) * dx, np.array([r["passes_per_year"] for r in rows])
            lo, hi = np.array([r["ci"] for r in rows]).T
            ax.vlines(b, lo, hi, color=colour, linewidth=2.4, zorder=2)
            lo, hi = np.maximum(np.array([r["ci_60_day_blocks"] for r in rows]).T, 0.8)
            ax.vlines(b, lo, hi, color=colour, linewidth=0.9, zorder=2)
            ax.scatter(b, v, s=34, marker=mark, color=colour, edgecolor="white", linewidth=0.8, zorder=3, label=label)
        ax.plot([1.5, 28], [1.5, 28], color=SOFT, linewidth=1.2, dashes=(5, 3), zorder=1)
        ax.set_xscale("log")
        ax.set_yscale("log")
        ax.set_xticks([2, 5, 10, 20], ["2", "5", "10", "20"])
        ax.set_yticks([1, 2, 5, 10, 20, 50], ["1", "2", "5", "10", "20", "50"])
        ax.xaxis.set_minor_locator(NullLocator())
        ax.yaxis.set_minor_locator(NullLocator())
        ax.set_title(title)
        ax.set_xlabel("allowed alarm passes per year")
    axes[0].set_ylabel("observed alarm passes per year")
    axes[0].text(5.2, 2.6, "dashed: observed = allowed", color=SOFT, fontsize=7, va="top")
    axes[1].legend(loc="lower right")
    save(fig, "audit")


def events() -> None:
    """Highest score near each source and the alarm threshold, last 180 days."""
    fig, axes = plt.subplots(2, 5, figsize=(7.2, 3.3), sharex=True, sharey=True)
    for j, (event, (area, mode, title)) in enumerate(EVENTS.items()):
        for i, (tag, colour) in enumerate((("", BLUE), ("_match", ORANGE))):
            z, ax = np.load(C.DATA / area / f"heldout_{event}_{mode}{tag}.npz", allow_pickle=True), axes[i, j]
            d = z["day"] - z["tf"]
            k = (d >= -180) & (d < 0)
            lv = z["level"][:, z["near"]].max(1)
            ok = k & np.isfinite(lv)
            ax.plot(d[k], z["thr5"][k], color=SOFT, linewidth=1.2, dashes=(5, 3))
            for part in np.split(np.flatnonzero(ok), np.flatnonzero(np.diff(d[ok]) >= 20) + 1):  # no line across a gap
                ax.plot(d[part], np.maximum(lv[part], 0), color=colour, linewidth=1.6)
            hit = ok & (lv > z["thr5"]) & (d >= -90)
            ax.scatter(d[hit], lv[hit], s=30, color=colour, edgecolor="white", linewidth=0.8, zorder=4, clip_on=False)
            ax.set_ylim(0, 20)
            ax.set_xticks([-150, -75, 0])
            ax.set_xlim(-185, 8)
            if i == 0:
                ax.set_title(title, fontsize=8)
    axes[0, 0].set_ylabel("motion score")
    axes[1, 0].set_ylabel("loss-of-match score")
    axes[0, 0].text(-176, 8.6, "alarm threshold", color=SOFT, fontsize=7)
    fig.supxlabel("days before failure", fontsize=8, color=SOFT, y=-0.02)
    fig.subplots_adjust(wspace=0.12, hspace=0.16)
    save(fig, "events")


def blatten() -> None:
    """Match with the reference at the source and in the whole scene, Blatten track 139."""
    a = C.load("blatten", heldout=True, ref=2024, kind="P")
    t = next(t for t in a.tracks if t.name == "R139")
    r0, c0 = a.rowcol(7.8410, 46.3990)
    rr, cc = np.indices(a.elev.shape)
    near, steep = np.hypot(rr - r0, cc - c0) * 0.3 <= 0.6, (a.elev >= 2000) & (a.slope >= 20)
    d = t.day - C.day("2025-05-28")
    k = np.flatnonzero(d < 0)
    m = np.stack([np.where(n > 0, p.max(-1) / np.maximum(n, 1), np.nan) for p, n in zip(t.sums[k], t.n[k], strict=True)])
    src, scene, new = np.nanmedian(m[:, near & steep], 1), np.nanmedian(m[:, steep], 1), t.sat[k] == "S1C"
    fig, ax = plt.subplots(figsize=(6.4, 2.8))
    for y in (0, 1, 2):
        ax.axvspan(-365.25 * y - 41, -365.25 * y + 110 if y else 0, color="#f3f3f3", linewidth=0, zorder=0)  # mid April to mid September
    for v, colour, label, mark in ((scene, AQUA, "all steep ground", "s"), (src, BLUE, "source (within 600 m)", "o")):
        ax.plot(d[k][~new], v[~new], color=colour, linewidth=1.8, zorder=2)
        ax.scatter(d[k][~new], v[~new], s=16, marker=mark, color=colour, edgecolor="white", linewidth=0.5, zorder=3, label=label)
        ax.scatter(d[k][new & (v > 0.3)], v[new & (v > 0.3)], s=26, marker=mark, facecolor="white", edgecolor=colour, linewidth=1.3, zorder=4)
    ax.scatter([], [], s=26, facecolor="white", edgecolor=SOFT, linewidth=1.3, label="Sentinel-1C")
    ax.set_ylim(0.4, 0.9)
    ax.set_xlim(-1035, 12)
    ax.set_xlabel("days before the collapse of 28 May 2025 (shaded: mid April to mid September)")
    ax.set_ylabel("match with the reference year")
    ax.legend(loc="lower left", ncols=3, bbox_to_anchor=(0, 1.0), borderaxespad=0.2)
    save(fig, "blatten")


def limits() -> None:
    """Share of simulated slips that raise an alarm before failure: every source, and all of them together."""
    fig, ax = plt.subplots(figsize=(4.6, 2.9))
    x, steps = np.arange(5), ("0.4", "1", "2", "4", "8")
    hits, total = np.zeros(5), 0
    for event, (_, mode, _) in EVENTS.items():
        r = read(f"at_source_{event}_{mode}")
        v = np.array([r[f"{s} m in 24 d"]["found"] for s in steps])
        n = r["positions_scored"]
        hits, total = hits + np.round(v * n), total + n
        ax.plot(x, v * 100, color="#c4c4c4", linewidth=1.2, zorder=2, label="one source" if event == "rasuwa" else None)
    share = hits / total * 100
    ax.plot(x, share, color=BLUE, linewidth=2.2, marker="o", markersize=6.5, markeredgecolor="white", markeredgewidth=0.9, zorder=3,
            label=f"all five sources ({total} positions)")
    for k in (2, 3, 4):
        ax.annotate(f"{hits[k]:.0f} of {total}", (x[k], share[k]), xytext=(8, -4), textcoords="offset points", fontsize=7.5, color=INK,
                    bbox={"facecolor": "white", "edgecolor": "none", "pad": 0.8, "alpha": 0.85}, zorder=5)
    ax.set_xticks(x, steps)
    ax.set_xlim(-0.2, 4.75)
    ax.set_yticks([0, 25, 50, 75, 100])
    ax.set_xlabel("true slip in the last 24 days (m)")
    ax.set_ylabel("simulated failures with an alarm (%)")
    ax.legend(loc="upper left")
    save(fig, "limits")


if __name__ == "__main__":
    P.MIN_CHIPS = 1
    for f in sys.argv[1:] or ("slices", "audit", "events", "blatten", "limits"):
        globals()[f]()
        print("figure", f)
