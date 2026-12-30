#!/usr/bin/env python3
"""Fetch the month's public numbers and write them as an UPDATES_JSON for build_feed.py.

Usage: python3 fetch.py LEVELS_CSV OUT_UPDATES_JSON

Index levels come from FRED, one series at a time, and the nowcast from the Federal Reserve Bank of Cleveland.
Standard library only.
"""
import csv
import datetime
import io
import json
import sys
import time
import urllib.request

FRED_URL = "https://fred.stlouisfed.org/graph/fredgraph.csv?id={}&cosd={}"
NOWCAST_URL = "https://www.clevelandfed.org/-/media/files/webcharts/inflationnowcasting/nowcast_month.json"
NOWCAST_SERIES = {
    "CPI Inflation": "cpi", "Core CPI Inflation": "core_cpi",
    "PCE Inflation": "pce", "Core PCE Inflation": "core_pce",
}
# Reference month: release day, from https://www.bls.gov/schedule/news_release/cpi.htm
RELEASES = {
    "2026-12": "2027-01-13", "2027-01": "2027-02-11", "2027-02": "2027-03-10", "2027-03": "2027-04-13",
    "2027-04": "2027-05-12", "2027-05": "2027-06-10", "2027-06": "2027-07-14", "2027-07": "2027-08-11",
    "2027-10": "2027-11-10", "2027-11": "2027-12-10",
}


def download(url):
    request = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) inflation-call-desk", "Accept": "*/*"})   # FRED hangs without it
    for attempt in range(1, 5):
        try:
            with urllib.request.urlopen(request, timeout=45) as response:
                return response.read().decode()
        except OSError as error:
            problem = error
            time.sleep(3 * attempt)
    sys.exit(f"{url} did not answer: {problem}. Nothing was written.")


def fetch_levels(path):
    """Every series in the levels file, for every month FRED has a value."""
    with open(path) as f:
        rows = list(csv.reader(f))
    first_month = rows[1][0]
    levels = {}
    for series in rows[0][1:]:
        for date, value in list(csv.reader(io.StringIO(download(FRED_URL.format(series, first_month)))))[1:]:
            if value not in ("", "."):
                levels.setdefault(date, {})[series] = float(value)
    return levels


def fetch_nowcast():
    """The latest nowcast for each of the two newest months, in percent month over month."""
    out = {}
    for chart in json.loads(download(NOWCAST_URL))[-2:]:
        labels = [c["label"] for c in chart["categories"][0]["category"] if c.get("label")]
        month, values = chart["chart"]["subcaption"], {}
        for line in chart["dataset"]:
            name = NOWCAST_SERIES.get(line["seriesname"])
            points = [(i, p["value"]) for i, p in enumerate(line["data"]) if p.get("value")]
            if name and points:
                last, value = points[-1]
                values[name] = round(float(value), 2)
                day = datetime.datetime.strptime(labels[last], "%m/%d")
                values["asOf"] = f"{day:%b} {day.day}"
        if any(name in values for name in NOWCAST_SERIES.values()):
            out[month] = values
    return out


def release_notes():
    notes = {}
    for month, date in RELEASES.items():
        reference, day = datetime.date.fromisoformat(month + "-01"), datetime.date.fromisoformat(date)
        notes[month] = f"{reference:%b} CPI due {day:%a %b} {day.day}"
    return notes


def main():
    levels_path, out_path = sys.argv[1:3]
    updates = {"levels": fetch_levels(levels_path), "nowcast": fetch_nowcast(), "releases": release_notes()}
    with open(out_path, "w") as f:
        json.dump(updates, f)
    print("levels through", max(updates["levels"]), "| nowcast", json.dumps(updates["nowcast"]))


if __name__ == "__main__":
    main()
