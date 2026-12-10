"""Focused release-gate checks; run with python tests/test_publish_latest_html.py."""

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "research-tools"
sys.path.insert(0, str(TOOLS))
spec = importlib.util.spec_from_file_location("publish_latest_html", TOOLS / "publish_latest_html.py")
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class HtmlPublicationGateTests(unittest.TestCase):
    def write_json(self, path, value):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value), encoding="utf-8")

    def complete_bundle(self, directory):
        source = {"source_id": "issuer", "url": "https://example.com/results",
                  "is_company_official": True}
        coverage = {topic: {"status": "complete", "source_ids": ["issuer"]}
                    for topic in module.TOPICS}
        period = {"period_id": "2026Q4", "fiscal_year": 2026, "fiscal_quarter": 4,
                  "quarter_end": "2026-11-01", "status": "reported", "research_coverage": coverage}
        def fact(metric, entity, value):
            return {"fact_id": metric + entity, "period_id": "2026Q4", "period_type": "quarter",
                    "metric_id": metric, "entity_id": entity, "value": value,
                    "value_status": "reported", "source_id": "issuer", "locator": "release table"}
        facts = [fact("consolidated_revenue", "group", 100),
                 fact("consolidated_operating_profit", "group", 20),
                 fact("segment_revenue", "business_a", 60),
                 fact("segment_revenue", "business_b", 40),
                 fact("ocf", "group", 25), fact("cash_capex", "group", 8)]
        for name, records in {"sources": [source], "periods": [period], "facts": facts,
                              "classification": [], "guidance": []}.items():
            self.write_json(directory / (name + ".json"), {"records": records})
        self.write_json(directory / "report-view.json", {"research_status": "financial_history_draft"})

    def test_complete_latest_period_passes_gate(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            self.complete_bundle(directory)
            with patch.object(module, "validate", return_value={"ok": True, "errors": []}):
                self.assertEqual(module.data_gate(directory, "2026Q4"), [])

    def test_missing_profit_and_research_coverage_block_release(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            self.complete_bundle(directory)
            path = directory / "facts.json"
            payload = json.loads(path.read_text(encoding="utf-8"))
            payload["records"] = [row for row in payload["records"]
                                  if row["metric_id"] != "consolidated_operating_profit"]
            self.write_json(path, payload)
            period_path = directory / "periods.json"
            periods = json.loads(period_path.read_text(encoding="utf-8"))
            del periods["records"][0]["research_coverage"]["business_classification"]
            self.write_json(period_path, periods)
            with patch.object(module, "validate", return_value={"ok": True, "errors": []}):
                reasons = module.data_gate(directory, "2026Q4")
            self.assertTrue(any("group profit" in reason for reason in reasons))
            self.assertTrue(any("business_classification" in reason for reason in reasons))

    def test_future_release_keeps_existing_html_unchanged(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            existing = root / "database" / "AVGO" / "html-research" / "output" / "overview.html"
            existing.parent.mkdir(parents=True)
            existing.write_text("approved report", encoding="utf-8")
            result = module.publish("AVGO", "2027Q1", root)
            self.assertEqual(result["status"], "pending")
            self.assertEqual(existing.read_text(encoding="utf-8"), "approved report")

    def test_existing_latest_html_without_review_is_not_complete(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            packet = root / "database" / "AVGO" / "earnings" / "2026Q4" / "materials" / "analysis.json"
            self.write_json(packet, {"official_release_confirmed": True})
            existing = root / "database" / "AVGO" / "html-research" / "output" / "overview.html"
            existing.parent.mkdir(parents=True)
            original = '<script>window.REPORT_DATA={"last_quarter":"2026Q4"};\n</script>'
            existing.write_text(original, encoding="utf-8")
            result = module.publish("AVGO", "2026Q4", root)
            self.assertEqual(result["status"], "existing_unverified")
            self.assertIn("missing structured data", result["reasons"][0])
            self.assertEqual(existing.read_text(encoding="utf-8"), original)

    def test_existing_latest_html_still_requires_browser_check(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            packet = root / "database" / "AVGO" / "earnings" / "2026Q4" / "materials" / "analysis.json"
            self.write_json(packet, {"official_release_confirmed": True})
            existing = root / "database" / "AVGO" / "html-research" / "output" / "overview.html"
            existing.parent.mkdir(parents=True)
            original = '<script>window.REPORT_DATA={"last_quarter":"2026Q4"};\n</script>'
            existing.write_text(original, encoding="utf-8")
            def render(_, path):
                path.write_text(original, encoding="utf-8")
            with patch.object(module, "data_gate", return_value=[]), \
                 patch.object(module, "build_report", side_effect=render), \
                 patch.object(module, "verify", return_value={"ok": True, "errors": []}), \
                 patch.object(module, "browser_check", side_effect=[
                     {"ok": False, "errors": ["chart not drawn"]},
                     {"ok": True, "errors": []}]):
                failed = module.publish("AVGO", "2026Q4", root)
                self.assertEqual(failed["status"], "existing_unverified")
                self.assertEqual(existing.read_text(encoding="utf-8"), original)
                accepted = module.publish("AVGO", "2026Q4", root)
                self.assertEqual(accepted["status"], "current")

    def test_browser_failure_preserves_approved_report_then_pass_promotes(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            packet = root / "database" / "AVGO" / "earnings" / "2026Q4" / "materials" / "analysis.json"
            self.write_json(packet, {"official_release_confirmed": True})
            existing = root / "database" / "AVGO" / "html-research" / "output" / "overview.html"
            existing.parent.mkdir(parents=True)
            original = '<script>window.REPORT_DATA={"last_quarter":"2026Q3"};\n</script>'
            replacement = '<script>window.REPORT_DATA={"last_quarter":"2026Q4"};\n</script>'
            existing.write_text(original, encoding="utf-8")
            def render(_, path):
                path.write_text(replacement, encoding="utf-8")
            with patch.object(module, "data_gate", return_value=[]), \
                 patch.object(module, "build_report", side_effect=render), \
                 patch.object(module, "verify", return_value={"ok": True, "errors": []}), \
                 patch.object(module, "browser_check", side_effect=[
                     {"ok": False, "errors": ["chart not drawn"]},
                     {"ok": True, "errors": []}]):
                blocked = module.publish("AVGO", "2026Q4", root)
                self.assertEqual(blocked["status"], "pending")
                self.assertEqual(existing.read_text(encoding="utf-8"), original)
                accepted = module.publish("AVGO", "2026Q4", root)
                self.assertEqual(accepted["status"], "published")
                self.assertEqual(existing.read_text(encoding="utf-8"), replacement)

    def test_fiscal_period_resolves_from_event_end_and_release_date(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.write_json(root / "database/CSCO/html-research/data/periods.json", {
                "records": [{"period_id": "FY2027Q1", "quarter_end": "2026-10-24",
                             "calendar_quarter": "2026Q4"}]})
            self.write_json(root / "database/CSCO/earnings/2026Q4/event.json",
                            {"period_end": "2026-10-24"})
            self.assertEqual(module.period_for("CSCO", "2026Q4", root), "FY2027Q1")
            self.write_json(root / "database/AAPL/html-research/data/periods.json", {
                "records": [{"period_id": "FY2026Q4", "quarter_end": "2026-09-26",
                             "calendar_quarter": "2026Q3", "earnings_published_at": "2026-11-03"}]})
            self.write_json(root / "database/AAPL/earnings/2026Q4/eps-surprise.json",
                            {"report_date": "2026-11-02"})
            self.assertEqual(module.period_for("AAPL", "2026Q4", root), "FY2026Q4")
            self.assertEqual(module.period_for("AAPL", "2027Q1", root), "2027Q1")


if __name__ == "__main__":
    unittest.main()
