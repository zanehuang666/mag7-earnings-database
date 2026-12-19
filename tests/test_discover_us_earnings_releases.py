import importlib.util
import json
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / "research-tools" / "discover_us_earnings_releases.py"
SPEC = importlib.util.spec_from_file_location("discover_us_earnings_releases", SCRIPT)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


def put(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")


class DiscoverUsEarningsTest(unittest.TestCase):
    def test_explicit_fiscal_period_and_end_are_captured_from_issuer_release(self):
        release = ("Micron reports results for the first quarter of fiscal 2027, "
                   "which ended December 3, 2026. Revenue was $63.61 billion.")
        self.assertEqual(MODULE.fiscal_period_from_release(release, date(2026, 12, 17)),
                         {"fiscal_period": "FY2027Q1", "period_end": "2026-12-03"})
        self.assertEqual(MODULE.fiscal_period_from_release(release, date(2026, 9, 17)), {})

    def test_only_recent_item_202_and_unambiguous_quarter(self):
        submissions = {"filings": {"recent": {
            "form": ["8-K", "8-K", "8-K"], "items": ["2.02,9.01", "8.01", "2.02"],
            "filingDate": ["2026-12-09", "2026-12-08", "2026-08-01"],
            "reportDate": ["2026-12-09", "2026-12-08", "2026-08-01"],
            "accessionNumber": ["0001730168-26-000089", "b", "c"],
            "primaryDocument": ["avgo-20261209.htm", "b.htm", "c.htm"]}}}
        rows = list(MODULE.recent_filings(submissions, date(2026, 12, 10), 21))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["accessionNumber"], "0001730168-26-000089")
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(MODULE, "ROOT", Path(tmp)):
                folder = MODULE.ROOT / "database/AVGO/earnings/2026Q4"
                put(folder / "event.json", {"earnings_date": "2026-12-09"})
                self.assertEqual(MODULE.quarter_from_folder("AVGO", date(2026, 12, 9)), "2026Q4")
                self.assertIsNone(MODULE.quarter_from_folder("AVGO", date(2027, 5, 1)))

    def test_aapl_fiscal_quarter_advances_from_sourced_eps_date(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(MODULE, "ROOT", Path(tmp)):
            folder = MODULE.ROOT / "database/AAPL/earnings/2026Q4"
            put(folder / "materials/analysis.json", {
                "official_release_confirmed": True, "sources": ["https://www.apple.com/newsroom/results"]})
            put(folder / "eps-surprise.json", {
                "ticker": "AAPL", "quarter": "2026Q4", "report_date": "2026-11-02",
                "result": "beat", "source_url": "https://www.marketbeat.com/stocks/NASDAQ/AAPL/earnings/"})
            self.assertEqual(MODULE.quarter_from_folder("AAPL", date(2026, 11, 2)), "2026Q4")
            self.assertEqual(MODULE.quarter_from_folder("AAPL", date(2027, 2, 1)), "2027Q1")

    def test_tsla_calendar_quarter_advances_from_sourced_eps_date(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(MODULE, "ROOT", Path(tmp)):
            folder = MODULE.ROOT / "database/TSLA/earnings/2026Q3"
            put(folder / "materials/analysis.json", {
                "official_release_confirmed": True, "sources": ["https://ir.tesla.com/results"]})
            put(folder / "eps-surprise.json", {
                "ticker": "TSLA", "quarter": "2026Q3", "report_date": "2026-10-21",
                "result": "beat", "source_url": "https://www.marketbeat.com/stocks/NASDAQ/TSLA/earnings/"})
            self.assertEqual(MODULE.quarter_from_folder("TSLA", date(2027, 1, 25)), "2026Q4")

    def test_research_index_date_is_a_fallback(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(MODULE, "ROOT", Path(tmp)):
            folder = MODULE.ROOT / "database/NVDA/earnings/2026Q4"
            put(folder / "materials/analysis.json", {
                "official_release_confirmed": True, "sources": ["https://www.nvidia.com/results"]})
            put(MODULE.ROOT / "data/research_index.json", {"events": {
                "nvda-2026-11-17": {"ticker": "NVDA", "quarter": "2026Q4", "date": "2026-11-17"}}})
            self.assertEqual(MODULE.quarter_from_folder("NVDA", date(2027, 2, 18)), "2027Q1")

    def test_exhibit_and_numeric_lines(self):
        index = "<table><tr><td>4</td><td><a href='earnings.htm'>earnings.htm</a></td><td>EX-99.1</td></tr></table>"
        self.assertEqual(MODULE.exhibit_link("https://www.sec.gov/a/index.html", index),
                         "https://www.sec.gov/a/earnings.htm")
        html = "<p>Quarterly revenue was $35,442 million.</p><p>Operating income was $19,436 million.</p>"
        self.assertEqual(len(MODULE.relevant_facts(html)), 2)

    def test_item_202_date_is_used_instead_of_earliest_8k_event(self):
        filing = ("<p>Date of Report: December 7, 2026</p>"
                  "<p>Item 2.02 Results of Operations and Financial Condition.</p>"
                  "<p>On December 9, 2026, Broadcom issued a press release announcing "
                  "its unaudited financial results for the fourth quarter.</p>"
                  "<p>Item 8.01 Other Events.</p>")
        self.assertEqual(MODULE.earnings_release_date(filing), date(2026, 12, 9))
        self.assertIsNone(MODULE.earnings_release_date(
            "<p>Item 2.02 Results of Operations</p><p>Financial results are attached.</p>"))


if __name__ == "__main__":
    unittest.main()
