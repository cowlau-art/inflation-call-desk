# Inflation Call Desk

A one-page worksheet for making a monthly U.S. inflation call (CPI and PCE, headline and core) from the components up, and then keeping an honest record of how those calls did against the first print.

![Build the call](docs/call.png)

## The problem

Most inflation "calls" are a single number with no trail behind it. I wanted a place to build the number from public data: go through CPI row by row, add it up, bridge to PCE, compare with consensus and the Cleveland Fed nowcast, and score the result once the data is out. Logged calls keep their misses unless you delete or replace them.

## What it does

- **Build the call.** Twenty CPI component rows with BLS relative-importance weights. Each row starts at a trend default (flat for gasoline and other fuels) and shows its last three prints; you overwrite the ones you have a view on. The page adds them up to headline, core, core goods, shelter and supercore, and shows how far the unrounded call sits from a rounding edge.
- **Helpers.** Small converters for the rows with an outside driver: gasoline (retail price change plus seasonal adjustment) and portfolio management for PCE (stock index change times a pass-through you enter).
- **Bridge to PCE.** Core PCE from the same CPI reads where BEA uses CPI prices, plus the PPI- and BEA-sourced pieces CPI does not see. Three ways to turn that into a call, each shown with its historical miss.
- **Against the field.** Your call beside consensus and the Cleveland Fed nowcast, in basis points.
- **Record.** Every logged call scored against the first print: average miss, bias, share of rounded prints right, and how often the call was closer than consensus and the nowcast. First prints are stored from September 2026, once each, and never overwritten by revisions. A first print here is the change computed from the first index levels the build script is given for that month.
- **Path.** Run rates (3 and 6 months annualized, year over year) for each measure and the main pieces of core CPI, and a year-over-year projection to December 2027 under a monthly pace you set. History is held fixed, so base effects are exact.

![Path](docs/path.png)

## How it works

```
feed/levels.csv      monthly index levels, one column per FRED series
feed/state.json      first prints, nowcast, release dates, gasoline, consensus
tools/fetch.py       collects new numbers from FRED and the Cleveland Fed
tools/build_feed.py  merges updates into the two files above and writes feed.json
feed.json            everything the page reads: m/m history, rolled weights, first prints
index.html           the page: model, views and charts in one file, no build step
```

`build_feed.py` does arithmetic on published index levels and nothing else. It computes month-over-month changes, rolls the relative-importance weights forward by relative price change (the way BLS does between reweightings), and backs out the "other" rows as residuals of the published aggregates so the rows sum to 100. It prints a check line comparing core CPI from the index with core CPI rebuilt from the components; the two should agree within a few hundredths.

The page computes trend defaults and two backtests from `feed.json` in the browser: the component defaults against naive forecasts of core CPI, and the PCE bridge against actual core PCE.

Calls and drafts are saved in the browser's local storage when the page is served as a plain static site.

## Run it

```
python3 -m http.server 8000
# open http://localhost:8000
```

A scheduled workflow does this every weekday morning: `tools/fetch.py` collects new index levels from FRED and the Cleveland Fed nowcast, and the feed is rebuilt if a number changed. Consensus and gasoline are still entered by hand.

To add a month of data yourself, write an `updates.json` in the format given at the top of `tools/build_feed.py`, then:

```
python3 tools/build_feed.py feed/levels.csv feed/state.json feed.json updates.json
```

## Stack

Plain HTML, CSS and JavaScript in a single file, with inline SVG charts. Python 3 standard library for the data build. Nothing to install; the page loads its fonts from Google Fonts.

## Data

Everything here is free and public. The page uses no paid research, data or models.

Index levels are seasonally adjusted CPI series from the U.S. Bureau of Labor Statistics and PCE price indexes from the U.S. Bureau of Economic Analysis, retrieved through FRED (Federal Reserve Bank of St. Louis). Nowcasts are from the Federal Reserve Bank of Cleveland. The bridge from CPI to PCE follows the approach the Federal Reserve Bank of Chicago published for [Flash PCE](https://www.chicagofed.org/publications/chicago-fed-letter/2026/529). Most CPI series have no October 2025 value. Those gaps are interpolated in memory and the affected months flagged in `feed.json`; the levels file keeps the blanks.

## What I learned

- Trend defaults for the components are no better at forecasting core CPI than core CPI's own 12-month average. A bottom-up call only earns its keep on the rows where there is outside information: gasoline, airfares, insurance filings, rents.
- Scoring against the first print matters. Published history gets revised, so scoring against current data would change the score of a call after the fact.
- A year-over-year rate twelve months out depends only on the twelve monthly changes in between, so a path forecast is really a claim about monthly pace.

This is a forecasting worksheet, not investment advice.
