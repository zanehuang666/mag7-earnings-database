"""Apply the issuer's FY2026Q4 release to Broadcom's authored HTML data.

Run after the historical segment/cash-flow rebuilds. Segment operating profit
remains pending until the FY2026 Form 10-K provides a reconcilable breakdown.
"""

import json
from copy import deepcopy
from datetime import date
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "database" / "AVGO" / "html-research" / "data"
AUDIT = ROOT / "database" / "AVGO" / "html-research" / "checks" / "fy2026q4-press-release.json"
PERIOD = "2026Q4"
SOURCE = "avgo_fy2026q4_release"


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write(path, payload):
    payload["updated_at"] = date.today().isoformat()
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main():
    audit = read(AUDIT)
    assert audit["period_id"] == PERIOD
    reported = audit["reported"]
    assert reported["semiconductor_solutions_revenue"] + reported["infrastructure_software_revenue"] == reported["consolidated_revenue"]
    assert reported["ocf"] - reported["cash_capex"] == reported["company_reported_fcf"]

    paths = {name: DATA / f"{name}.json" for name in ("periods", "sources", "facts", "classification")}
    bundles = {name: read(path) for name, path in paths.items()}
    periods = bundles["periods"]["records"]
    periods[:] = [row for row in periods if row["period_id"] != PERIOD]
    periods.append({
        "period_id": PERIOD, "fiscal_year": 2026, "fiscal_quarter": 4,
        "fiscal_label": "2026Q4（日历归档）", "quarter_end": audit["quarter_end"],
        "status": "reported", "comparability_events": ["以报告期末所在日历季度归档；不等于公司财年季度。"],
    })

    sources = bundles["sources"]["records"]
    sources[:] = [row for row in sources if row["source_id"] != SOURCE]
    sources.append({
        "source_id": SOURCE, "publisher": "Broadcom Inc. via PRNewswire",
        "document_type": "issuer earnings release", "title": audit["source_title"],
        "url": audit["source_url"], "published_at": audit["published_at"],
        "is_company_official": True,
    })

    facts = bundles["facts"]["records"]
    facts[:] = [row for row in facts if not row.get("avgo_fy2026q4_release_research")]
    base = next(row for row in facts if row["metric_id"] == "consolidated_revenue")

    def add(metric, entity, value, locator, *, original=None, parent="group", level="group", status="reported", precision="exact", side=None, derivation=None):
        fid = f"avgo_release:{PERIOD}:{metric}:{entity}"
        row = deepcopy(base)
        row.update({
            "fact_id": fid, "period_id": PERIOD, "period_type": "quarter",
            "metric_id": metric, "original_metric_name": original or metric,
            "entity_id": entity, "parent_entity_id": parent, "entity_level": level,
            "value": value, "value_status": status, "source_id": SOURCE,
            "locator": locator, "definition_version": "AVGO-FY2026Q4-issuer-release",
            "accounting_scope": "consolidated" if entity == "group" else "reportable_segment",
            "value_precision": precision, "avgo_fy2026q4_release_research": True,
        })
        row.pop("side", None)
        row.pop("derivation", None)
        if side:
            row["side"] = side
        if derivation:
            row["derivation"] = derivation
        facts.append(row)
        return fid

    add("consolidated_revenue", "group", reported["consolidated_revenue"],
        "Fourth Quarter Fiscal Year 2026 Financial Highlights, Revenue, Q4 26", original="Revenue")
    add("consolidated_operating_profit", "group", reported["consolidated_operating_profit"],
        "Fourth Quarter Fiscal Year 2026 Financial Highlights, GAAP Operating income, Q4 26", original="Operating income")
    add("segment_revenue", "semiconductor_solutions", reported["semiconductor_solutions_revenue"],
        "Revenue by segment, Semiconductor solutions, Q4 26", original="Semiconductor solutions net revenue", level="reportable_segment")
    add("segment_revenue", "infrastructure_software", reported["infrastructure_software_revenue"],
        "Revenue by segment, Infrastructure software, Q4 26", original="Infrastructure software net revenue", level="reportable_segment")
    add("ai_revenue", "group", reported["ai_semiconductor_revenue_rounded"],
        "CEO Hock Tan quote: Q4 AI semiconductor revenue of $22.3 billion", original="AI semiconductor revenue",
        precision="rounded", side="ai")
    for entity in ("semiconductor_solutions", "infrastructure_software"):
        add("segment_operating_profit", entity, None,
            "Segment operating income not disclosed in FY2026Q4 earnings release; pending Form 10-K",
            original="Segment operating income", level="reportable_segment", status="pending_filing")
    add("corporate_adjustment", "unallocated_expenses", None,
        "Unallocated expenses not disclosed in FY2026Q4 earnings release; pending Form 10-K",
        original="Unallocated expenses", level="adjustment", status="pending_filing")
    ocf_id = add("ocf", "group", reported["ocf"],
        "Non-GAAP Financial Data, Net cash provided by operating activities, Q4 26",
        original="Net cash provided by operating activities")
    capex_id = add("cash_capex", "group", reported["cash_capex"],
        "Non-GAAP Financial Data, Purchases of property, plant and equipment, Q4 26 (cash outflow magnitude)",
        original="Purchases of property, plant and equipment")
    add("company_reported_fcf", "group", reported["company_reported_fcf"],
        "Non-GAAP Financial Data, Free cash flow, Q4 26", original="Free cash flow")
    add("derived_fcf", "group", reported["ocf"] - reported["cash_capex"],
        "Research FCF = reported Q4 operating cash flow - reported Q4 cash PP&E purchases",
        original="Research free cash flow", status="derived",
        derivation={"formula": "ocf - cash_capex", "input_fact_ids": [ocf_id, capex_id]})

    for row in bundles["classification"]["records"]:
        if row.get("classification_id") in {
            "tier2:semiconductor_solutions", "tier2:infrastructure_software",
            "tier2:unallocated_expenses", "tier2:ai_semiconductor",
        }:
            row["valid_to_period_id"] = PERIOD

    for name, path in paths.items():
        write(path, bundles[name])
    view_path = DATA / "report-view.json"
    view = read(view_path)
    view["traditional_intro"] = (
        f"2026Q4 集团 GAAP 营业利润 {reported['consolidated_operating_profit'] / 100:.2f} 亿美元；"
        "分部营业利润待年度 10-K 披露。"
    )
    view_path.write_text(json.dumps(view, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("AVGO FY2026Q4: revenue, group profit, AI revenue and cash flow applied; segment profit pending Form 10-K")


if __name__ == "__main__":
    main()
