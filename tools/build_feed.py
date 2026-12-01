#!/usr/bin/env python3
"""Build feed.json for the Inflation Call Desk page.

Usage:
  python3 build_feed.py LEVELS_CSV STATE_JSON OUT_FEED_JSON [UPDATES_JSON]

LEVELS_CSV   index levels, one row per month (observation_date + FRED series ids). Updated in place.
STATE_JSON   small persistent state: firstPrints, nowcast, releases, gas, notes. Updated in place.
UPDATES_JSON optional, merged in before building:
  {
    "levels":   {"2026-11-01": {"CPILFESL": 340.712, "...": 0}},   # new or revised index levels
    "nowcast":  {"2026-12": {"cpi": 0.1, "core_cpi": 0.2, "pce": 0.2, "core_pce": 0.2, "asOf": "Dec 14"}},
    "releases": {"2026-12": "Dec CPI due Wed Jan 13"},
    "gas":      {"2026-12": {"nsaChange": -2.1, "asOf": "Dec 14", "source": "EIA weekly regular"}},
    "consensus":{"2026-12": {"core_cpi": 0.3, "cpi": 0.2}}
  }
Everything here is arithmetic on published index levels; no forecasts are made in this file.
"""
import csv, json, sys, math, datetime

BASE = "2026-09"  # month the relative-importance weights refer to
# component id -> (FRED series id or None for a residual, weight in BASE month)
COMPONENTS = [
    ("food_home", "CUSR0000SAF11", 8.162), ("food_away", "CUSR0000SEFV", 5.285),
    ("gasoline", "CUSR0000SETB01", 4.080), ("energy_oth", None, 0.323),
    ("electricity", "CUSR0000SEHF01", 2.513), ("gas_service", "CUSR0000SEHF02", 0.732),
    ("apparel", "CPIAPPSL", 2.489), ("new_veh", "CUSR0000SETA01", 3.729), ("used_veh", "CUSR0000SETA02", 2.670),
    ("med_goods", "CUSR0000SAM1", 1.378), ("goods_oth", None, 8.541),
    ("rent", "CUSR0000SEHA", 7.707), ("oer", "CUSR0000SEHC", 25.853), ("shelter_oth", None, 1.678),
    ("med_svc", "CUSR0000SAM2", 6.813), ("mv_ins", None, 2.510), ("airfare", "CUSR0000SETG01", 1.055),
    ("mv_maint", "CUSR0000SETD", 1.065), ("trans_oth", None, 1.626), ("svc_oth", None, 11.791),
]
# aggregate -> (series, weight in BASE month)
AGG = {
    "all": ("CPIAUCSL", 100.0), "core": ("CPILFESL", 78.905), "energy": ("CPIENGSL", 7.649),
    "core_goods": ("CUSR0000SACL1E", 18.807), "shelter": ("CUSR0000SAH1", 35.238),
    "trans_svc": ("CUSR0000SAS4", 6.256), "svc": ("CUSR0000SASLE", 60.098),
}
# residual component(s) -> (aggregate, named parts subtracted from it)
RESID = {
    "energy_oth": ("energy", ["gasoline", "electricity", "gas_service"]),
    "goods_oth": ("core_goods", ["apparel", "new_veh", "used_veh", "med_goods"]),
    "shelter_oth": ("shelter", ["rent", "oer"]),
    "trans_resid": ("trans_svc", ["airfare", "mv_maint"]),   # motor vehicle insurance + other transport, jointly
    "svc_oth": ("svc", ["shelter", "med_svc", "trans_svc"]),
}
FIRST_PRINT_FROM = "2026-09"


def ym(d): return d[:7]

def load_levels(path):
    with open(path) as f:
        rows = list(csv.DictReader(f))
    return {r["observation_date"]: {k: (float(v) if v not in ("", None) else None) for k, v in r.items() if k != "observation_date"} for r in rows}

def save_levels(path, lv):
    cols = sorted({k for r in lv.values() for k in r})
    with open(path, "w", newline="") as f:
        w = csv.writer(f); w.writerow(["observation_date"] + cols)
        for d in sorted(lv):
            w.writerow([d] + ["" if lv[d].get(c) is None else f"{lv[d][c]:.3f}" for c in cols])

def main():
    levels_path, state_path, out_path = sys.argv[1:4]
    lv = load_levels(levels_path)
    state = json.load(open(state_path))
    for k in ("firstPrints", "nowcast", "releases", "gas", "consensus"):
        state.setdefault(k, {})
    if len(sys.argv) > 4:
        up = json.load(open(sys.argv[4]))
        for d, vals in (up.get("levels") or {}).items():
            if len(d) == 7: d += "-01"
            lv.setdefault(d, {}).update({k: float(v) for k, v in vals.items() if v is not None})
        for k in ("nowcast", "releases", "gas", "consensus"):
            for m, v in (up.get(k) or {}).items():
                if isinstance(v, dict): state[k].setdefault(m, {}).update(v)
                else: state[k][m] = v
    dates = sorted(lv)
    series = sorted({k for r in lv.values() for k in r})

    # Fill single-month gaps (Oct 2025: BLS collected no prices) with the geometric midpoint; flag them.
    imputed = set()
    for s in series:
        for i in range(1, len(dates) - 1):
            a, b, c = (lv[dates[j]].get(s) for j in (i - 1, i, i + 1))
            if b is None and a is not None and c is not None:
                lv[dates[i]][s] = None  # keep the file honest; impute only in memory
                imputed.add((s, dates[i]))
    def level(s, i):
        v = lv[dates[i]].get(s)
        if v is None and (s, dates[i]) in imputed:
            return math.sqrt(lv[dates[i - 1]][s] * lv[dates[i + 1]][s])
        return v
    def mm(s, i):
        if i == 0: return None
        a, b = level(s, i - 1), level(s, i)
        return None if a is None or b is None else (b / a - 1) * 100

    base_i = next(i for i, d in enumerate(dates) if ym(d) == BASE)
    def w_series(s, w_base, i):
        """Relative importance rolled by relative price change from the base month."""
        a, b, A, B = level(s, i), level(s, base_i), level("CPIAUCSL", i), level("CPIAUCSL", base_i)
        if None in (a, b, A, B): return None
        return w_base * (a / b) / (A / B)

    comp_series = {c: s for c, s, _ in COMPONENTS}
    comp_w = {c: w for c, _, w in COMPONENTS}
    n = len(dates)
    W = {c: [None] * n for c in comp_w}; X = {c: [None] * n for c in comp_w}
    aggW = {a: [w_series(s, w, i) for i in range(n)] for a, (s, w) in AGG.items()}
    aggX = {a: [mm(s, i) for i in range(n)] for a, (s, _) in AGG.items()}
    for c, s, w in COMPONENTS:
        if s:
            W[c] = [w_series(s, w, i) for i in range(n)]
            X[c] = [mm(s, i) for i in range(n)]
    def part(name, i, what):
        if name in AGG: return (aggW if what == "w" else aggX)[name][i]
        return (W if what == "w" else X)[name][i]
    for r, (agg, parts) in RESID.items():
        targets = ["mv_ins", "trans_oth"] if r == "trans_resid" else [r]
        for i in range(n):
            wa = aggW[agg][i]; ws = [part(p, i, "w") for p in parts]
            if wa is None or None in ws: continue
            wres = wa - sum(ws)
            share = [comp_w[t] / sum(comp_w[x] for x in targets) for t in targets]
            for t, sh in zip(targets, share): W[t][i] = wres * sh
            if i == 0: continue
            wa0 = aggW[agg][i - 1]; ws0 = [part(p, i - 1, "w") for p in parts]
            xa = aggX[agg][i]; xs = [part(p, i, "x") for p in parts]
            if wa0 is None or None in ws0 or xa is None or None in xs: continue
            xres = (wa0 * xa - sum(a * b for a, b in zip(ws0, xs))) / (wa0 - sum(ws0))
            for t in targets: X[t][i] = xres

    months = [ym(d) for d in dates]
    r3 = lambda v: None if v is None else round(v, 4)
    headline = {
        "core_cpi": [r3(v) for v in aggX["core"]],
        "cpi": [r3(v) for v in aggX["all"]],
        "core_pce": [r3(mm("PCEPILFE", i)) if "PCEPILFE" in series else None for i in range(n)],
        "pce": [r3(mm("PCEPI", i)) if "PCEPI" in series else None for i in range(n)],
    }
    # First prints: recorded once, never overwritten (later vintages get revised).
    for i, m in enumerate(months):
        if m < FIRST_PRINT_FROM: continue
        fp = state["firstPrints"].setdefault(m, {})
        for k, arr in headline.items():
            if arr[i] is not None and k not in fp and not any((s, dates[i]) in imputed for s in series):
                fp[k] = arr[i]
        if not fp: del state["firstPrints"][m]

    last_cpi = max(m for i, m in enumerate(months) if headline["core_cpi"][i] is not None)
    last_pce = max((m for i, m in enumerate(months) if headline["core_pce"][i] is not None), default=None)
    li = months.index(last_cpi)
    feed = {
        "built": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "months": months, "lastCpiMonth": last_cpi, "lastPceMonth": last_pce,
        "imputedMonths": sorted({ym(d) for _, d in imputed} | {months[months.index(ym(d)) + 1] for _, d in imputed}),
        "components": {c: {"mm": [r3(v) for v in X[c]], "w": [r3(v) for v in W[c]], "resid": comp_series[c] is None} for c in comp_w},
        "weightsNow": {c: round(W[c][li], 3) for c in comp_w},
        "headline": headline,
        "firstPrints": state["firstPrints"], "nowcast": state["nowcast"], "releases": state["releases"],
        "gas": state["gas"], "consensus": state["consensus"],
        "notes": "m/m computed from seasonally adjusted index levels (FRED). Residual rows and historical weights are derived, not published. mv_ins and trans_oth share one residual history.",
    }
    tot = sum(feed["weightsNow"].values())
    feed["weightsNow"] = {c: round(v * 100 / tot, 3) for c, v in feed["weightsNow"].items()}
    json.dump(feed, open(out_path, "w"), separators=(",", ":"))
    json.dump(state, open(state_path, "w"), indent=1)
    save_levels(levels_path, lv)
    core_w = sum(v for c, v in feed["weightsNow"].items() if c not in ("food_home", "food_away", "gasoline", "energy_oth", "electricity", "gas_service"))
    chk = sum(feed["weightsNow"][c] * X[c][li] for c in comp_w if c not in ("food_home", "food_away", "gasoline", "energy_oth", "electricity", "gas_service") and X[c][li] is not None) / core_w
    print(f"built feed: {len(months)} months, last CPI {last_cpi}, last PCE {last_pce}")
    print(f"check {last_cpi}: core CPI from index {headline['core_cpi'][li]:.3f}, rebuilt from components {chk:.3f}")
    print("first prints:", json.dumps(state["firstPrints"]))

if __name__ == "__main__":
    main()
