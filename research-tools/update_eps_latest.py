"""Incrementally add EPS surprise records from Nasdaq's public existing source.

Use only a released quarter with a sourced issuer date and one nearby Nasdaq
earnings-surprise row. Do not overwrite reviewed records or invent a consensus.
Unresolved quarters go to data/eps_update_queue.json for later verification.
"""
from __future__ import annotations

import argparse
import json
import re
import urllib.request
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path
from bs4 import BeautifulSoup


ROOT = Path(__file__).resolve().parents[1]
QUEUE = Path("data/eps_update_queue.json")
NASDAQ = "https://api.nasdaq.com/api/company/{ticker}/earnings-surprise"
YAHOO = "https://finance.yahoo.com/quote/{ticker}/analysis/"
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; Mag7-Earnings-Radar/1.0; research demo)",
           "Accept": "application/json, text/plain, */*"}
VALID_RESULTS = {"beat", "miss", "in_line"}
NOT_NASDAQ_LISTED = {"SKHX", "SMSN", "SPACEX"}
MAX_AGE = timedelta(days=730)
MAX_SOURCE_DATE_DIFFERENCE = timedelta(days=10)


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def write_changed(path: Path, value: dict) -> bool:
    content = json.dumps(value, ensure_ascii=False, indent=2) + "\n"
    if path.exists() and path.read_text(encoding="utf-8") == content:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return True


def numeric(value: object) -> Decimal | None:
    if value is None:
        return None
    raw = str(value).strip().replace(",", "").replace("$", "")
    if raw in {"", "--", "N/A", "n/a", "-"}:
        return None
    negative = raw.startswith("(") and raw.endswith(")")
    if negative:
        raw = raw[1:-1]
    try:
        result = Decimal(raw)
    except InvalidOperation:
        return None
    if not result.is_finite():
        return None
    return -result if negative else result


def fetch_nasdaq(ticker: str) -> dict:
    url = NASDAQ.format(ticker=ticker)
    request = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(request, timeout=20) as response:
        return json.load(response)


def fetch_yahoo(ticker: str) -> str:
    request = urllib.request.Request(YAHOO.format(ticker=ticker), headers=HEADERS)
    with urllib.request.urlopen(request, timeout=20) as response:
        return response.read(2_000_000).decode("utf-8", "replace")


def select_yahoo_row(html: str, release_date: date, period_end: str | None,
                     official_facts: list[str]) -> tuple[dict | None, str]:
    """Accept one comparable Earnings History column backed by issuer EPS text."""
    soup = BeautifulSoup(html, "html.parser")
    heading = soup.find("h2", string=lambda value: value and "Earnings History" in value)
    table = heading.find_next("table") if heading else None
    if not table:
        return None, "yahoo_earnings_history_absent"
    headers = [cell.get_text(" ", strip=True) for cell in table.select("thead th")]
    rows = {}
    for tr in table.select("tbody tr"):
        cells = [cell.get_text(" ", strip=True) for cell in tr.select("td")]
        if len(cells) == len(headers):
            rows[cells[0].lower()] = cells[1:]
    estimates, actuals = rows.get("eps est."), rows.get("eps actual")
    differences, surprises = rows.get("difference"), rows.get("surprise %")
    if not estimates or not actuals or not differences or not surprises:
        return None, "yahoo_eps_pair_absent"
    try:
        official_end = date.fromisoformat(period_end) if period_end else None
    except ValueError:
        return None, "invalid_official_period_end"
    candidates = []
    for index, label in enumerate(headers[1:]):
        day = report_day(label)
        actual, consensus = numeric(actuals[index]), numeric(estimates[index])
        difference, percentage = numeric(differences[index]), numeric(surprises[index].rstrip("%"))
        if not day or actual is None or consensus in (None, 0) or difference is None or percentage is None:
            continue
        if not 0 <= (release_date - day).days <= 90:
            continue
        if official_end and abs((official_end - day).days) > 10:
            continue
        computed = actual - consensus
        if abs(computed - difference) > Decimal("0.05") or abs(computed / abs(consensus) * 100 - percentage) > Decimal("0.75"):
            continue
        eps_lines = [line for line in official_facts if re.search(r"EPS|earnings per share", line, re.I)]
        if not any(re.search(r"(?<![\d.])" + re.escape(format(actual, "f")) + r"(?![\d.])", line)
                   for line in eps_lines):
            continue
        candidates.append((day, actual, consensus))
    if len(candidates) != 1:
        return None, "yahoo_comparable_row_absent_or_ambiguous"
    day, actual, consensus = candidates[0]
    return {"source_date": day, "actual": actual, "consensus": consensus,
            "source_period": day.isoformat(), "provider": "yahoo"}, "ok"


def report_day(value: object) -> date | None:
    try:
        return datetime.strptime(str(value), "%m/%d/%Y").date()
    except ValueError:
        return None


def select_row(payload: dict, release_date: date) -> tuple[dict | None, str]:
    """A date match and arithmetic cross-check prevent stale or wrong rows."""
    rows = (payload.get("data") or {}).get("earningsSurpriseTable", {}).get("rows") or []
    candidates = []
    for row in rows:
        day = report_day(row.get("dateReported"))
        actual = numeric(row.get("eps"))
        consensus = numeric(row.get("consensusForecast"))
        if day is None or actual is None or consensus is None or consensus == 0:
            continue
        if abs(day - release_date) > MAX_SOURCE_DATE_DIFFERENCE:
            continue
        difference = actual - consensus
        computed_pct = difference / abs(consensus) * 100
        source_pct = numeric(row.get("percentageSurprise"))
        if source_pct is not None and abs(source_pct - computed_pct) > Decimal("0.75"):
            continue
        candidates.append((day, actual, consensus, row))
    if not candidates:
        return None, "no_comparable_nasdaq_row"
    if len(candidates) != 1:
        return None, "ambiguous_nasdaq_rows"
    day, actual, consensus, row = candidates[0]
    return {"source_date": day, "actual": actual, "consensus": consensus,
            "source_period": row.get("fiscalQtrEnd")}, "ok"


def make_record(ticker: str, quarter: str, release_date: date, official_url: str,
                source: dict, checked_at: date) -> dict:
    actual, consensus = source["actual"], source["consensus"]
    difference = actual - consensus
    percentage = (difference / abs(consensus) * 100).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    yahoo = source.get("provider") == "yahoo"
    record = {"ticker": ticker, "quarter": quarter, "report_date": release_date.isoformat(),
              "source_reported_period": source.get("source_period"),
              "source_period_type": "Yahoo earnings-history period end, cross-checked with issuer" if yahoo else "Nasdaq fiscal quarter end, mapped by report date",
              "currency": "USD", "eps_basis": "Yahoo Finance EPS actual and estimate shown in the same Earnings History column" if yahoo else "Nasdaq EPS actual and consensus shown in the same earnings-surprise row",
              "actual_eps": float(actual), "consensus_eps": float(consensus),
              "difference": float(difference), "surprise_pct": float(percentage),
              "result": "beat" if difference > 0 else "miss" if difference < 0 else "in_line",
              "source_url": YAHOO.format(ticker=ticker) if yahoo else NASDAQ.format(ticker=ticker),
              "source_name": "Yahoo Finance Earnings History" if yahoo else "Nasdaq earnings-surprise table",
              "supporting_source_urls": [official_url], "verified_at": checked_at.isoformat(),
              "review_note": "Actual and estimate are from one Yahoo column; issuer EPS and period end were cross-checked." if yahoo else "Actual and consensus are from one Nasdaq row; issuer source verifies the release date and quarter."}
    if source["source_date"] != release_date:
        record["eps_source_date"] = source["source_date"].isoformat()
        record["official_report_date_source_url"] = official_url
    return record


def update(root: Path = ROOT, *, today: date | None = None, ticker_only: str | None = None,
           quarter_only: str | None = None, dry_run: bool = False,
           source=fetch_nasdaq, fallback=fetch_yahoo) -> dict:
    today = today or date.today()
    known = {row["ticker"] for row in load(root / "data/library_index.json").get("companies", [])}
    created, pending = [], []
    for folder in sorted((root / "database").glob("*/earnings/20*Q*")):
        ticker, quarter = folder.parents[1].name, folder.name
        if ticker_only and ticker != ticker_only:
            continue
        if quarter_only and quarter != quarter_only:
            continue
        if ticker not in known or ticker == "SPACEX":
            continue
        current = load(folder / "eps-surprise.json")
        if current.get("result") in VALID_RESULTS and current.get("actual_eps") is not None and current.get("consensus_eps") is not None:
            continue
        if current.get("review_status") == "resolved_unavailable":
            continue
        packet = load(folder / "materials/analysis.json")
        if not packet.get("official_release_confirmed") or not packet.get("sources"):
            continue
        event = load(folder / "event.json")
        raw_date = event.get("earnings_date") or event.get("release_date")
        try:
            release_date = date.fromisoformat(raw_date[:10])
        except (TypeError, ValueError):
            pending.append({"ticker": ticker, "quarter": quarter, "reason": "official_release_date_missing"})
            continue
        if release_date > today or today - release_date > MAX_AGE:
            continue
        if event.get("date_confidence") != "reported" or not event.get("date_source"):
            pending.append({"ticker": ticker, "quarter": quarter, "reason": "issuer_release_date_not_verified"})
            continue
        if ticker in NOT_NASDAQ_LISTED:
            pending.append({"ticker": ticker, "quarter": quarter, "reason": "no_supported_eps_consensus_source",
                            "official_release_source": event["date_source"]})
            continue
        try:
            match, reason = select_row(source(ticker), release_date)
        except (OSError, ValueError, json.JSONDecodeError):
            match, reason = None, "nasdaq_source_unavailable"
        if match is None:
            try:
                match, fallback_reason = select_yahoo_row(fallback(ticker), release_date,
                    event.get("period_end") or packet.get("period_end"), packet.get("facts") or [])
            except (OSError, ValueError):
                fallback_reason = "yahoo_source_unavailable"
            if match is None:
                reason += "; " + fallback_reason
        if match is None:
            pending.append({"ticker": ticker, "quarter": quarter, "reason": reason,
                            "official_release_source": event["date_source"]})
            continue
        record = make_record(ticker, quarter, release_date, event["date_source"], match, today)
        if not dry_run:
            write_changed(folder / "eps-surprise.json", record)
        created.append(f"{ticker}/{quarter}")
    if ticker_only and quarter_only:
        previous = load(root / QUEUE).get("items", [])
        pending = [row for row in previous
                   if (row.get("ticker"), row.get("quarter")) != (ticker_only, quarter_only)] + pending
    queue = {"schema_version": 1, "items": pending}
    if not dry_run:
        write_changed(root / QUEUE, queue)
    return {"created": created, "pending": pending, "dry_run": dry_run}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--ticker", help="limit to one ticker for diagnosis")
    parser.add_argument("--quarter", help="limit to one company quarter; requires --ticker")
    parser.add_argument("--dry-run", action="store_true", help="do not write JSON or queue")
    args = parser.parse_args()
    if args.quarter and not args.ticker:
        parser.error("--quarter requires --ticker")
    print(json.dumps(update(ticker_only=args.ticker, quarter_only=args.quarter,
                            dry_run=args.dry_run), ensure_ascii=False))


if __name__ == "__main__":
    main()
