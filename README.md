# DCA Calculator

A single-page calculator: pick an asset, a start date, an amount and how often you buy (daily, weekly, every 2 weeks, monthly or quarterly), and see what a dollar-cost-averaging plan would be worth today. Compare any two assets on the same plan, see DCA vs. lump sum, and a year-by-year table.

**Assets:** gold (from 1833) and 22 cryptocurrencies — Bitcoin (from 2010), Ethereum, BNB, XRP, Solana, Dogecoin, Cardano, TRON, Chainlink, Hyperliquid, Avalanche, Sui, Litecoin, Bitcoin Cash, Stellar, Hedera, Polkadot, Shiba Inu, Pepe, Uniswap, Monero and Nano. Stablecoins are left out on purpose: DCA into a dollar-pegged coin always ends where it started.

Prices refresh **every hour** through GitHub Actions.

Live site: https://gmenge.github.io/DCA-Calc/

## Layout

```
index.html                           the whole app (HTML + CSS + JS, no build step)
assets.json                          which assets to track and where their prices come from
data/<id>.csv                        date,close — daily prices per asset (gold: monthly before Aug 2000)
data/index.json                      asset list the page reads (generated)
data/latest.json                     latest hourly prices (generated at deploy time, not committed)
scripts/update_prices.py             fetches prices and merges them in (Python standard library only)
.github/workflows/update-prices.yml  hourly update + GitHub Pages deploy
```

## How the updates work

Every hour the workflow:

1. Runs `scripts/update_prices.py`, which
   - downloads the **full history** for any asset that has no data yet (first run, or after you add a new asset),
   - otherwise re-fetches the last 45 days of daily closes and merges them in,
   - fetches the **latest hourly price** for every asset.
2. Commits the CSVs only when a new daily close arrived (about once a day), so the history stays clean.
3. Deploys the page plus data to GitHub Pages, including the fresh hourly prices.

Requests per hourly run: 2 to Coin Metrics and 1 to Yahoo Finance. The first full run makes about 10 requests to Coin Metrics, spaced out to stay inside its limit (10 requests per 6 seconds per IP).

If a source fails, that asset keeps its existing data and the others still update. The run only fails if nothing could be updated. Set `STRICT=1` in the workflow env to fail on any error.

## Add or remove an asset

Edit `assets.json`. For a cryptocurrency, add an entry with its Coin Metrics asset id:

```json
{"id": "near", "name": "NEAR Protocol", "symbol": "NEAR", "source": "coinmetrics", "cm": "near"}
```

Push the change; the next run downloads its full history. The ids must be lowercase letters and digits. The `POPULAR` list near the top of the script in `index.html` controls which assets get a quick-pick button.

## Publish

1. Push to the `main` branch.
2. **Settings → Pages → Source: GitHub Actions**.
3. **Actions → Update prices and deploy → Run workflow** (pushing to `main` also starts it).

### Notes

- **Schedule delays:** GitHub runs scheduled workflows on a best-effort basis; hourly runs can start late or occasionally be skipped when GitHub is busy.
- **Inactivity:** GitHub pauses scheduled workflows in public repos with no activity for 60 days. The daily price commits keep the repo active; if the schedule ever stops, re-enable it in the Actions tab.
- **Change the schedule:** edit the `cron` line in the workflow (UTC). GitHub's minimum is every 5 minutes, but the source data doesn't change faster than hourly.

## Run locally

```bash
python scripts/update_prices.py   # refresh data/
python -m http.server 8000        # then open http://localhost:8000
```

The page needs to be served over HTTP; opening `index.html` directly from disk can't load the data files.

## Data sources

| Asset | Source | Coverage |
|---|---|---|
| Crypto, daily | [Coin Metrics community API](https://docs.coinmetrics.io/) — `PriceUSD` | from each coin's first listed day (Bitcoin: 2010-07-18) |
| Crypto, latest | Coin Metrics community API — `ReferenceRateUSD`, hourly | latest hour |
| Gold, daily + latest | Yahoo Finance chart API — COMEX gold futures `GC=F` | 2000-08-30 → today |
| Gold, history | [datasets/gold-prices](https://github.com/datasets/gold-prices) | monthly, 1833 → 2000 |

Coin Metrics community data is published under a Creative Commons license; check its terms before any commercial use. Before 1971 the gold price was fixed for long stretches ($20.67/oz until 1934, then $35/oz). Very early crypto prices come from thin markets. Results ignore fees, spreads, storage and taxes. Not financial advice.
