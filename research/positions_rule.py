"""Protocol 3 (PROTOCOL_POSITIONS.md): choose the limit for rejecting pairs across a position change, then test it once.

    python research/positions_rule.py choose     # development areas only
    python research/positions_rule.py test       # Khumbu 2026 and Lhende 2022 - 2025, with the limit chosen before
"""

from __future__ import annotations

import json
import math
import sys
from datetime import date

import common as C
import numpy as np
from scipy.stats import rankdata

DEV = {"blatten": ("2022-01-01", "2025-06-01"), "scerscen": ("2022-01-01", "2025-01-01"), "brienz": ("2020-01-01", "2024-01-01"),
       "chamoli": ("2019-01-01", "2022-01-01"), "khumbu": ("2022-01-01", "2026-01-01")}
TEST = {"khumbu": ("2026-01-01", "2027-01-01"), "lhende": ("2022-01-01", "2026-01-01")}
MAX_GAP_DAYS, MIN_CELLS = 200, 30


def labelled(area: str, start: str, end: str) -> list[dict]:
    """q and label of every pair: artificial (its map is reversed elsewhere), clean, or neither."""
    pairs = [p for p in json.loads((C.DATA / area / "position_pairs.json").read_text()) if start <= p["from"] and p["to"] < end]
    out = []
    for key in sorted({(p["track"], p["sat"]) for p in pairs}):
        ps = [p for p in pairs if (p["track"], p["sat"]) == key]
        cells = sorted({c for p in ps for c in p["cells"]})
        col = {c: k for k, c in enumerate(cells)}
        d, se = np.full((len(ps), len(cells)), np.nan), np.full((len(ps), len(cells)), np.nan)
        for i, p in enumerate(ps):
            for c, (v, s) in p["cells"].items():
                d[i, col[c]], se[i, col[c]] = v, s
        days = [(date.fromisoformat(p["from"]), date.fromisoformat(p["to"])) for p in ps]
        for i, p in enumerate(ps):
            rho = []
            for j, q in enumerate(ps):
                if {p["from"], p["to"]} & {q["from"], q["to"]}:
                    continue
                if max(abs((a - b).days) for a in days[i] for b in days[j]) >= MAX_GAP_DAYS:
                    continue
                ok = np.isfinite(d[i]) & np.isfinite(d[j])
                if ok.sum() >= MIN_CELLS:
                    rho.append(float(np.corrcoef(rankdata(d[i][ok]), rankdata(d[j][ok]))[0, 1]))
            v = d[i][np.isfinite(d[i])]
            spread = 1.4826 * float(np.median(np.abs(v - np.median(v))))
            label = None
            if rho:
                label = "artificial" if min(rho) < -0.5 else "clean" if min(rho) >= -0.3 and max(rho) <= 0.5 else None
            out.append({"area": area, "track": p["track"], "sat": p["sat"], "from": p["from"], "to": p["to"],
                        "q": spread / float(np.nanmedian(se[i])), "spread_m": round(spread, 2), "label": label, "compared": len(rho)})
    return out


def summary(rows: list[dict], limit: float) -> dict:
    s = {}
    for label in ("artificial", "clean", None):
        q = np.array([r["q"] for r in rows if r["label"] == label])
        s[str(label)] = {"pairs": len(q), "rejected": int((q > limit).sum()),
                         "q_quartiles": np.percentile(q, [25, 50, 75]).round(2).tolist() if len(q) else None}
    return s


def main(step: str) -> None:
    path = C.ROOT / "research" / "results" / "positions_rule.json"
    if step == "choose":
        rows = [r for area, (a, b) in DEV.items() for r in labelled(area, a, b)]
        clean = np.array([r["q"] for r in rows if r["label"] == "clean"])
        limit = math.ceil(float(np.quantile(clean, 0.95)) * 10) / 10
        out = {"limit": limit, "development": {area: summary([r for r in rows if r["area"] == area], limit) for area in DEV},
               "development_all": summary(rows, limit)}
    else:
        out = json.loads(path.read_text())
        limit, tests = out["limit"], {}
        rows = [r for area, (a, b) in TEST.items() for r in labelled(area, a, b)]
        for area in TEST:
            tests[area] = summary([r for r in rows if r["area"] == area], limit)
        both = summary(rows, limit)
        n = both["artificial"]["pairs"]
        out |= {"test": tests, "test_all": both}
        if n < 10:
            out["verdict"] = "not testable"
        else:
            hit, lost = both["artificial"]["rejected"] / n, both["clean"]["rejected"] / max(both["clean"]["pairs"], 1)
            out["verdict"] = "adopted" if hit >= 0.70 and lost <= 0.15 else "failed"
    C.save_json(out, "positions_rule")
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main(sys.argv[1])
