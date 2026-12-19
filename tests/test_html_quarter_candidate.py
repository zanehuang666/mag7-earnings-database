import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "research-tools"
sys.path.insert(0, str(TOOLS))
spec = importlib.util.spec_from_file_location("html_quarter_candidate", TOOLS / "html_quarter_candidate.py")
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class HtmlQuarterCandidateTests(unittest.TestCase):
    def packet(self, root, ticker, quarter, facts):
        folder = Path(root) / "database" / ticker / "earnings" / quarter
        packet = folder / "materials" / "analysis.json"
        packet.parent.mkdir(parents=True, exist_ok=True)
        packet.write_text(json.dumps({"official_release_confirmed": True,
            "verification_status": "official_filing_text_collected",
            "sources": ["https://www.sec.gov/Archives/edgar/data/1/report.htm"],
            "cutoff": "2026-11-10T23:59:59Z", "facts": facts}), encoding="utf-8")
        (folder / "event.json").write_text(json.dumps({"period_end": "2026-09-30", "filing_form": "10-Q"}),
                                           encoding="utf-8")

    def test_only_standalone_quarter_values_enter_patch(self):
        with tempfile.TemporaryDirectory() as temp:
            self.packet(temp, "META", "2026Q3", [
                "Revenue: USD 64,601,000,000 (quarter; 2026-07-01 to 2026-09-30; US GAAP tag Revenues).",
                "Operating income: USD 12,988,000,000 (quarter; 2026-07-01 to 2026-09-30; US GAAP tag OperatingIncomeLoss).",
                "Operating cash flow: USD 99,000,000,000 (full fiscal year, not Q4 alone; 2025-10-01 to 2026-09-30; US GAAP tag NetCashProvidedByUsedInOperatingActivities)."])
            result = module.extract("META", "2026Q3", Path(temp))
            self.assertEqual(result["status"], "candidate_only")
            self.assertEqual(len(result["patch"]["facts"]), 2)
            self.assertEqual(result["patch"]["facts"][0]["value"], 64601.0)
            self.assertEqual(result["patch"]["periods"][0]["research_coverage"]["profit"]["status"], "not_verified")
            self.assertFalse((Path(temp) / "database" / "META" / "html-research").exists())

    def test_full_year_10k_cannot_become_q4(self):
        with tempfile.TemporaryDirectory() as temp:
            self.packet(temp, "META", "2026Q4", [
                "Revenue: USD 200,000,000,000 (full fiscal year, not Q4 alone; 2025-10-01 to 2026-09-30; US GAAP tag Revenues)."])
            result = module.extract("META", "2026Q4", Path(temp))
            self.assertEqual(result["status"], "pending")
            self.assertEqual(result["patch"]["facts"], [])

    def test_explicit_10k_q4_interval_enters_candidate_only(self):
        with tempfile.TemporaryDirectory() as temp:
            self.packet(temp, "META", "2026Q4", [
                "Revenue: USD 400,000,000,000 (full fiscal year, not Q4 alone; 2025-10-01 to 2026-09-30; US GAAP tag Revenues).",
                "Revenue: USD 105,000,000,000 (quarter; 2026-07-01 to 2026-09-30; US GAAP tag Revenues)."])
            root = Path(temp)
            (root / "database/META/earnings/2026Q4/event.json").write_text(json.dumps({
                "period_end": "2026-09-30", "filing_form": "10-K"}), encoding="utf-8")
            result = module.extract("META", "2026Q4", root)
            self.assertEqual(result["status"], "candidate_only")
            self.assertEqual(result["patch"]["facts"][0]["value"], 105000.0)
            self.assertEqual(result["patch"]["periods"][0]["research_coverage"]["revenue"]["status"],
                             "not_verified")

    def test_fiscal_period_uses_existing_html_label(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.packet(temp, "CSCO", "2026Q4", [
                "Revenue: USD 18,517,000,000 (quarter; 2026-07-26 to 2026-09-30; US GAAP tag Revenues)."])
            event = root / "database/CSCO/earnings/2026Q4/event.json"
            event.write_text(json.dumps({"period_end": "2026-09-30"}), encoding="utf-8")
            periods = root / "database/CSCO/html-research/data/periods.json"
            periods.parent.mkdir(parents=True, exist_ok=True)
            periods.write_text(json.dumps({"records": [{"period_id": "FY2027Q1",
                "quarter_end": "2026-09-30", "calendar_quarter": "2026Q4"}]}), encoding="utf-8")
            result = module.extract("CSCO", "2026Q4", root)
            self.assertEqual(result["status"], "candidate_only")
            self.assertEqual(result["html_period"], "FY2027Q1")
            self.assertEqual(result["patch"]["periods"][0]["fiscal_year"], 2027)
            self.assertEqual(result["patch"]["periods"][0]["fiscal_quarter"], 1)

    def test_issuer_release_preserves_numeric_excerpts_for_review(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            folder = root / "database/AVGO/earnings/2027Q1/materials"
            folder.mkdir(parents=True)
            (folder / "analysis.json").write_text(json.dumps({
                "official_release_confirmed": True,
                "verification_status": "sec_8k_earnings_exhibit_discovered",
                "release_date": "2027-03-10",
                "sources": ["https://www.sec.gov/Archives/edgar/data/1/ex991.htm"],
                "facts": ["Revenue $38.7 billion in the first quarter.",
                          "This page has navigation and no financial amount.",
                          "Operating cash flow was $15.2 billion."]}), encoding="utf-8")
            result = module.extract("AVGO", "2027Q1", root)
            self.assertEqual(result["status"], "candidate_only")
            self.assertEqual(len(result["review_evidence"]), 2)
            self.assertEqual(result["patch"]["facts"], [])
            self.assertEqual(result["patch"]["sources"][0]["url"],
                             "https://www.sec.gov/Archives/edgar/data/1/ex991.htm")

    def test_issuer_release_bootstraps_period_without_claiming_review(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            folder = root / "database/MU/earnings/2026Q4/materials"
            folder.mkdir(parents=True)
            (folder / "analysis.json").write_text(json.dumps({
                "official_release_confirmed": True,
                "verification_status": "sec_8k_earnings_exhibit_discovered",
                "fiscal_period": "FY2027Q1", "period_end": "2026-12-03",
                "sources": ["https://www.sec.gov/Archives/edgar/data/1/ex991.htm"],
                "facts": ["Revenue $63.61 billion."]}), encoding="utf-8")
            result = module.extract("MU", "2026Q4", root)
            self.assertEqual(result["html_period"], "FY2027Q1")
            self.assertEqual(result["patch"]["periods"][0]["quarter_end"], "2026-12-03")
            self.assertEqual(result["patch"]["periods"][0]["research_coverage"]["revenue"]["status"],
                             "not_verified")


if __name__ == "__main__":
    unittest.main()
