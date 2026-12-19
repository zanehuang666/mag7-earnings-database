"""Extract a narrow, source-linked five-file patch from SEC quarter facts.

This never edits the accepted five JSON files or overview.html. XBRL
companyfacts excludes segment dimensions, and 10-K values are annual, so the
patch remains review-required until business splits and other topics are
independently researched.
"""

from __future__ import annotations

import argparse
import json
import re
from datetime import date
from decimal import Decimal
from pathlib import Path

from publish_latest_html import ROOT, period_for


SEC_QUARTER = re.compile(
    r"^(Revenue|Operating income|Net income|Operating cash flow): USD (-?[\d,]+) "
    r"\(quarter; (20\d{2}-\d{2}-\d{2}) to (20\d{2}-\d{2}-\d{2}); "
    r"US GAAP tag ([A-Za-z0-9]+)\)\.$"
)
METRICS = {"Revenue": "consolidated_revenue", "Operating income": "consolidated_operating_profit",
           "Net income": "consolidated_net_profit", "Operating cash flow": "ocf"}
TOPICS = ("source", "business_classification", "revenue", "profit", "cash_flow", "guidance", "quantity_price")
FINANCIAL_TERMS = re.compile(r"revenue|income|profit|cash flow|capex|capital expenditure|guidance|outlook|segment|sales", re.I)


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def extract(ticker: str, quarter: str, root: Path = ROOT) -> dict:
    ticker = ticker.upper()
    period = period_for(ticker, quarter, root)
    folder = root / "database" / ticker / "earnings" / quarter
    packet = load(folder / "materials" / "analysis.json")
    event = load(folder / "event.json")
    result = {"schema_version": 1, "ticker": ticker, "earnings_quarter": quarter,
              "html_period": period, "status": "pending", "reason": None,
              "source_packet": str((folder / "materials" / "analysis.json").relative_to(root)).replace("\\", "/"),
              "patch": {name: [] for name in ("sources", "periods", "facts", "classification", "guidance")},
              "review_evidence": [],
              "research_coverage": {topic: "not_verified" for topic in TOPICS}}
    source = (packet.get("sources") or [None])[0]
    if not packet.get("official_release_confirmed") or not source or not source.startswith("https://"):
        result["reason"] = "confirmed official earnings release with HTTPS source is unavailable"
        return result
    if (packet.get("verification_status") != "official_filing_text_collected"
            or not source.startswith("https://www.sec.gov/")):
        source_id = f"candidate_release_{period}"
        result["patch"]["sources"].append({
            "source_id": source_id, "publisher": ticker,
            "document_type": "issuer earnings release or SEC 8-K exhibit",
            "title": f"{ticker} {quarter} official earnings release",
            "url": source, "published_at": packet.get("release_date") or event.get("earnings_date"),
            "is_company_official": True})
        period_end = packet.get("period_end") or event.get("period_end")
        fiscal = re.fullmatch(r"FY(20\d{2})Q([1-4])", period)
        if fiscal and period_end:
            result["patch"]["periods"].append({
                "period_id": period, "fiscal_year": int(fiscal.group(1)),
                "fiscal_quarter": int(fiscal.group(2)), "fiscal_label": period,
                "quarter_end": period_end, "status": "reported",
                "comparability_events": [],
                "research_coverage": {topic: {"status": "not_verified", "source_ids": [source_id]}
                                      for topic in TOPICS}})
        result["review_evidence"] = [
            {"source_id": source_id, "locator": f"materials/analysis.json facts[{index}]",
             "excerpt": " ".join(str(line).split())[:450]}
            for index, line in enumerate(packet.get("facts") or [])
            if re.search(r"\d", str(line)) and FINANCIAL_TERMS.search(str(line))
        ][:20]
        if result["review_evidence"]:
            result["status"] = "candidate_only"
            result["reason"] = "official release excerpts collected; structured segments and cash-flow topics require source review"
        else:
            result["reason"] = "official release has no extractable numeric financial lines"
        return result
    parsed = []
    for statement in packet.get("facts", []):
        match = SEC_QUARTER.fullmatch(str(statement).strip())
        if not match:
            continue
        label, raw, start, end, tag = match.groups()
        days = (date.fromisoformat(end) - date.fromisoformat(start)).days
        if not 60 <= days <= 110 or (event.get("period_end") and event["period_end"] != end):
            continue
        parsed.append((label, raw, start, end, tag, statement))
    if not parsed:
        result["reason"] = "no standalone-quarter SEC facts; 10-K annual values are not Q4 results"
        return result
    ends = {row[3] for row in parsed}
    if len(ends) != 1:
        result["reason"] = "quarter facts have conflicting period ends"
        return result
    end = next(iter(ends))
    source_id = f"candidate_sec_{period}"
    result["patch"]["sources"].append({
        "source_id": source_id, "publisher": "U.S. Securities and Exchange Commission",
        "document_type": event.get("filing_form") or "10-Q", "title": f"{ticker} {quarter} SEC filing",
        "url": source, "published_at": (packet.get("cutoff") or "")[:10],
        "is_company_official": True})
    fiscal = re.fullmatch(r"(?:FY)?(20\d{2}|\d{2})Q([1-4])", period)
    if not fiscal:
        result["reason"] = "HTML fiscal period cannot be mapped to an existing report label"
        return result
    fiscal_year = int(fiscal.group(1))
    if fiscal_year < 100:
        fiscal_year += 2000
    result["patch"]["periods"].append({
        "period_id": period, "fiscal_year": fiscal_year, "fiscal_quarter": int(fiscal.group(2)),
        "fiscal_label": period, "quarter_end": end, "status": "reported",
        "comparability_events": ["仅 SEC 集团季度数据已自动定位；分部及其他领域待逐项复核。"],
        "research_coverage": {topic: {"status": "not_verified", "source_ids": [source_id]}
                              for topic in TOPICS}})
    for label, raw, start, _, tag, statement in parsed:
        result["patch"]["facts"].append({
            "fact_id": f"candidate_sec:{period}:{METRICS[label]}:group", "period_id": period,
            "period_type": "quarter", "metric_id": METRICS[label], "original_metric_name": label,
            "entity_id": "group", "parent_entity_id": "group", "entity_level": "group",
            "value": float(Decimal(raw.replace(",", "")) / Decimal(1_000_000)),
            "value_status": "reported", "unit_original": "USD millions", "currency": "USD",
            "scale_original": "million", "gaap_basis": "US GAAP",
            "accounting_scope": "consolidated", "definition_version": f"SEC {tag}",
            "source_id": source_id, "locator": f"SEC XBRL {tag}; {start} to {end}",
            "source_statement": statement})
    result["status"] = "candidate_only"
    result["reason"] = "segment, product, cash CapEx, guidance and source coverage require review"
    return result


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--ticker", required=True)
    parser.add_argument("--quarter", required=True)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    result = extract(args.ticker, args.quarter)
    output = args.output or (ROOT / "database" / args.ticker.upper() / "html-research" /
                             "candidates" / result["html_period"] / "candidate-patch.json")
    output.parent.mkdir(parents=True, exist_ok=True)
    serialized = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    if not output.exists() or output.read_text(encoding="utf-8") != serialized:
        output.write_text(serialized, encoding="utf-8")
    print(json.dumps({"ticker": result["ticker"], "quarter": args.quarter,
                      "status": result["status"], "fact_count": len(result["patch"]["facts"]),
                      "path": str(output.relative_to(ROOT)) if output.is_relative_to(ROOT) else str(output),
                      "reason": result["reason"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
