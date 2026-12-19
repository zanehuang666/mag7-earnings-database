"""Promote one newest-quarter HTML only after sourced data and browser gates pass.

Official packet discovery is not a replacement for the company's detailed
segment, product, profit, cash-flow and guidance research. This script never
fills missing facts or marks a diagnostic page as complete.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RENDERER = ROOT / "research-tools" / "report-renderer" / "scripts"
sys.path.insert(0, str(RENDERER))
from build_report import build as build_report  # noqa: E402
from validate_data import load_bundle, validate  # noqa: E402
from verify_report import verify  # noqa: E402

from html_browser_smoke import check as browser_check  # noqa: E402

TOPICS = ("source", "business_classification", "revenue", "profit", "cash_flow", "guidance", "quantity_price")
DONE = {"complete", "confirmed_not_disclosed", "not_applicable"}
NUMERIC = (int, float)
AUTHORED_STATUSES = {"financial_history_draft", "reference_only", "verified"}


def load(path: Path, default):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


def calendar_quarter(raw: str) -> str | None:
    try:
        value = date.fromisoformat(raw[:10])
    except (TypeError, ValueError):
        return None
    return f"{value.year}Q{(value.month - 1) // 3 + 1}"


def period_for(ticker: str, quarter: str, root: Path = ROOT) -> str:
    """Resolve the HTML fiscal label from source dates, never a fixed company offset.

    Earnings folders are not uniformly keyed: some use quarter-end calendar
    quarters and others use release calendar quarters. A guessed fiscal period
    could put a new result on the wrong chart, so ambiguity falls back to the
    folder key and the publication gate will keep the report pending.
    """
    folder = root / "database" / ticker.upper() / "earnings" / quarter
    data = root / "database" / ticker.upper() / "html-research" / "data"
    periods = load(data / "periods.json", {}).get("records") or []
    event = load(folder / "event.json", {})
    packet = load(folder / "materials" / "analysis.json", {})
    eps = load(folder / "eps-surprise.json", {})
    explicit = packet.get("fiscal_period") or event.get("fiscal_period")
    if explicit and any(row.get("period_id") == explicit for row in periods):
        return explicit
    period_end = event.get("period_end") or packet.get("period_end")
    if explicit and period_end and re.fullmatch(r"FY20\d{2}Q[1-4]", explicit):
        return explicit  # Correctly name a newly released quarter before its report data exists.
    if not periods:
        return quarter
    release = (packet.get("release_date") or event.get("release_date")
               or event.get("earnings_date") or eps.get("report_date"))

    def unique(rows: list[dict]) -> str | None:
        ids = {row.get("period_id") for row in rows if row.get("period_id")}
        return next(iter(ids)) if len(ids) == 1 else None

    if period_end:
        found = unique([row for row in periods if row.get("quarter_end") == period_end])
        if found:
            return found
    if release:
        try:
            released = date.fromisoformat(release[:10])
        except ValueError:
            released = None
        if released:
            rows = []
            for row in periods:
                published = row.get("earnings_published_at")
                if published:
                    try:
                        gap = abs((date.fromisoformat(published[:10]) - released).days)
                    except ValueError:
                        continue
                    if gap <= 7:
                        rows.append((gap, row))
            if rows:
                minimum = min(gap for gap, _ in rows)
                found = unique([row for gap, row in rows if gap == minimum])
                if found:
                    return found
    found = unique([row for row in periods if row.get("calendar_quarter") == quarter])
    if found:
        return found
    found = unique([row for row in periods if calendar_quarter(row.get("quarter_end")) == quarter])
    if found:
        return found
    found = unique([row for row in periods if row.get("period_id") == quarter])
    return found or quarter


def html_last_quarter(path: Path) -> str | None:
    if not path.exists():
        return None
    match = re.search(r"window\.REPORT_DATA=(.*?);\s*\n", path.read_text(encoding="utf-8"), re.S)
    if not match:
        return None
    try:
        return json.loads(match.group(1)).get("last_quarter")
    except json.JSONDecodeError:
        return None


def sourced_number(row: dict, official: set[str]) -> bool:
    return (row.get("period_type") == "quarter" and isinstance(row.get("value"), NUMERIC)
            and not isinstance(row.get("value"), bool) and row.get("value_status") not in
            {"not_disclosed", "not_found", "not_applicable", "incomparable", "pending_filing"}
            and row.get("source_id") in official and bool(row.get("locator")))


def data_gate(data_dir: Path, target: str) -> list[str]:
    reasons = []
    required = ("sources", "periods", "facts", "classification", "guidance", "report-view")
    missing = [name for name in required if not (data_dir / f"{name}.json").exists()]
    if missing:
        return ["missing structured data: " + ", ".join(missing)]
    view = load(data_dir / "report-view.json", {})
    if view.get("auto_generated_from_official_packets") or view.get("research_status") not in AUTHORED_STATUSES:
        reasons.append("author-reviewed five-file report is unavailable")
    bundle = load_bundle(data_dir)
    official = {row.get("source_id") for row in bundle["sources"]
                if row.get("is_company_official") is True and not row.get("is_review_fixture")
                and str(row.get("url", "")).startswith("https://")}
    periods = [row for row in bundle["periods"] if row.get("period_id") == target]
    if len(periods) != 1 or periods[0].get("status") != "reported" or not periods[0].get("quarter_end"):
        return reasons + [f"{target}: reported quarter with period end is absent"]
    period = periods[0]
    if any((row.get("quarter_end") or "") > period["quarter_end"] and row.get("status") == "reported"
           for row in bundle["periods"]):
        reasons.append(f"{target}: report data already contains a later released quarter")
    coverage = period.get("research_coverage") or {}
    for topic in TOPICS:
        item = coverage.get(topic) or {}
        if item.get("status") not in DONE or not set(item.get("source_ids") or []).intersection(official):
            reasons.append(f"{target}: {topic} lacks official-source review")
        elif item["status"] != "complete" and not item.get("note"):
            reasons.append(f"{target}: {topic} missing disclosure explanation")
    facts = [row for row in bundle["facts"] if row.get("period_id") == target and sourced_number(row, official)]
    metrics = {row.get("metric_id") for row in facts}
    if "consolidated_revenue" not in metrics:
        reasons.append(f"{target}: sourced group revenue missing")
    if not metrics.intersection({"consolidated_operating_profit", "consolidated_net_profit", "operating_profit", "net_profit"}):
        reasons.append(f"{target}: sourced group profit missing")
    split = [row for row in facts if row.get("metric_id") in
             {"segment_revenue", "reported_segment_revenue", "platform_revenue", "business_unit_revenue", "product_revenue"}]
    if len({row.get("entity_id") for row in split}) < 2:
        reasons.append(f"{target}: sourced business or product revenue split missing")
    if coverage.get("cash_flow", {}).get("status") == "complete" and not {"ocf", "cash_capex"}.issubset(metrics):
        reasons.append(f"{target}: operating cash flow and cash CapEx must both be sourced")
    report = validate(bundle, allow_review_sources=False)
    reasons.extend(report["errors"])
    return reasons


def publish(ticker: str, quarter: str, root: Path = ROOT, *, check_only: bool = False) -> dict:
    ticker = ticker.upper()
    target = period_for(ticker, quarter, root)
    folder = root / "database" / ticker / "earnings" / quarter
    packet = load(folder / "materials" / "analysis.json", {})
    eps = load(folder / "eps-surprise.json", {})
    released = bool(packet.get("official_release_confirmed")) or (eps.get("actual_eps") is not None
        and eps.get("result") in {"beat", "miss", "in_line"} and bool(eps.get("source_url") and eps.get("report_date")))
    result = {"ticker": ticker, "quarter": quarter, "html_period": target, "status": "pending", "reasons": []}
    if not released:
        result["reasons"] = ["official release or independently sourced EPS result is absent"]
        return result
    html_root = root / "database" / ticker / "html-research"
    output = html_root / "output" / "overview.html"
    already_current = html_last_quarter(output) == target
    if not output.exists() or html_last_quarter(output) is None:
        result["reasons"] = ["authored five-file HTML baseline is unavailable"]
        return result
    data_dir = html_root / "data"
    try:
        reasons = data_gate(data_dir, target)
    except (ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
        if already_current:
            result["status"] = "existing_unverified"
        result["reasons"] = [f"structured data invalid: {exc}"]
        return result
    if reasons:
        if already_current:
            result["status"] = "existing_unverified"
        result["reasons"] = reasons
        return result
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(prefix="html-release-", suffix=".html", dir=output.parent,
                                     delete=False) as handle:
        candidate = Path(handle.name)
    try:
        build_report(data_dir, candidate)
        static = verify(candidate)
        if not static["ok"]:
            if already_current:
                result["status"] = "existing_unverified"
            result["reasons"] = ["static report check: " + "; ".join(static["errors"])]
            return result
        if html_last_quarter(candidate) != target:
            if already_current:
                result["status"] = "existing_unverified"
            result["reasons"] = [f"rendered report does not end at {target}"]
            return result
        browser = browser_check(candidate)
        if not browser["ok"]:
            if already_current:
                result["status"] = "existing_unverified"
            result["reasons"] = ["browser report check: " + "; ".join(browser["errors"])]
            return result
        if already_current and candidate.read_bytes() == output.read_bytes():
            result["status"] = "current"
            return result
        if check_only:
            result["status"] = "ready"
        else:
            os.replace(candidate, output)
            result["status"] = "published"
        return result
    except (OSError, ValueError, RuntimeError) as exc:
        if already_current:
            result["status"] = "existing_unverified"
        result["reasons"] = [f"report build failed: {exc}"]
        return result
    finally:
        candidate.unlink(missing_ok=True)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--ticker", required=True)
    parser.add_argument("--quarter", required=True, help="Company earnings folder quarter")
    parser.add_argument("--check-only", action="store_true")
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    result = publish(args.ticker, args.quarter, check_only=args.check_only)
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False))
    if result["status"] not in {"current", "ready", "published"}:
        raise SystemExit(2)


if __name__ == "__main__":
    main()
