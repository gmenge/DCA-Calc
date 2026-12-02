#!/usr/bin/env python3
"""Refresh price data for every asset listed in assets.json.

Standard library only, so it runs on a bare GitHub Actions runner.

Outputs (in data/)
  <id>.csv      date,close — one row per day (gold: monthly before 2000-08-30)
  index.json    asset list for the page: name, symbol, first/last date, last close
  latest.json   most recent intraday price per asset (hourly), not committed

Sources
  Crypto  Coin Metrics community API (no key)
            daily history: PriceUSD
            latest price:  ReferenceRateUSD at 1h frequency
  Gold    Yahoo Finance chart API, COMEX gold futures GC=F (daily from 2000-08-30,
          plus the live price in the response metadata)
          monthly history 1833-2000: github.com/datasets/gold-prices

Behaviour
  * An asset with no CSV yet (or only a sparse seed) gets its full history.
    Otherwise only the last few weeks are re-fetched and merged in.
  * A failing source leaves that asset's file untouched; the run fails only
    when nothing could be updated. Set STRICT=1 to fail on any error.
  * Coin Metrics community allows 10 requests per 6 seconds per IP; a normal
    run makes 2 requests to it, a first full run about 10, spaced out.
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
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
ASSETS_FILE = ROOT / "assets.json"
UA = "Mozilla/5.0 (compatible; dca-calc-price-updater/2.0)"
CM = "https://community-api.coinmetrics.io/v4"
RECENT_DAYS = 45
GOLD_DAILY_START = dt.date(2000, 8, 30)
CM_PAUSE = 0.8  # seconds between Coin Metrics requests (limit: 10 per 6 s)


# ---------------------------------------------------------------- helpers
def log(msg: str) -> None:
    print(msg, flush=True)


def get(url: str, tries: int = 4, timeout: int = 90) -> bytes:
    last: Exception | None = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            last = e
            if e.code not in (429, 500, 502, 503, 504):
                break
            wait = int(e.headers.get("Retry-After") or 0) or 8 * (i + 1)
            log(f"  HTTP {e.code} from {url.split('?')[0]}; waiting {wait}s")
            time.sleep(wait)
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            last = e
            log(f"  {e} from {url.split('?')[0]}; retrying")
            time.sleep(5 * (i + 1))
    raise RuntimeError(f"request failed: {url.split('?')[0]}: {last}")


def get_json(url: str):
    return json.loads(get(url).decode("utf-8"))


def read_csv(path: Path) -> dict[str, float]:
    if not path.exists():
        return {}
    out: dict[str, float] = {}
    with path.open(newline="") as f:
        for row in csv.DictReader(f):
            try:
                v = float(row["close"])
            except (KeyError, ValueError, TypeError):
                continue
            if v > 0:
                out[row["date"]] = v
    return out


def fmt(v: float) -> str:
    return f"{v:.2f}" if v >= 100 else f"{v:.6g}"


def write_csv(path: Path, rows: dict[str, float]) -> None:
    tmp = path.with_suffix(".tmp")
    with tmp.open("w", newline="") as f:
        f.write("date,close\n")
        for d in sorted(rows):
            f.write(f"{d},{fmt(rows[d])}\n")
    tmp.replace(path)


def merge(existing: dict[str, float], new: dict[str, float], replace_span: bool) -> dict[str, float]:
    """Overlay new rows. With replace_span, first drop old rows inside the new
    data's date range (clears sparse seed rows)."""
    if not new:
        return existing
    out = dict(existing)
    if replace_span:
        lo, hi = min(new), max(new)
        out = {d: v for d, v in out.items() if not (lo <= d <= hi)}
    out.update(new)
    return out


def is_sparse(rows: dict[str, float], since: str | None = None, min_ratio: float = 0.9) -> bool:
    """True when the file is missing or holds far fewer rows than days covered."""
    ds = sorted(d for d in rows if since is None or d >= since)
    if len(ds) < 30:
        return True
    span = (dt.date.fromisoformat(ds[-1]) - dt.date.fromisoformat(ds[0])).days + 1
    return len(ds) / span < min_ratio


def iso_now() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


# ---------------------------------------------------------------- Coin Metrics
def cm_series(cm_ids: list[str], metric: str, frequency: str, start: str) -> dict[str, dict[str, float]]:
    """Fetch one metric for several assets, following pagination."""
    out: dict[str, dict[str, float]] = {a: {} for a in cm_ids}
    q = urllib.parse.urlencode({
        "assets": ",".join(cm_ids), "metrics": metric, "frequency": frequency,
        "start_time": start, "page_size": 10000, "ignore_unsupported_errors": "true",
    })
    url: str | None = f"{CM}/timeseries/asset-metrics?{q}"
    while url:
        j = get_json(url)
        for r in j.get("data", []):
            v = r.get(metric)
            if v is not None and r.get("asset") in out:
                out[r["asset"]][r["time"]] = float(v)
        url = j.get("next_page_url")
        if url:
            time.sleep(CM_PAUSE)
    return out


def update_crypto(assets: list[dict], latest: dict) -> list[str]:
    done: list[str] = []
    if not assets:
        return done
    files = {a["id"]: read_csv(DATA / f"{a['id']}.csv") for a in assets}
    full = [a for a in assets if is_sparse(files[a["id"]])]
    recent = [a for a in assets if a not in full]
    groups = []
    if full:
        groups.append((full, "2009-01-01", True))
    if recent:
        groups.append((recent, (dt.date.today() - dt.timedelta(days=RECENT_DAYS)).isoformat(), False))
    for group, start, is_full in groups:
        ids = [a["cm"] for a in group]
        log(f"Coin Metrics daily ({'full history' if is_full else 'recent'}): {', '.join(ids)}")
        try:
            series = cm_series(ids, "PriceUSD", "1d", start)
        except Exception as e:  # noqa: BLE001
            log(f"::warning::Coin Metrics daily prices failed: {e}")
            continue
        for a in group:
            new = {t[:10]: v for t, v in series.get(a["cm"], {}).items() if v > 0}
            if not new:
                log(f"::warning::{a['id']}: no daily prices returned")
                continue
            rows = merge(files[a["id"]], new, replace_span=is_full)
            write_csv(DATA / f"{a['id']}.csv", rows)
            files[a["id"]] = rows
            done.append(a["id"])
            log(f"  {a['id']}: +{len(new)} rows, latest {max(new)}; file has {len(rows)} rows")
        time.sleep(CM_PAUSE)

    # intraday: hourly reference rate for the last few hours
    try:
        start = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=6)).strftime("%Y-%m-%dT%H:%M:%SZ")
        series = cm_series([a["cm"] for a in assets], "ReferenceRateUSD", "1h", start)
        for a in assets:
            pts = series.get(a["cm"]) or {}
            if pts:
                t = max(pts)
                latest[a["id"]] = {"price": pts[t], "time": t[:19] + "Z"}
        log(f"Coin Metrics hourly: latest price for {sum(1 for a in assets if a['id'] in latest)} assets")
    except Exception as e:  # noqa: BLE001
        log(f"::warning::Coin Metrics hourly prices failed: {e}")
    return done


# ---------------------------------------------------------------- gold
def yahoo_chart(ticker: str, start: dt.date) -> dict:
    p1 = int(dt.datetime.combine(start, dt.time(), dt.timezone.utc).timestamp())
    p2 = int(time.time()) + 86400
    sym = urllib.parse.quote(ticker)
    last: Exception | None = None
    for host in ("query1", "query2"):
        try:
            return get_json(f"https://{host}.finance.yahoo.com/v8/finance/chart/{sym}"
                            f"?interval=1d&period1={p1}&period2={p2}")["chart"]["result"][0]
        except Exception as e:  # noqa: BLE001
            last = e
            log(f"  Yahoo {host} failed: {e}")
    raise RuntimeError(f"Yahoo Finance unavailable: {last}")


def gold_monthly_history() -> dict[str, float]:
    raw = get("https://raw.githubusercontent.com/datasets/gold-prices/main/data/monthly.csv").decode()
    out: dict[str, float] = {}
    for row in csv.DictReader(io.StringIO(raw)):
        d = f"{row['Date']}-01"
        if d < GOLD_DAILY_START.isoformat():
            out[d] = float(row["Price"])
    return out


def update_gold(a: dict, latest: dict) -> bool:
    path = DATA / f"{a['id']}.csv"
    rows = read_csv(path)
    if not any(d < "1900-01-01" for d in rows):
        log("Gold: adding monthly history 1833-2000")
        try:
            rows = merge(rows, gold_monthly_history(), replace_span=False)
        except Exception as e:  # noqa: BLE001
            log(f"::warning::gold monthly history failed: {e}")
    full = is_sparse(rows, since=GOLD_DAILY_START.isoformat(), min_ratio=0.6)
    start = GOLD_DAILY_START if full else dt.date.today() - dt.timedelta(days=RECENT_DAYS)
    log(f"Gold: Yahoo {a['ticker']} ({'full daily history' if full else 'recent'}) from {start}")
    res = yahoo_chart(a["ticker"], start)
    meta = res.get("meta", {})
    off = int(meta.get("gmtoffset", 0))
    new: dict[str, float] = {}
    for t, c in zip(res.get("timestamp") or [], res["indicators"]["quote"][0].get("close") or []):
        if c is not None and c > 0:
            new[dt.datetime.fromtimestamp(t + off, dt.timezone.utc).date().isoformat()] = float(c)
    if not new:
        raise RuntimeError("Yahoo returned no gold prices")
    rows = merge(rows, new, replace_span=full)
    write_csv(path, rows)
    log(f"  gold: +{len(new)} rows, latest {max(new)}; file has {len(rows)} rows")
    p, t = meta.get("regularMarketPrice"), meta.get("regularMarketTime")
    if p and t:
        latest[a["id"]] = {"price": float(p),
                           "time": dt.datetime.fromtimestamp(int(t), dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
    return True


# ---------------------------------------------------------------- outputs
def write_index(assets: list[dict]) -> None:
    out = []
    for a in assets:
        rows = read_csv(DATA / f"{a['id']}.csv")
        if not rows:
            continue
        last = max(rows)
        out.append({"id": a["id"], "name": a["name"], "symbol": a["symbol"], "unit": a.get("unit", a["symbol"]),
                    "first": min(rows), "last": last, "close": rows[last], "rows": len(rows)})
    (DATA / "index.json").write_text(json.dumps(out, indent=1) + "\n")


def main() -> int:
    DATA.mkdir(exist_ok=True)
    assets = json.loads(ASSETS_FILE.read_text())
    latest: dict = {}
    updated: list[str] = []
    failures = 0

    crypto = [a for a in assets if a.get("source") == "coinmetrics"]
    updated += update_crypto(crypto, latest)
    failures += len(crypto) - len(updated)

    for a in assets:
        if a.get("source") == "yahoo":
            try:
                if update_gold(a, latest):
                    updated.append(a["id"])
            except Exception as e:  # noqa: BLE001
                failures += 1
                log(f"::warning::{a['id']} update failed, keeping existing data: {e}")

    write_index(assets)
    (DATA / "latest.json").write_text(json.dumps({"updated": iso_now(), "prices": latest}, indent=1) + "\n")
    log(f"Done: {len(updated)} assets updated, {failures} failed, {len(latest)} latest prices.")
    if not updated or (failures and os.environ.get("STRICT") == "1"):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
