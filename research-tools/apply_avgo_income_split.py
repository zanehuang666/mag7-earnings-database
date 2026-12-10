"""Show Broadcom's disclosed AI product and the matching non-AI revenue proxy.

The issuer reports AI semiconductor revenue rounded to $0.1 billion.  The
remainder of semiconductor revenue is therefore a *derived approximation*,
not a separately reported product.  Formal segment revenue and profit stay
in the ledger at their disclosed values.
"""

import json
from copy import deepcopy
from datetime import date
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "database" / "AVGO" / "html-research" / "data"
TAG = "avgo_disclosed_ai_split_v1"


def read(name):
    return json.loads((DATA / f"{name}.json").read_text(encoding="utf-8"))


def save(name, payload):
    payload["updated_at"] = date.today().isoformat()
    (DATA / f"{name}.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def quarter_fact(facts, quarter, metric, entity="group"):
    rows = [
        f for f in facts
        if f.get("period_id") == quarter and f.get("period_type") == "quarter"
        and f.get("metric_id") == metric and f.get("entity_id") == entity
        and isinstance(f.get("value"), (int, float))
    ]
    if len(rows) != 1:
        raise ValueError(f"Expected one {quarter} {metric} {entity}; found {len(rows)}")
    return rows[0]


def derived(base, *, fact_id, metric, entity, parent, value, name, inputs, precision):
    row = deepcopy(base)
    row.update({
        "fact_id": fact_id,
        "metric_id": metric,
        "original_metric_name": name,
        "entity_id": entity,
        "parent_entity_id": parent,
        "entity_level": "product_category" if metric == "product_revenue" else "group",
        "value": value,
        "value_status": "derived",
        "value_precision": precision,
        "definition_version": TAG,
        "locator": "由同季度公司披露的收入差额计算；AI 金额按十亿美元一位小数披露",
        "derivation": {
            "formula": " - ".join(x[0] for x in inputs),
            "input_fact_ids": [x[1] for x in inputs],
            "rounding": "AI semiconductor revenue is issuer-rounded to USD 0.1 billion",
        },
        TAG: True,
    })
    row.pop("side", None)
    row.pop("display_selected", None)
    if metric == "product_revenue":
        row["is_exhaustive_child_set"] = True
    return row


def main():
    facts_doc = read("facts")
    classes_doc = read("classification")
    periods_doc = read("periods")
    guidance_doc = read("guidance")
    view_doc = read("report-view")
    facts = [f for f in facts_doc["records"] if not f.get(TAG)]
    classes = [c for c in classes_doc["records"] if not c.get(TAG)]
    guidance = [g for g in guidance_doc["records"] if not g.get(TAG)]
    quarters = [p["period_id"] for p in periods_doc["records"] if p["status"] == "reported"]
    ai_by_quarter = {
        q: quarter_fact(facts, q, "ai_revenue")
        for q in quarters if any(
            f.get("period_id") == q and f.get("period_type") == "quarter"
            and f.get("metric_id") == "ai_revenue" and isinstance(f.get("value"), (int, float))
            for f in facts
        )
    }

    for q, ai in ai_by_quarter.items():
        group = quarter_fact(facts, q, "consolidated_revenue")
        semi = quarter_fact(facts, q, "segment_revenue", "semiconductor_solutions")
        software = quarter_fact(facts, q, "segment_revenue", "infrastructure_software")
        if semi["value"] + software["value"] != group["value"] or not 0 < ai["value"] < semi["value"]:
            raise ValueError(f"{q}: official segment/AI revenue does not reconcile")
        # These three facts form two disjoint chart sides.  The non-AI chip
        # category is explicitly labeled as a rounded residual.
        facts.extend([
            derived(group, fact_id=f"{TAG}:{q}:traditional_total", metric="traditional_revenue",
                    entity="group", parent="group", value=group["value"] - ai["value"],
                    name="非 AI 收入代理（近似）", inputs=[("集团收入", group["fact_id"]), ("AI 半导体收入", ai["fact_id"])],
                    precision="approximate"),
            derived(semi, fact_id=f"{TAG}:{q}:non_ai_semiconductor", metric="product_revenue",
                    entity="non_ai_semiconductor", parent="semiconductor_solutions",
                    value=semi["value"] - ai["value"], name="非 AI 半导体近似余量",
                    inputs=[("半导体分部收入", semi["fact_id"]), ("AI 半导体收入", ai["fact_id"])],
                    precision="approximate"),
            derived(ai, fact_id=f"{TAG}:{q}:ai_semiconductor_product", metric="product_revenue",
                    entity="ai_semiconductor", parent="semiconductor_solutions", value=ai["value"],
                    name="AI 半导体（公司约数）", inputs=[("公司披露 AI 半导体收入", ai["fact_id"])],
                    precision="rounded"),
        ])

    # The semiconductor segment mixes AI and non-AI revenue in quarters with
    # a disclosed AI amount.  Its reported profit remains an unsplit segment
    # fact, never allocated to either product in the source ledger.
    original = next(c for c in classes if c["classification_id"] == "tier2:semiconductor_solutions")
    classes.remove(original)
    current_side = None
    start = None
    windows = []
    for q in quarters:
        side = "unclassified" if q in ai_by_quarter else "traditional"
        if side != current_side:
            if start is not None:
                windows.append((start, previous, current_side))
            start, current_side = q, side
        previous = q
    windows.append((start, previous, current_side))
    for i, (start, end, side) in enumerate(windows):
        entry = deepcopy(original)
        entry.update({
            "classification_id": "tier2:semiconductor_solutions" if i == 0 else f"{TAG}:semiconductor:{start}",
            "valid_from_period_id": start,
            "valid_to_period_id": end,
            "side": side,
            "source_id": quarter_fact(facts, start, "segment_revenue", "semiconductor_solutions")["source_id"],
            "locator": "Reported semiconductor solutions segment; AI product amount separately disclosed only in selected quarters",
            "ai_proxy_basis": "Disclosed AI semiconductor product is split out; mixed parent segment not assigned wholly to AI or traditional" if side == "unclassified" else "AI product amount not disclosed for this quarter; segment retained as a traditional-side reporting proxy",
            "break_from_previous": i > 0,
        })
        if i:
            entry[TAG] = True
        classes.append(entry)
    classes.append({
        "classification_id": f"{TAG}:non_ai_semiconductor",
        "entity_id": "non_ai_semiconductor",
        "official_name": "非 AI 半导体近似余量",
        "parent_entity_id": "semiconductor_solutions",
        "entity_level": "product_category",
        "valid_from_period_id": min(ai_by_quarter),
        "valid_to_period_id": max(ai_by_quarter),
        "source_id": ai_by_quarter[min(ai_by_quarter)]["source_id"],
        "locator": "Issuer AI semiconductor revenue subtracted from issuer semiconductor segment revenue; rounding-limited derived remainder",
        "side": "traditional",
        "classification_status": "financial_history_draft",
        TAG: True,
    })
    classes_doc["records"] = classes
    facts_doc["records"] = facts

    source = "avgo_fy2026q4_release"
    guidance.extend([
        {
            "guidance_id": f"{TAG}:2027Q1:revenue", "issued_at": "2026-12-09",
            "source_id": source, "locator": "First Quarter Fiscal Year 2027 Business Outlook",
            "target_period_id": "2027Q1", "metric_id": "consolidated_revenue",
            "original_wording": "First quarter revenue guidance of approximately $38.7 billion",
            "guidance_kind": "point", "point": 38700, "unit": "USD millions", "currency": "USD",
            "gaap_basis": "company outlook", "definition_version": "FY2027Q1",
            "display_mode": "reported_amount", "comparability_status": "future", "hit_status": "pending",
            TAG: True,
        },
        {
            "guidance_id": f"{TAG}:2027Q1:ai", "issued_at": "2026-12-09",
            "source_id": source, "locator": "CEO Hock Tan statement in FY2026Q4 earnings release",
            "target_period_id": "2027Q1", "metric_id": "ai_revenue",
            "original_wording": "We expect AI semiconductor revenue of $26.0 billion",
            "guidance_kind": "point", "point": 26000, "unit": "USD millions", "currency": "USD",
            "gaap_basis": "company outlook", "definition_version": "FY2027Q1",
            "display_mode": "reported_amount", "comparability_status": "future", "hit_status": "pending",
            TAG: True,
        },
    ])
    guidance_doc["records"] = guidance
    view_doc["traditional_intro"] = (
        "已披露 AI 半导体金额的季度，传统收入按集团减 AI 产品收入计算；"
        "因 AI 金额只披露到十亿美元一位小数，非 AI 半导体余量为近似值。"
        "正式半导体分部利润包含 AI 与非 AI，不拆分至两类产品。"
    )
    view_doc["ai_intro"] = (
        "AI 半导体为公司直接披露的产品收入，属于半导体分部；"
        "FY2027Q1 公司指引约 260 亿美元。"
    )
    view_doc.setdefault("chart_context_notes", {})["g2"] = (
        "非 AI 半导体余量＝半导体分部收入－公司披露的 AI 半导体约数；"
        "无 AI 产品金额的季度仍按正式分部列示，跨口径季度不计算同比。"
    )
    view_doc["chart_context_notes"]["g3"] = "正式分部利润包含 AI 与非 AI；不拆分产品利润。"
    view_doc["chart_context_notes"]["g5"] = "公司直接披露的 AI 半导体收入；FY2027Q1 指引约 260 亿美元。"
    for name, doc in (("facts", facts_doc), ("classification", classes_doc), ("guidance", guidance_doc), ("report-view", view_doc)):
        save(name, doc)
    print(f"AVGO: split {len(ai_by_quarter)} quarters with issuer-reported AI product revenue")


if __name__ == "__main__":
    main()
