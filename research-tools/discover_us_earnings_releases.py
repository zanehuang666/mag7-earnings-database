"""Find recent issuer earnings releases furnished as SEC 8-K Item 2.02 exhibits.

This is deliberately conservative: a dated Item 2.02 and an earnings exhibit
must both be present. A filing without an unambiguous company quarter is queued
for review instead of being assigned to an adjacent quarter.
"""

from __future__ import annotations

import argparse
import json
import re
import time
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urljoin

from bs4 import BeautifulSoup


ROOT = Path(__file__).resolve().parents[1]
HEADERS = {"User-Agent": "EarningsDatabaseResearch zane.h.2500@gmail.com", "Accept": "application/json,text/html"}
SEC = "https://www.sec.gov"
US_TICKERS = {"MSFT", "AAPL", "AMZN", "META", "GOOGL", "TSLA", "ORCL", "NVDA",
              "AVGO", "AMD", "MU", "INTC", "CRWV", "NBIS", "SNDK", "WDC", "STX",
              "AMAT", "CSCO", "LRCX"}
RESULT_TERMS = re.compile(r"financial results|quarterly results|earnings release|results of operations", re.I)
FACT_TERMS = re.compile(r"revenue|operating income|net income|earnings per|cash flow|capital expenditure|guidance|outlook|segment", re.I)
MONTH_DATE = re.compile(r"\b(January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{1,2},?\s+20\d{2}\b", re.I)
QUARTER_WORDS = {"first": 1, "second": 2, "third": 3, "fourth": 4}


def get(url: str) -> str:
    last_error = None
    for attempt in range(3):
        try:
            request = urllib.request.Request(url, headers=HEADERS)
            with urllib.request.urlopen(request, timeout=25) as response:
                return response.read(2_000_000).decode("utf-8", "replace")
        except Exception as exc:
            last_error = exc
            time.sleep(attempt + 1)
    raise RuntimeError(f"{url}: {type(last_error).__name__}")


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def save(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def quarter_from_folder(ticker: str, reported: date) -> str | None:
    indexed = {}
    for row in load(ROOT / "data" / "research_index.json").get("events", {}).values():
        if row.get("ticker") == ticker and row.get("quarter") and row.get("date"):
            indexed.setdefault(row["quarter"], []).append(row["date"])

    def dated_values(folder: Path) -> list[date]:
        event = load(folder / "event.json")
        packet = load(folder / "materials" / "analysis.json")
        eps = load(folder / "eps-surprise.json")
        values = [event.get("earnings_date"), event.get("release_date"),
                  packet.get("release_date"), *indexed.get(folder.name, [])]
        if (eps.get("ticker") == ticker and eps.get("quarter") == folder.name
                and eps.get("result") in {"beat", "miss", "in_line"} and eps.get("source_url")):
            values.append(eps.get("report_date"))
        days = []
        for value in values:
            if not isinstance(value, str):
                continue
            try:
                days.append(date.fromisoformat(value[:10]))
            except ValueError:
                continue
        return days

    folders = list((ROOT / "database" / ticker / "earnings").glob("20*Q*"))
    rows = sorted((min(abs((day - reported).days) for day in days), folder.name)
                  for folder in folders if (days := dated_values(folder))
                  and min(abs((day - reported).days) for day in days) <= 30)
    if rows and (len(rows) == 1 or rows[0][0] + 14 < rows[1][0]):
        return rows[0][1]
    # A new quarter may not have an event file yet. Advance only one quarter
    # from a previously released quarter in a plausible 45-160 day interval.
    released = []
    for folder in folders:
        packet = load(folder / "materials" / "analysis.json")
        if not packet.get("official_release_confirmed") or not packet.get("sources"):
            continue
        days = [day for day in dated_values(folder) if day <= reported]
        if days:
            released.append((min(days, key=lambda day: abs((day - reported).days)), folder.name))
    if not released:
        return None
    previous_date, previous_quarter = max(released)
    if not 45 <= (reported - previous_date).days <= 160:
        return None
    year, quarter = int(previous_quarter[:4]), int(previous_quarter[-1])
    return f"{year + (quarter == 4)}Q{quarter % 4 + 1}"


def exhibit_link(index_url: str, index_html: str) -> str | None:
    page = BeautifulSoup(index_html, "html.parser")
    for row in page.select("tr"):
        cells = row.find_all("td")
        if not any(re.search(r"EX-99\.1\b", c.get_text(" ", strip=True), re.I) for c in cells):
            continue
        link = row.find("a", href=True)
        if link:
            return urljoin(index_url, link["href"])
    return None


def relevant_facts(html: str) -> list[str]:
    page = BeautifulSoup(html, "html.parser")
    for tag in page(["script", "style", "nav", "footer"]):
        tag.decompose()
    candidates = [" ".join(tag.stripped_strings) for tag in page.select("p, li, tr")]
    found = []
    for raw in candidates:
        line = " ".join(raw.split())
        if 18 <= len(line) <= 650 and re.search(r"\d", line) and FACT_TERMS.search(line) and line not in found:
            found.append(line)
        if len(found) >= 30:
            break
    return found


def fiscal_period_from_release(html: str, reported: date) -> dict:
    """Capture only an explicit fiscal quarter and quarter end in the issuer exhibit."""
    text = " ".join(BeautifulSoup(html, "html.parser").get_text(" ", strip=True).split())[:3500]
    year_match = re.search(r"\b(?:first|second|third|fourth) quarter of fiscal (20\d{2})\b", text, re.I)
    if year_match:
        nearby = text[max(0, year_match.start() - 15):year_match.end()]
        word = re.search(r"first|second|third|fourth", nearby, re.I)
        fiscal_quarter = QUARTER_WORDS[word.group().lower()] if word else None
        fiscal_year = year_match.group(1)
    else:
        match = re.search(r"\bfiscal (?:Q([1-4])|(?:20\d{2}) (?:first|second|third|fourth))\s*(20\d{2})?", text, re.I)
        if not match or not match.group(1) or not match.group(2):
            return {}
        fiscal_quarter, fiscal_year = int(match.group(1)), match.group(2)
    end_match = re.search(r"\b(?:quarter|period|which)\s+ended\s+((?:January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{1,2},?\s+20\d{2})", text, re.I)
    if not end_match or not fiscal_quarter:
        return {}
    try:
        period_end = datetime.strptime(end_match.group(1).replace(",", ""), "%B %d %Y").date()
    except ValueError:
        return {}
    if not 0 <= (reported - period_end).days <= 120:
        return {}
    return {"fiscal_period": f"FY{fiscal_year}Q{fiscal_quarter}", "period_end": period_end.isoformat()}


def earnings_release_date(primary_html: str) -> date | None:
    text = " ".join(BeautifulSoup(primary_html, "html.parser").get_text(" ", strip=True).split())
    match = re.search(r"Item\s+2\.02\b", text, re.I)
    if not match:
        return None
    tail = text[match.end():]
    next_item = re.search(r"\bItem\s+[1-9]\.\d{2}\b|\bSIGNATURES?\b", tail, re.I)
    section = tail[:next_item.start() if next_item else 3000]
    if not RESULT_TERMS.search(section):
        return None
    for candidate in MONTH_DATE.finditer(section):
        around = section[candidate.end():candidate.end() + 450]
        if not re.search(r"\b(?:issued|announced|reported|released|furnished)\b.{0,220}"
                         r"(?:financial results|quarterly results|earnings release|results of operations)",
                         around, re.I):
            continue
        raw = candidate.group().replace(",", "")
        try:
            return datetime.strptime(raw, "%B %d %Y").date()
        except ValueError:
            pass
    return None


def recent_filings(submissions: dict, today: date, lookback: int):
    recent = submissions.get("filings", {}).get("recent", {})
    n = len(recent.get("form", []))
    for i in range(n):
        form = recent["form"][i]
        items = (recent.get("items") or [""] * n)[i] or ""
        if form != "8-K" or not re.search(r"(?:^|,)\s*2\.02(?:,|$)", items):
            continue
        filing_date = date.fromisoformat(recent["filingDate"][i])
        if not timedelta(0) <= today - filing_date <= timedelta(days=lookback):
            continue
        yield {key: recent[key][i] for key in ("accessionNumber", "primaryDocument", "filingDate", "reportDate")}


def discover(ticker: str, cik: int, today: date, lookback: int, dry_run: bool) -> list[dict]:
    submissions = json.loads(get(f"https://data.sec.gov/submissions/CIK{cik:010d}.json"))
    output = []
    for filing in recent_filings(submissions, today, lookback):
        accession = filing["accessionNumber"]
        base = f"{SEC}/Archives/edgar/data/{cik}/{accession.replace('-', '')}/"
        primary_url = base + filing["primaryDocument"]
        primary_html = get(primary_url)
        reported = earnings_release_date(primary_html)
        if not reported or not 0 <= (date.fromisoformat(filing["filingDate"]) - reported).days <= 7:
            output.append({"ticker": ticker, "source_url": primary_url,
                           "status": "item_202_release_date_review"})
            continue
        index_url = base + accession + "-index.html"
        exhibit = exhibit_link(index_url, get(index_url))
        if not exhibit:
            continue
        exhibit_html = get(exhibit)
        if not RESULT_TERMS.search(BeautifulSoup(exhibit_html, "html.parser").get_text(" ", strip=True)):
            continue
        quarter = quarter_from_folder(ticker, reported)
        if not quarter:
            output.append({"ticker": ticker, "release_date": reported.isoformat(),
                           "source_url": exhibit, "status": "quarter_mapping_review"})
            continue
        target = ROOT / "database" / ticker / "earnings" / quarter / "materials" / "analysis.json"
        current = load(target)
        if current.get("official_release_confirmed") and current.get("release_date"):
            continue
        facts = relevant_facts(exhibit_html)
        fiscal = fiscal_period_from_release(exhibit_html, reported)
        if len(facts) < 3:
            output.append({"ticker": ticker, "quarter": quarter, "release_date": reported.isoformat(),
                           "source_url": exhibit, "status": "numeric_facts_review"})
            continue
        if current.get("official_release_confirmed"):
            if current.get("verification_status") != "official_filing_text_collected":
                continue  # Preserve separately reviewed issuer packets.
            payload = {**current, "release_date": reported.isoformat(),
                       "earnings_release_source_url": exhibit,
                       "sources": list(dict.fromkeys([*current.get("sources", []), exhibit])),
                       "earnings_release_excerpt_for_review": BeautifulSoup(
                           exhibit_html, "html.parser").get_text(" ", strip=True)[:15000]}
            payload.update({key: value for key, value in fiscal.items() if not payload.get(key)})
        else:
            payload = {"ticker": ticker, "calendar_quarter": quarter,
                       "cutoff": datetime.now(timezone.utc).isoformat(), "release_date": reported.isoformat(),
                       "sources": [exhibit], "facts": facts, "official_release_confirmed": True,
                       "verification_status": "sec_8k_earnings_exhibit_discovered",
                       "source_excerpt_for_review": BeautifulSoup(exhibit_html, "html.parser").get_text(" ", strip=True)[:15000],
                       "note": "SEC Item 2.02 earnings exhibit; extracted lines are source excerpts pending numeric audit."}
            payload.update(fiscal)
        if not dry_run:
            save(target, payload)
        output.append({"ticker": ticker, "quarter": quarter, "release_date": reported.isoformat(),
                       "source_url": exhibit, "status": "official_release_discovered"})
    return output


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--ticker", choices=sorted(US_TICKERS))
    parser.add_argument("--lookback", type=int, default=21)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    today = date.today()
    try:
        mapping = {row["ticker"]: row["cik_str"] for row in json.loads(
            get("https://www.sec.gov/files/company_tickers.json")).values()}
    except Exception as exc:
        result = {"status": "source_error", "source": "SEC company ticker directory", "error": str(exc)[:180]}
        if not args.dry_run:
            save(ROOT / "data" / "official_release_discovery_queue.json", {
                "checked_at": datetime.now(timezone.utc).isoformat(), "items": [result]})
        print(json.dumps([result], ensure_ascii=False))
        return
    results = []
    for ticker in sorted({args.ticker} if args.ticker else US_TICKERS):
        if ticker not in mapping:
            continue
        try:
            results.extend(discover(ticker, int(mapping[ticker]), today, args.lookback, args.dry_run))
        except Exception as exc:
            results.append({"ticker": ticker, "status": "source_error", "error": str(exc)[:180]})
    queue = ROOT / "data" / "official_release_discovery_queue.json"
    if not args.dry_run:
        save(queue, {"checked_at": datetime.now(timezone.utc).isoformat(), "items": results})
    print(json.dumps(results, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
