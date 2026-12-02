name: Update prices and deploy

on:
  schedule:
    # Every hour at minute 7 (UTC). Avoiding minute 0 dodges the busiest time on GitHub's scheduler.
    - cron: "7 * * * *"
  workflow_dispatch:
  push:
    branches: [main]

permissions:
  contents: write
  pages: write
  id-token: write

concurrency:
  group: prices-and-pages
  cancel-in-progress: false

jobs:
  update-and-deploy:
    runs-on: ubuntu-latest
    timeout-minutes: 20
    environment:
      name: github-pages
      url: ${{ steps.deployment.outputs.page_url }}
    steps:
      - uses: actions/checkout@v4

      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"

      - name: Fetch latest prices
        run: python scripts/update_prices.py

      # Daily closes change about once a day, so this commits roughly daily.
      # data/latest.json (the hourly price) is not committed; it only goes to the site.
      - name: Commit new daily prices
        run: |
          git config user.name "github-actions[bot]"
          git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
          git add data/*.csv data/index.json
          if git diff --cached --quiet; then
            echo "No new daily prices."
          else
            git commit -m "Update daily prices $(date -u +%Y-%m-%d)"
            git push
          fi

      - name: Collect site files
        run: |
          mkdir -p _site/data
          cp index.html _site/
          cp data/*.csv data/index.json data/latest.json _site/data/

      - uses: actions/configure-pages@v5

      - uses: actions/upload-pages-artifact@v3
        with:
          path: _site

      - id: deployment
        uses: actions/deploy-pages@v4