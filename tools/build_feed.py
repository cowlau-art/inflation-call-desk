#!/usr/bin/env python3
"""Build feed.json for the Inflation Call Desk page.

Usage:
  python3 build_feed.py LEVELS_CSV STATE_JSON OUT_FEED_JSON [UPDATES_JSON]

LEVELS_CSV   index levels, one row per month (observation_date + FRED series ids). Updated in place.
STATE_JSON   small persistent state: firstPrints, nowcast, releases, gas, consensus. Updated in place.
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
import csv
import datetime
import json
import math
import sys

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
# residual component -> (aggregate, named parts subtracted from it)
# "trans_resid" is split between the TRANS_RESID_ROWS, which share one m/m history.
RESID = {
    "energy_oth": ("energy", ["gasoline", "electricity", "gas_service"]),
    "goods_oth": ("core_goods", ["apparel", "new_veh", "used_veh", "med_goods"]),
    "shelter_oth": ("shelter", ["rent", "oer"]),
    "trans_resid": ("trans_svc", ["airfare", "mv_maint"]),
    "svc_oth": ("svc", ["shelter", "med_svc", "trans_svc"]),
}
TRANS_RESID_ROWS = ["mv_ins", "trans_oth"]
NON_CORE = {"food_home", "food_away", "gasoline", "energy_oth", "electricity", "gas_service"}
FIRST_PRINT_FROM = "2026-09"
UPDATE_KEYS = ("nowcast", "releases", "gas", "consensus")


def year_month(date):
    return date[:7]


def round4(value):
    return None if value is None else round(value, 4)


def load_levels(path):
    """Read the levels file as {date: {series: level or None}}."""
    with open(path) as f:
        rows = list(csv.DictReader(f))
    return {
        row["observation_date"]: {
            series: float(value) if value not in ("", None) else None
            for series, value in row.items() if series != "observation_date"
        }
        for row in rows
    }


def save_levels(path, levels):
    columns = sorted({series for row in levels.values() for series in row})
    with open(path, "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["observation_date"] + columns)
        for date in sorted(levels):
            row = levels[date]
            writer.writerow([date] + ["" if row.get(c) is None else f"{row[c]:.3f}" for c in columns])


def load_json(path):
    with open(path) as f:
        return json.load(f)


def save_json(path, data, **options):
    with open(path, "w") as f:
        json.dump(data, f, **options)


def merge_updates(levels, state, updates):
    """Merge the contents of UPDATES_JSON into levels and state, in place."""
    for date, values in (updates.get("levels") or {}).items():
        if len(date) == len("YYYY-MM"):
            date += "-01"
        levels.setdefault(date, {}).update({s: float(v) for s, v in values.items() if v is not None})
    for key in UPDATE_KEYS:
        for month, value in (updates.get(key) or {}).items():
            if isinstance(value, dict):
                state[key].setdefault(month, {}).update(value)
            else:
                state[key][month] = value


class IndexHistory:
    """Index levels by month position, with single-month gaps filled in memory only.

    Most CPI series have no October 2025 value. A one-month gap is read as the
    geometric midpoint of its neighbours and listed in `imputed`; the levels are not changed.
    """

    def __init__(self, levels):
        self.levels = levels
        self.dates = sorted(levels)
        self.series = sorted({s for row in levels.values() for s in row})
        self.imputed = {
            (s, self.dates[i])
            for s in self.series
            for i in range(1, len(self.dates) - 1)
            if self.published(s, i) is None
            and self.published(s, i - 1) is not None
            and self.published(s, i + 1) is not None
        }

    def published(self, series, i):
        return self.levels[self.dates[i]].get(series)

    def level(self, series, i):
        if (series, self.dates[i]) in self.imputed:
            return math.sqrt(self.published(series, i - 1) * self.published(series, i + 1))
        return self.published(series, i)

    def changes(self, series):
        """Month-over-month percent change for every month; None where it cannot be computed."""
        out = [None]
        for i in range(1, len(self.dates)):
            previous, current = self.level(series, i - 1), self.level(series, i)
            out.append(None if previous is None or current is None else (current / previous - 1) * 100)
        return out

    def weights(self, series, base_weight, base_i):
        """Relative importance rolled by relative price change from the base month."""
        base, base_all = self.level(series, base_i), self.level("CPIAUCSL", base_i)
        out = []
        for i in range(len(self.dates)):
            current, current_all = self.level(series, i), self.level("CPIAUCSL", i)
            if None in (current, base, current_all, base_all):
                out.append(None)
            else:
                out.append(base_weight * (current / base) / (current_all / base_all))
        return out


def fill_residuals(weights, changes, agg_weights, agg_changes):
    """Back the residual rows out of the published aggregates, in place."""
    base_weights = {c: w for c, _, w in COMPONENTS}
    all_weights = {**weights, **agg_weights}
    all_changes = {**changes, **agg_changes}
    for residual, (agg, parts) in RESID.items():
        targets = TRANS_RESID_ROWS if residual == "trans_resid" else [residual]
        base_total = sum(base_weights[t] for t in targets)
        for i in range(len(agg_weights[agg])):
            agg_weight = agg_weights[agg][i]
            part_weights = [all_weights[p][i] for p in parts]
            if agg_weight is None or None in part_weights:
                continue
            for t in targets:
                weights[t][i] = (agg_weight - sum(part_weights)) * (base_weights[t] / base_total)

            if i == 0:
                continue
            # The change over month i is weighted by relative importance at the end of month i - 1.
            prev_weight = agg_weights[agg][i - 1]
            prev_part_weights = [all_weights[p][i - 1] for p in parts]
            agg_change = agg_changes[agg][i]
            part_changes = [all_changes[p][i] for p in parts]
            if prev_weight is None or None in prev_part_weights or agg_change is None or None in part_changes:
                continue
            named = sum(w * x for w, x in zip(prev_part_weights, part_changes))
            for t in targets:
                changes[t][i] = (prev_weight * agg_change - named) / (prev_weight - sum(prev_part_weights))


def record_first_prints(first_prints, history, headline):
    """Record each month's first print once. Later vintages get revised, so never overwrite."""
    imputed_dates = {date for _, date in history.imputed}
    for i, date in enumerate(history.dates):
        month = year_month(date)
        if month < FIRST_PRINT_FROM or date in imputed_dates:
            continue
        new = {k: v[i] for k, v in headline.items() if v[i] is not None and k not in first_prints.get(month, {})}
        if new:
            first_prints.setdefault(month, {}).update(new)


def last_month_with(values, months):
    return max((m for m, v in zip(months, values) if v is not None), default=None)


def rebuilt_core_cpi(weights_now, changes, i):
    """Core CPI for month i rebuilt from the component rows, as a check on the published index."""
    core = {c: w for c, w in weights_now.items() if c not in NON_CORE}
    return sum(w * changes[c][i] for c, w in core.items() if changes[c][i] is not None) / sum(core.values())


def build_feed(levels, state):
    """Return the feed and the rebuilt core CPI check. Adds any new first prints to state."""
    history = IndexHistory(levels)
    months = [year_month(d) for d in history.dates]
    base_i = months.index(BASE)

    agg_weights = {a: history.weights(s, w, base_i) for a, (s, w) in AGG.items()}
    agg_changes = {a: history.changes(s) for a, (s, _) in AGG.items()}
    weights = {c: history.weights(s, w, base_i) if s else [None] * len(months) for c, s, w in COMPONENTS}
    changes = {c: history.changes(s) if s else [None] * len(months) for c, s, _ in COMPONENTS}
    fill_residuals(weights, changes, agg_weights, agg_changes)

    headline = {
        "core_cpi": [round4(v) for v in agg_changes["core"]],
        "cpi": [round4(v) for v in agg_changes["all"]],
        "core_pce": [round4(v) for v in history.changes("PCEPILFE")],
        "pce": [round4(v) for v in history.changes("PCEPI")],
    }
    record_first_prints(state["firstPrints"], history, headline)

    last_cpi = last_month_with(headline["core_cpi"], months)
    last_i = months.index(last_cpi)
    # BLS publishes every CPI series at once, so a hole here means the update was only partly entered.
    needed = {s for _, s, _ in COMPONENTS if s} | {s for s, _ in AGG.values()}
    missing = sorted(s for s in needed if history.level(s, last_i) is None)
    if missing:
        sys.exit(f"{last_cpi} has core CPI but no value for: {', '.join(missing)}. Nothing was written.")
    weights_now = {c: round(weights[c][last_i], 3) for c in weights}
    total = sum(weights_now.values())
    weights_now = {c: round(w * 100 / total, 3) for c, w in weights_now.items()}
    # A gap affects two changes: into the missing month and out of it.
    gap_positions = {history.dates.index(date) for _, date in history.imputed}
    imputed_months = sorted({months[j] for i in gap_positions for j in (i, i + 1)})
    feed = {
        "built": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "months": months,
        "lastCpiMonth": last_cpi,
        "lastPceMonth": last_month_with(headline["core_pce"], months),
        "imputedMonths": imputed_months,
        "components": {
            c: {"mm": [round4(v) for v in changes[c]], "w": [round4(v) for v in weights[c]], "resid": series is None}
            for c, series, _ in COMPONENTS
        },
        "weightsNow": weights_now,
        "headline": headline,
        "firstPrints": state["firstPrints"],
        "nowcast": state["nowcast"],
        "releases": state["releases"],
        "gas": state["gas"],
        "consensus": state["consensus"],
        "notes": "m/m computed from seasonally adjusted index levels (FRED). Residual rows and historical weights "
                 "are derived, not published. mv_ins and trans_oth share one residual history.",
    }
    return feed, rebuilt_core_cpi(weights_now, changes, last_i)


def main():
    if len(sys.argv) not in (4, 5):
        sys.exit(__doc__)
    levels_path, state_path, out_path = sys.argv[1:4]
    levels = load_levels(levels_path)
    state = load_json(state_path)
    for key in ("firstPrints", *UPDATE_KEYS):
        state.setdefault(key, {})
    if len(sys.argv) == 5:
        merge_updates(levels, state, load_json(sys.argv[4]))

    feed, rebuilt = build_feed(levels, state)
    save_json(out_path, feed, separators=(",", ":"))
    save_json(state_path, state, indent=1)
    save_levels(levels_path, levels)

    last_cpi = feed["lastCpiMonth"]
    published = feed["headline"]["core_cpi"][feed["months"].index(last_cpi)]
    print(f"built feed: {len(feed['months'])} months, last CPI {last_cpi}, last PCE {feed['lastPceMonth']}")
    print(f"check {last_cpi}: core CPI from index {published:.3f}, rebuilt from components {rebuilt:.3f}")
    print("first prints:", json.dumps(state["firstPrints"]))


if __name__ == "__main__":
    main()
