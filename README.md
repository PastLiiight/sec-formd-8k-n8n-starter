# SEC EDGAR Form D Startup Funding & 8-K Material Events Starter (CLI + n8n)

[![CI](https://github.com/PastLiiight/sec-formd-8k-n8n-starter/actions/workflows/ci.yml/badge.svg)](https://github.com/PastLiiight/sec-formd-8k-n8n-starter/actions/workflows/ci.yml)
[![Daily SEC Deal Snapshot](https://github.com/PastLiiight/sec-formd-8k-n8n-starter/actions/workflows/daily-snapshot.yml/badge.svg)](https://github.com/PastLiiight/sec-formd-8k-n8n-starter/actions/workflows/daily-snapshot.yml)

Zero-dependency Python 3 CLI and ready-to-import 15-node production n8n workflow template (with 4 color-coded Sticky Notes) for monitoring newly funded US startups (**SEC Form D / D/A**) and public company material events (**SEC Form 8-K / 8-K/A**) directly from official U.S. SEC EDGAR endpoints.

- **Browse today's live 15-filing SEC Form D & 8-K digest:** [LIVE-SEC-DEALS.md](./LIVE-SEC-DEALS.md) *(auto-refreshed daily via GitHub Actions)*
- **Run hosted on Apify Store:** [SEC EDGAR Form D & 8-K Deal Feed](https://apify.com/zhengheee/sec-formd-8k-deal-feed)
- **Need private custom deal-flow briefings ($199/mo)?** [Request a watchlist at pastlight.dev](https://pastlight.dev/)

## What Is Included
- **`fetch_sec_deals.py`**: Pure Python 3 standard-library CLI (zero `pip install` needed) querying `efts.sec.gov` and official Form D `primary_doc.xml` archives with SEC Fair Access rate limiting, automatic pooled investment fund filtering, decoded Form 8-K item descriptions, `HIGH`/`MEDIUM`/`LOW` priority scoring, and deterministic `snapshot_sha256` hashes.
- **`n8n-sec-deal-alert.json`**: 15-node production n8n workflow (+ 4 color-coded Sticky Notes) with weekday UTC + manual dual triggers, centralized `Workflow Config` (`$5M` Form D threshold & 8-K item codes `1.01/2.01/1.03/1.05/5.01`), `accession_number + snapshot_sha256` deduplication, 3-tier Switch routing (`CRITICAL`/`NOTABLE`/`NO_CHANGE`), parallel Slack Block Kit + Discord (`<=2000` char) alerts, Google Sheets VC/BD ledger, and dedicated Error Trigger alerts.
- **Hosted Cloud Actor**: Run zero-maintenance daily schedules, MCP AI agent calls, or Clay/n8n syncs on Apify (`128 MB` RAM, zero proxy fees) at [apify.com/zhengheee/sec-formd-8k-deal-feed](https://apify.com/zhengheee/sec-formd-8k-deal-feed).

## Quickstart (CLI)

Requires Python 3.10+ with no third-party dependencies:

```bash
python fetch_sec_deals.py --days 5 --limit 20
```

Filter for newly funded operating startups (`Form D` only) in California or New York that have already sold at least `$1,000,000` and output JSON:

```bash
python fetch_sec_deals.py --form form_d --days 7 --state CA,NY --min-sold 1000000 --limit 25 --json
```

Track public company Form 8-K material events and save a Markdown digest:

```bash
python fetch_sec_deals.py --form 8-k --days 3 --limit 20 --out SEC_DEAL_BRIEF.md
```

### CLI Options
| Flag | Default | Description |
| --- | --- | --- |
| `--days` | `7` | Lookback window in calendar days (`1` to `90`). |
| `--form` | `all` | Stream selector: `all`, `form_d`, or `8-k`. |
| `--query` | `""` | Optional EDGAR full-text, company name, or ticker search query. |
| `--state` | `""` | Optional comma-separated 2-letter US state codes (e.g. `CA,NY,TX`). |
| `--min-sold` | `0` | Minimum USD amount sold (`amount_sold_usd`) for Form D offerings. |
| `--include-pooled` | `false` | Include hedge funds, VC funds, and Section 3(c) pooled vehicles on Form D. |
| `--limit` | `20` | Maximum total deduplicated records (`1` to `200`). |
| `--json` | `false` | Output structured JSON instead of a Markdown brief. |
| `--out` | `""` | Write output to a file instead of stdout. |

## Sample JSON Output

```json
{
  "accession_number": "0002170188-26-000001",
  "source_stream": "FORM_D",
  "form_type": "D",
  "is_amendment": false,
  "filed_date": "2026-12-17",
  "cik": "0002170188",
  "company_name": "CSV Rythm Health II LLC",
  "tickers": [],
  "entity_type": "Limited Liability Company",
  "industry": "Other",
  "business_city": "NEW YORK",
  "business_state": "NY",
  "incorporation_state": "DELAWARE",
  "year_incorporated": 2026,
  "issuer_phone": "267-872-3348",
  "offering_amount_usd": 6000000,
  "amount_sold_usd": 6000000,
  "amount_remaining_usd": 0,
  "investor_count": 3,
  "first_sale_date": "2026-12-03",
  "is_pooled_fund": false,
  "exemptions": ["Rule 506(b)"],
  "security_types": ["Equity"],
  "executives": ["Vasudev Kulkarni (Executive Officer)"],
  "event_codes": ["06B"],
  "event_descriptions": ["Rule 506(b)"],
  "signal_priority": "HIGH",
  "document_url": "https://www.sec.gov/Archives/edgar/data/2170188/000217018826000001/xslFormDX01/primary_doc.xml",
  "snapshot_sha256": "518cbf0a03a51df3715ebfdb039624825ea9cc454fcbe068e11cd28e64c4539c"
}
```

## n8n Workflow Import Guide (15 Functional Nodes + 4 Sticky Notes)

1. Open your n8n workspace and click **Workflows -> Import from File**, then select `n8n-sec-deal-alert.json`.
2. Attach an **HTTP Header Auth** credential (`Authorization: Bearer <APIFY_API_TOKEN>`) in **Fetch Apify SEC Filings** to call the hosted [SEC EDGAR Form D & 8-K Deal Feed Actor](https://apify.com/zhengheee/sec-formd-8k-deal-feed).
3. Connect your **Slack** and **Google Sheets** credentials and set env vars `DISCORD_WEBHOOK_URL`, `ERROR_WEBHOOK_URL`, `SLACK_CHANNEL_ID`, and `SEC_DEAL_LEDGER_SHEET_ID`.
4. Optional: customize `min_critical_usd` (default `5000000`), `critical_8k_items_csv` (`1.01,2.01,1.03,1.05,5.01`), `states_csv`, and `industries_csv` in the centralized **Workflow Config** node.
5. Click **Manual Test Run** to verify `CRITICAL` / `NOTABLE` / `NO_CHANGE` routing and VC/BD ledger appends, then toggle **Active** for weekday `13:00 UTC` automation.

## Data Sources & Compliance
- Queries exclusively public U.S. Securities and Exchange Commission EDGAR feeds (`efts.sec.gov` and `www.sec.gov/Archives/edgar/data/`) with a declared `User-Agent` and polite request pacing well below the SEC 10 req/s limit.
- Not affiliated with or endorsed by the U.S. SEC. Verify original SEC filing links before making investment, credit, or legal decisions.

## Hosted Cloud Feed & Custom Watchlists
- **Hosted Apify Actor (128 MB, zero proxy cost, MCP-ready)**: [apify.com/zhengheee/sec-formd-8k-deal-feed](https://apify.com/zhengheee/sec-formd-8k-deal-feed)
- **Custom Deal-Flow & Executive-Signal Briefings**: [pastlight.dev](https://pastlight.dev/)
