"""Render AVGO's mixed semiconductor segment without mislabeling product profit.

The hardware skill's fixed model routes profit with the parent classification.
For Broadcom, the source ledger classifies the parent segment as mixed whenever
its AI product amount is disclosed.  This renderer keeps the *reported segment*
profit visible under an explicitly named segment-profit chart.  It does not
allocate that profit to either AI or non-AI products.
"""

import json
import sys
from copy import deepcopy
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "database" / "AVGO" / "html-research" / "data"
OUTPUT = ROOT / "database" / "AVGO" / "html-research" / "output" / "overview.html"
SKILL_SCRIPTS = Path.home() / ".codex" / "skills" / "hardware-earnings-report" / "scripts"
sys.path.insert(0, str(SKILL_SCRIPTS))

from render_html import render  # noqa: E402
from report_model import build_model  # noqa: E402
from validate_data import load_bundle, validate  # noqa: E402


def main():
    source = load_bundle(DATA)
    result = validate(source)
    if not result["ok"]:
        raise ValueError("AVGO data validation failed: " + "; ".join(result["errors"]))
    metadata = json.loads((DATA / "report-view.json").read_text(encoding="utf-8"))
    bundle = deepcopy(source)
    ai_quarters = {
        f["period_id"] for f in bundle["facts"]
        if f.get("metric_id") == "ai_revenue" and f.get("period_type") == "quarter"
        and isinstance(f.get("value"), (int, float))
    }
    for fact in bundle["facts"]:
        if (fact.get("metric_id") == "segment_operating_profit"
                and fact.get("entity_id") == "semiconductor_solutions"
                and fact.get("period_id") in ai_quarters
                and isinstance(fact.get("value"), (int, float))):
            # This is the issuer's actual *whole segment* profit.  The routing
            # flag only puts it on the chart named "reported segment profit".
            fact["profit_proxy"] = {"is_proxy": False, "placement_side": "traditional"}
    model = build_model(bundle, metadata)
    charts = {chart["id"]: chart for chart in model["charts"]}
    charts["g3"]["title"] = "03｜正式分部利润及总部调节（含 AI）"
    charts["g4"]["title"] = "04｜正式分部利润率（含 AI）"
    for row in charts["g1"]["series"]:
        if row["key"] == "semiconductor_solutions__unclassified":
            row["name"] = "Semiconductor solutions（混合分部）"
    render(model, OUTPUT)
    page = OUTPUT.read_text(encoding="utf-8")
    page = page.replace('href="#traditional-profit">传统业务利润情况</a>',
                        'href="#traditional-profit">正式分部利润</a>')
    page = page.replace('id="traditional-profit">传统业务利润情况</h3>',
                        'id="traditional-profit">正式分部利润（含 AI）</h3>')
    OUTPUT.write_text(page, encoding="utf-8")
    print(json.dumps({
        "output": str(OUTPUT), "quarters": len(model["quarters"]),
        "charts": len(model["charts"]), "ai_product_quarters": len(ai_quarters),
        "data_report": result,
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
