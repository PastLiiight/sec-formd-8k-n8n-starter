from __future__ import annotations

import argparse
import json
import pathlib
import subprocess
import sys
import time

APIFY_ACTOR_URL = "https://apify.com/zhengheee/sec-formd-8k-deal-feed"
PASTLIGHT_URL = "https://pastlight.dev/"
FETCHER_PATH = pathlib.Path(__file__).resolve().parent / "fetch_sec_deals.py"

PRIORITY_ORDER = {"HIGH": 0, "MEDIUM": 1, "LOW": 2}


def escape_cell(value: object, max_len: int = 80) -> str:
    text = str(value or "").replace("|", "\\|").replace("\r", " ").replace("\n", " ").strip()
    text = " ".join(text.split())
    if len(text) > max_len:
        return text[: max_len - 1].rstrip() + "…"
    return text or "-"


def format_usd(amount: object) -> str:
    if isinstance(amount, (int, float)) and amount > 0:
        return f"${amount:,.0f}"
    return "-"


def fetch_records(days: int, limit: int, retries: int = 3, retry_delay: float = 3.0) -> dict:
    cmd = [
        sys.executable,
        "-B",
        str(FETCHER_PATH),
        "--days",
        str(days),
        "--limit",
        str(limit),
        "--json",
    ]
    last_err = ""
    for attempt in range(retries):
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
        if proc.returncode == 0 and proc.stdout.strip():
            data = json.loads(proc.stdout)
            if isinstance(data, dict) and isinstance(data.get("records"), list) and len(data["records"]) > 0:
                return data
            last_err = "empty records payload from fetch_sec_deals.py"
        else:
            last_err = (proc.stderr or proc.stdout).strip()[:300]
        if attempt + 1 < retries:
            time.sleep(retry_delay)
    raise RuntimeError(f"failed to fetch SEC Form D / 8-K deals: {last_err}")


def select_top_records(records: list[dict], top_n: int) -> list[dict]:
    deduped: list[dict] = []
    seen: set[str] = set()
    for row in records:
        if not isinstance(row, dict):
            continue
        acc = str(row.get("accession_number") or "")
        if not acc or acc in seen:
            continue
        seen.add(acc)
        deduped.append(row)

    form_d = [r for r in deduped if str(r.get("source_stream") or "") == "FORM_D"]
    form_8k = [r for r in deduped if str(r.get("source_stream") or "") != "FORM_D"]

    form_d.sort(
        key=lambda r: (
            PRIORITY_ORDER.get(str(r.get("signal_priority") or "LOW").upper(), 2),
            -(r.get("amount_sold_usd") if isinstance(r.get("amount_sold_usd"), (int, float)) else 0),
            str(r.get("accession_number") or ""),
        )
    )
    form_d.sort(key=lambda r: str(r.get("filed_date") or ""), reverse=True)
    form_d.sort(key=lambda r: PRIORITY_ORDER.get(str(r.get("signal_priority") or "LOW").upper(), 2))

    form_8k.sort(key=lambda r: str(r.get("accession_number") or ""), reverse=True)
    form_8k.sort(key=lambda r: str(r.get("filed_date") or ""), reverse=True)
    form_8k.sort(key=lambda r: PRIORITY_ORDER.get(str(r.get("signal_priority") or "LOW").upper(), 2))

    selected: list[dict] = []
    i_d = 0
    i_k = 0
    while len(selected) < top_n and (i_d < len(form_d) or i_k < len(form_8k)):
        if i_d < len(form_d):
            selected.append(form_d[i_d])
            i_d += 1
        if len(selected) < top_n and i_d < len(form_d):
            selected.append(form_d[i_d])
            i_d += 1
        if len(selected) < top_n and i_k < len(form_8k):
            selected.append(form_8k[i_k])
            i_k += 1
    return selected[:top_n]


def render_markdown(records: list[dict]) -> str:
    latest_filed = max((str(r.get("filed_date") or "") for r in records), default="n/a")
    form_d_count = sum(1 for r in records if str(r.get("source_stream") or "") == "FORM_D")
    form_8k_count = len(records) - form_d_count
    high_count = sum(1 for r in records if str(r.get("signal_priority") or "").upper() == "HIGH")
    total_sold = sum(
        int(r["amount_sold_usd"])
        for r in records
        if isinstance(r.get("amount_sold_usd"), (int, float)) and r["amount_sold_usd"] > 0
    )

    lines = [
        "# Live U.S. SEC EDGAR Form D Startup Funding & 8-K Deal Index",
        "",
        "Auto-updated daily snapshot of newly funded operating U.S. startups (**SEC Form D / D/A**, pooled investment funds excluded) and public company material events (**SEC Form 8-K / 8-K/A**) directly from official SEC EDGAR filings.",
        "",
        f"- **Featured Filings:** `{len(records)}` (`Form D`: `{form_d_count}`, `Form 8-K`: `{form_8k_count}`, `HIGH Priority`: `{high_count}`)",
        f"- **Featured Form D Capital Sold:** `{format_usd(total_sold)}`",
        f"- **Latest SEC Filing Date:** `{latest_filed}`",
        f"- **Hosted Apify Actor (128 MB, Zero Proxy Cost, MCP & Clay/n8n Ready):** [apify.com/zhengheee/sec-formd-8k-deal-feed]({APIFY_ACTOR_URL})",
        f"- **Private Custom Deal-Flow & Executive Watchlists ($199/mo):** [pastlight.dev]({PASTLIGHT_URL})",
        "",
        "## Latest 15 SEC Form D & 8-K Deal Signals",
        "",
        "| Priority | Stream | Company | State / Sector | Sold / Event Signal | Filed | SHA-256 | Filing |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]

    for r in records:
        prio = escape_cell(r.get("signal_priority") or "LOW", 10)
        stream = escape_cell(r.get("form_type") or r.get("source_stream") or "-", 10)
        tickers = r.get("tickers") if isinstance(r.get("tickers"), list) else []
        ticker_suffix = f" ({', '.join(str(t) for t in tickers[:2])})" if tickers else ""
        company = escape_cell(f"{r.get('company_name') or r.get('cik')}{ticker_suffix}", 48)
        state = escape_cell(r.get("business_state") or "--", 8)
        industry = escape_cell(r.get("industry") or "-", 28)
        loc_sector = f"{state} / {industry}"
        if str(r.get("source_stream") or "") == "FORM_D":
            sold = format_usd(r.get("amount_sold_usd"))
            offering = format_usd(r.get("offering_amount_usd"))
            signal = escape_cell(f"Sold {sold} of {offering}", 44)
        else:
            events = r.get("event_descriptions") if isinstance(r.get("event_descriptions"), list) else []
            signal = escape_cell("; ".join(str(e) for e in events[:2]) or "8-K material event", 56)
        filed = escape_cell(r.get("filed_date"), 16)
        sha = str(r.get("snapshot_sha256") or "")[:12] or "-"
        url = str(r.get("document_url") or r.get("filing_index_url") or "").strip()
        acc = escape_cell(r.get("accession_number") or "sec.gov", 24)
        link = f"[SEC]({url})" if url else acc
        lines.append(
            f"| **{prio}** | `{stream}` | {company} | {loc_sector} | {signal} | `{filed}` | `{sha}` | {link} |"
        )

    lines.extend(
        [
            "",
            "---",
            "",
            f"Run automated SEC Form D & 8-K filtering by state, minimum raise, industry, or 8-K item code via the hosted Apify Actor at [{APIFY_ACTOR_URL}]({APIFY_ACTOR_URL}), or request custom deal-flow Slack/CRM digests at [{PASTLIGHT_URL}]({PASTLIGHT_URL}).",
            "",
        ]
    )
    return "\n".join(lines)


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="update_index.py")
    parser.add_argument("--days", type=int, default=7)
    parser.add_argument("--fetch-limit", type=int, default=30)
    parser.add_argument("--top", type=int, default=15)
    parser.add_argument("--output", default="LIVE-SEC-DEALS.md")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv if argv is not None else sys.argv[1:])
    try:
        payload = fetch_records(args.days, args.fetch_limit)
    except (RuntimeError, ValueError, json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    selected = select_top_records(payload["records"], args.top)
    if not selected:
        print("error: zero SEC deal records selected", file=sys.stderr)
        return 1

    rendered = render_markdown(selected)
    output_path = pathlib.Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    previous = output_path.read_text(encoding="utf-8") if output_path.exists() else ""
    if rendered != previous:
        output_path.write_text(rendered, encoding="utf-8", newline="\n")
        print(f"updated {output_path} ({len(selected)} filings)")
    else:
        print(f"unchanged {output_path} ({len(selected)} filings)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
