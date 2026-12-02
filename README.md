# Bitcoin & Gold DCA calculator

A single-page calculator: pick a start date, an amount and how often you buy (daily, weekly, every 2 weeks, monthly or quarterly), and see what a dollar-cost-averaging plan in **bitcoin** or **gold** would be worth today. Each tab shows the other asset as a ghost line, plus head-to-head numbers, DCA vs. lump sum, and a year-by-year table.

- Bitcoin history from **July 18, 2010**
- Gold history from **January 1833** (monthly until August 2000, daily after)
- Prices refresh automatically every 6 hours via GitHub Actions

## Layout

```
index.html                         the whole app (HTML + CSS + JS, no build step)
data/btc.csv                       date,close — daily BTC/USD
data/gold.csv                      date,close — gold USD per troy ounce
scripts/update_prices.py           fetches new prices and merges them in (stdlib only)
.github/workflows/update-prices.yml  scheduled update + GitHub Pages deploy
```

`index.html` loads `data/btc.csv` and `data/gold.csv` when served over HTTP. If it can't (opened as a local file, or hosted somewhere that blocks requests), it falls back to a weekly price snapshot built into the page.

## Publish it

1. Create a new repository on GitHub and push these files to the `main` branch.
2. In the repo, go to **Settings → Pages** and set **Source** to **GitHub Actions**.
3. Go to **Actions → Update prices and deploy → Run workflow** (or just push a commit).

The first run replaces the weekly seed data with the **full daily history** (a few seconds), commits it, and deploys the site to `https://<your-user>.github.io/<repo>/`. After that the workflow runs every 6 hours, fetches the last ~45 days, merges them in, and redeploys.

### Notes

- **Inactivity:** GitHub pauses scheduled workflows in repos with no activity for 60 days. The bot's own price commits normally keep the repo active, but if the schedule ever stops, re-enable it from the Actions tab.
- **Source failures:** if one source is down, that file is left as is and the other still updates. The run only fails if both sources fail. Set `STRICT=1` in the workflow env to fail on any error.
- **Change the schedule:** edit the `cron` line in `.github/workflows/update-prices.yml` (times are UTC).

## Run locally

```bash
python3 scripts/update_prices.py   # refresh data/
python3 -m http.server 8000        # then open http://localhost:8000
```

## Data sources

| Asset | Source | Coverage |
|---|---|---|
| Bitcoin | [Coin Metrics community API](https://docs.coinmetrics.io/api/v4/) — `PriceUSD` reference rate | daily, 2010-07-18 → today |
| Bitcoin (fallback) | Coinbase Exchange public candles | recent days only |
| Gold | Yahoo Finance chart API — COMEX gold futures `GC=F` | daily, 2000-08-30 → today |
| Gold (history) | [datasets/gold-prices](https://github.com/datasets/gold-prices) monthly | monthly, 1833 → 2000 |

Before 1971 the gold price was fixed by law for long stretches ($20.67/oz until 1934, then $35/oz), so DCA results over those years mostly reflect that peg. Very early bitcoin prices (2010–2011) come from thin markets. Results ignore fees, spreads, storage and taxes. Not financial advice.
