"""Build the small static EPS marker feed from per-quarter source JSON files."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
rows = []
all_records = []
for path in sorted((ROOT / "database").glob("*/earnings/*/eps-surprise.json")):
    item = json.loads(path.read_text(encoding="utf-8"))
    all_records.append(item)
    if item.get("result") not in {"beat", "miss", "in_line"}:
        continue
    if not item.get("report_date"):
        continue
    rows.append({key: item.get(key) for key in
        ("ticker", "quarter", "report_date", "actual_eps", "consensus_eps", "difference", "surprise_pct", "result", "currency")})
out = ROOT / "data" / "eps_chart_markers.json"
out.write_text(json.dumps({"records": rows}, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
by_company = {}
for item in all_records:
    ticker = item.get("ticker")
    if ticker:
        by_company[ticker] = by_company.get(ticker, 0) + 1
dates = sorted(item["report_date"] for item in all_records if item.get("report_date"))
review_items = [f"{item.get('ticker')}_{item.get('quarter')}: EPS comparison needs review"
                for item in all_records
                if (item.get("result") == "unavailable" and item.get("review_status") != "resolved_unavailable")
                or (item.get("result") in {"beat", "miss", "in_line"}
                    and (item.get("actual_eps") is None or item.get("consensus_eps") is None))]
coverage_path = ROOT / "data" / "eps_surprise_coverage.json"
previous = json.loads(coverage_path.read_text(encoding="utf-8")) if coverage_path.exists() else {}
coverage = {"scope_start": previous.get("scope_start") or (dates[0] if dates else None),
            "scope_end": dates[-1] if dates else None,
            "companies": len(by_company), "records": len(all_records),
            "by_company": dict(sorted(by_company.items())), "review_items": review_items}
coverage_path.write_text(
    json.dumps(coverage, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
print(f"wrote {len(rows)} EPS chart markers")
