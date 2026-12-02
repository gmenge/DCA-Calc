#!/usr/bin/env python3
"""Refresh data/btc.csv and data/gold.csv with the latest daily closes.

Standard library only, so it runs on a bare GitHub Actions runner.

Sources
  Bitcoin  Coin Metrics community API, PriceUSD (daily, from 2010-07-18)
           fallback: Coinbase Exchange public candles (recent days only)
  Gold     Yahoo Finance chart API, COMEX gold futures GC=F (daily, from 2000-08-30)
           monthly history before that: github.com/datasets/gold-prices (from 1833)

Behaviour
  * The first run (or any run where a file is missing or only holds the weekly
    seed) downloads the full daily history. Later runs fetch the last few weeks
    and merge them in, so a source hiccup never wipes older data.
  * If a source fails, that file is left untouched and the script still exits 0,
    so one flaky API doesn't block the other asset or the site deploy.
    Set STRICT=1 to make any failure exit non-zero.
"""
from __future__ import annotations

import csv
import datetime as dt
import io
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
UA = "Mozilla/5.0 (compatible; dca-price-updater/1.0; +https://github.com)"
RECENT_DAYS = 45            # how far back an incremental run re-fetches
DAILY_ROWS_FOR_FULL = 3000  # fewer daily rows than this => treat as seed, refetch everything
GOLD_DAILY_START = dt.date(2000, 8, 30)


# ---------------------------------------------------------------- helpers
def log(msg: str) -> None:
    print(msg, flush=True)


def get(url: str, tries: int = 4, timeout: int = 60) -> bytes:
    last: Exception | None = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            last = e
            wait = 5 * (i + 1)
            log(f"  attempt {i + 1} failed for {url.split('?')[0]}: {e}; retrying in {wait}s")
            time.sleep(wait)
    raise RuntimeError(f"giving up on {url}: {last}")


def get_json(url: str) -> dict:
    return json.loads(get(url).decode("utf-8"))


def read_csv(path: Path) -> dict[str, float]:
    if not path.exists():
        return {}
    out: dict[str, float] = {}
    with path.open(newline="") as f:
        for row in csv.DictReader(f):
            try:
                v = float(row["close"])
            except (KeyError, ValueError):
                continue
            if v > 0:
                out[row["date"]] = v
    return out


def fmt(v: float) -> str:
    if v >= 100:
        return f"{v:.2f}"
    return f"{v:.6g}"


def write_csv(path: Path, rows: dict[str, float]) -> None:
    tmp = path.with_suffix(".tmp")
    with tmp.open("w", newline="") as f:
        f.write("date,close\n")
        for d in sorted(rows):
            f.write(f"{d},{fmt(rows[d])}\n")
    tmp.replace(path)


def merge(existing: dict[str, float], new: dict[str, float], replace_span: bool) -> dict[str, float]:
    """Overlay new rows. With replace_span, drop old rows inside the new data's
    date range first (removes weekly seed rows that fall on non-trading days)."""
    if not new:
        return existing
    out = dict(existing)
    if replace_span:
        lo, hi = min(new), max(new)
        out = {d: v for d, v in out.items() if not (lo <= d <= hi)}
    out.update(new)
    return out


def sane(new: dict[str, float], name: str) -> None:
    if not new:
        raise RuntimeError(f"{name}: source returned no rows")
    bad = [d for d, v in new.items() if not (v > 0)]
    if bad:
        raise RuntimeError(f"{name}: non-positive prices on {bad[:3]}")


def daily_rows_since(rows: dict[str, float], since: str) -> int:
    return sum(1 for d in rows if d >= since)


# ---------------------------------------------------------------- bitcoin
def btc_coinmetrics(start: dt.date) -> dict[str, float]:
    url = ("https://community-api.coinmetrics.io/v4/timeseries/asset-metrics"
           f"?assets=btc&metrics=PriceUSD&frequency=1d&page_size=10000&start_time={start.isoformat()}")
    out: dict[str, float] = {}
    while url:
        j = get_json(url)
        for r in j.get("data", []):
            p = r.get("PriceUSD")
            if p is not None:
                out[r["time"][:10]] = float(p)
        url = j.get("next_page_url")
    return out


def btc_coinbase(start: dt.date) -> dict[str, float]:
    out: dict[str, float] = {}
    s = max(start, dt.date.today() - dt.timedelta(days=290))
    end = dt.date.today() + dt.timedelta(days=1)
    url = ("https://api.exchange.coinbase.com/products/BTC-USD/candles?granularity=86400"
           f"&start={s.isoformat()}T00:00:00Z&end={end.isoformat()}T00:00:00Z")
    for c in get_json_list(url):
        out[dt.datetime.fromtimestamp(c[0], dt.timezone.utc).date().isoformat()] = float(c[4])
    return out


def get_json_list(url: str) -> list:
    return json.loads(get(url).decode("utf-8"))


def update_btc() -> bool:
    path = DATA / "btc.csv"
    rows = read_csv(path)
    full = daily_rows_since(rows, "2010-07-18") < DAILY_ROWS_FOR_FULL
    start = dt.date(2010, 1, 1) if full else dt.date.today() - dt.timedelta(days=RECENT_DAYS)
    log(f"Bitcoin: {'full history' if full else 'recent'} from {start}")
    try:
        new = btc_coinmetrics(start)
        sane(new, "coinmetrics")
        src = "Coin Metrics"
    except Exception as e:  # noqa: BLE001
        log(f"  Coin Metrics failed: {e}")
        if full:
            raise
        new = btc_coinbase(start)
        sane(new, "coinbase")
        src = "Coinbase"
    rows = merge(rows, new, replace_span=full)
    write_csv(path, rows)
    log(f"  {src}: {len(new)} rows fetched, latest {max(new)} = {new[max(new)]:.2f}; file has {len(rows)} rows")
    return True


# ---------------------------------------------------------------- gold
def gold_yahoo(start: dt.date) -> dict[str, float]:
    p1 = int(dt.datetime.combine(start, dt.time(), dt.timezone.utc).timestamp())
    p2 = int(time.time()) + 86400
    out: dict[str, float] = {}
    for host in ("query1", "query2"):
        try:
            j = get_json(f"https://{host}.finance.yahoo.com/v8/finance/chart/GC=F"
                         f"?interval=1d&period1={p1}&period2={p2}")
            break
        except Exception as e:  # noqa: BLE001
            log(f"  Yahoo {host} failed: {e}")
    else:
        raise RuntimeError("Yahoo Finance unavailable")
    res = j["chart"]["result"][0]
    off = int(res.get("meta", {}).get("gmtoffset", 0))
    closes = res["indicators"]["quote"][0]["close"]
    for t, c in zip(res.get("timestamp", []), closes):
        if c is None:
            continue
        d = dt.datetime.fromtimestamp(t + off, dt.timezone.utc).date()
        out[d.isoformat()] = float(c)
    return out


def gold_monthly_history() -> dict[str, float]:
    raw = get("https://raw.githubusercontent.com/datasets/gold-prices/main/data/monthly.csv").decode()
    out: dict[str, float] = {}
    for row in csv.DictReader(io.StringIO(raw)):
        d = f"{row['Date']}-01"
        if d < GOLD_DAILY_START.isoformat():
            out[d] = float(row["Price"])
    return out


def update_gold() -> bool:
    path = DATA / "gold.csv"
    rows = read_csv(path)
    if not any(d < "1900-01-01" for d in rows):
        log("Gold: adding monthly history 1833–2000")
        try:
            rows = merge(rows, gold_monthly_history(), replace_span=False)
        except Exception as e:  # noqa: BLE001
            log(f"  monthly history failed (kept going): {e}")
    full = daily_rows_since(rows, GOLD_DAILY_START.isoformat()) < DAILY_ROWS_FOR_FULL
    start = GOLD_DAILY_START if full else dt.date.today() - dt.timedelta(days=RECENT_DAYS)
    log(f"Gold: {'full daily history' if full else 'recent'} from {start}")
    new = gold_yahoo(start)
    sane(new, "yahoo")
    rows = merge(rows, new, replace_span=full)
    write_csv(path, rows)
    log(f"  Yahoo: {len(new)} rows fetched, latest {max(new)} = {new[max(new)]:.2f}; file has {len(rows)} rows")
    return True


# ---------------------------------------------------------------- main
def main() -> int:
    DATA.mkdir(exist_ok=True)
    failures = 0
    for name, fn in (("bitcoin", update_btc), ("gold", update_gold)):
        try:
            fn()
        except Exception as e:  # noqa: BLE001
            failures += 1
            log(f"::warning::{name} update failed, keeping existing data: {e}")
    if failures == 2 or (failures and os.environ.get("STRICT") == "1"):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
