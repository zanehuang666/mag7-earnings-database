import importlib.util
import json
import tempfile
import unittest
from datetime import date
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "backend" / "reconcile_release_calendar.py"
SPEC = importlib.util.spec_from_file_location("reconcile_release_calendar", SCRIPT)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


def put(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")


class ReconcileReleaseCalendarTest(unittest.TestCase):
    def test_missing_mag7_calendar_event_is_inserted_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            MODULE.ROOT = root
            put(root / "data/mag7.json", {"companies": [{"ticker": "MSFT", "company": "Microsoft"}],
                "calendar": {"formal": {"events": []}}})
            source = "https://example.com/msft-results"
            self.assertTrue(MODULE.update_market_calendar("MSFT", "2027Q4", "2027-10-28",
                                                          "2027-10-28", source))
            self.assertFalse(MODULE.update_market_calendar("MSFT", "2027Q4", "2027-10-28",
                                                           "2027-10-28", source))
            rows = MODULE.load(root / "data/mag7.json")["calendar"]["formal"]["events"]
            self.assertEqual(len(rows), 1)
            self.assertEqual((rows[0]["id"], rows[0]["status"], rows[0]["source"]["url"]),
                             ("msft-2027-10-28", "reported", source))
            self.assertIn("aftercheck", rows[0])

    def test_new_quarter_is_added_to_research_and_embedded_calendar(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            MODULE.ROOT = root
            quarter = root / "database/CRWV/earnings/2027Q1"
            put(quarter / "event.json", {"ticker": "CRWV", "quarter": "2027Q1",
                "earnings_date": "2027-03-20", "date_confidence": "confirmed",
                "date_source": "https://example.com/schedule"})
            put(quarter / "materials/analysis.json", {"ticker": "CRWV", "calendar_quarter": "2027Q1",
                "release_date": "2027-03-19", "official_release_confirmed": True,
                "sources": ["https://example.com/results"], "facts": ["Revenue 1 billion"]})
            put(root / "data/research_index.json", {"events": {}})
            put(root / "data/mag7.json", {"calendar": {"formal": {"events": [
                {"id": "crwv-2027-03-20", "ticker": "CRWV", "date": "2027-03-20", "status": "confirmed"}]}}})
            (root / "calendar.html").write_text(
                "<script>const QUARTER_RESEARCH={};const FIRST_TIER_RESEARCH=new Set();</script>",
                encoding="utf-8")

            result = MODULE.reconcile(date(2027, 3, 21))
            self.assertEqual(len(result["updated"]), 1)
            indexed = MODULE.load(root / "data/research_index.json")["events"]
            self.assertEqual(list(indexed), ["crwv-2027-03-19"])
            analysis = indexed["crwv-2027-03-19"]["stages"]["analysis"]
            self.assertEqual(analysis["status"], "source_ready")
            self.assertEqual(analysis["source_packet"],
                             "database/CRWV/earnings/2027Q1/materials/analysis.json")
            self.assertIn('"crwv-2027-03-19"', (root / "calendar.html").read_text(encoding="utf-8"))

            markdown = quarter / "analysis/analysis.md"
            markdown.parent.mkdir(parents=True, exist_ok=True)
            markdown.write_text("# Analysis\nPublished research", encoding="utf-8")
            put(quarter / "analysis/analysis.meta.json", {"status": "automated_source_checked"})
            self.assertEqual(MODULE.reconcile(date(2027, 3, 21))["updated"], [])
            indexed = MODULE.load(root / "data/research_index.json")["events"]
            self.assertEqual(indexed["crwv-2027-03-19"]["stages"]["analysis"]["status"],
                             "automated_source_checked")
            self.assertEqual(indexed["crwv-2027-03-19"]["stages"]["analysis"]["path"],
                             "database/CRWV/earnings/2027Q1/analysis/analysis.md")
            self.assertIn("automated_source_checked", (root / "calendar.html").read_text(encoding="utf-8"))

    def test_changed_release_date_removes_old_aliases(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            MODULE.ROOT = root
            quarter = root / "database/ORCL/earnings/2026Q4"
            put(quarter / "event.json", {"ticker": "ORCL", "quarter": "2026Q4",
                "earnings_date": "2026-12-14", "date_confidence": "confirmed",
                "date_source": "https://example.com/schedule"})
            put(quarter / "materials/analysis.json", {"ticker": "ORCL", "calendar_quarter": "2026Q4",
                "release_date": "2026-12-15", "official_release_confirmed": True,
                "sources": ["https://example.com/results"], "facts": ["Revenue 1 billion"]})
            put(root / "data/research_index.json", {"events": {
                "orcl-2026-12-14": {"ticker": "ORCL", "quarter": "2026Q4", "date": "2026-12-14"}}})
            put(root / "data/mag7.json", {"calendar": {"formal": {"events": [
                {"id": "orcl-2026-12-14", "ticker": "ORCL", "date": "2026-12-14", "status": "estimated"},
                {"id": "orcl-2026-09-10", "ticker": "ORCL", "date": "2026-09-10", "status": "reported"}]}}})
            embedded = {"orcl-2026-12-14": {"ticker": "ORCL", "quarter": "2026Q4", "date": "2026-12-14"}}
            (root / "calendar.html").write_text(
                "<script>const QUARTER_RESEARCH=" + json.dumps(embedded) +
                ";const FIRST_TIER_RESEARCH=new Set();</script>", encoding="utf-8")

            result = MODULE.reconcile(date(2026, 12, 16))
            self.assertEqual(len(result["updated"]), 1)
            event = MODULE.load(quarter / "event.json")
            self.assertEqual((event["earnings_date"], event["date_confidence"]), ("2026-12-15", "reported"))
            self.assertEqual(list(MODULE.load(root / "data/research_index.json")["events"]), ["orcl-2026-12-15"])
            self.assertNotIn("orcl-2026-12-14", (root / "calendar.html").read_text(encoding="utf-8"))
            rows = MODULE.load(root / "data/mag7.json")["calendar"]["formal"]["events"]
            self.assertEqual([x["id"] for x in rows if x["ticker"] == "ORCL" and x["date"] >= "2026-12-01"],
                             ["orcl-2026-12-15"])
            rows.append({"id": "orcl-2026-12-16", "ticker": "ORCL",
                         "date": "2026-12-16", "status": "estimated"})
            put(root / "data/mag7.json", {"calendar": {"formal": {"events": rows}}})
            self.assertEqual(MODULE.reconcile(date(2026, 12, 16))["updated"], [])
            rows = MODULE.load(root / "data/mag7.json")["calendar"]["formal"]["events"]
            self.assertEqual([x["id"] for x in rows if x["ticker"] == "ORCL" and x["date"] >= "2026-12-01"],
                             ["orcl-2026-12-15"])

    def test_undated_automatic_packet_stays_pending(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            MODULE.ROOT = root
            quarter = root / "database/ORCL/earnings/2026Q4"
            put(quarter / "event.json", {"ticker": "ORCL", "quarter": "2026Q4",
                "earnings_date": "2026-12-14", "date_confidence": "confirmed"})
            put(quarter / "materials/analysis.json", {"official_release_confirmed": True,
                "sources": ["https://www.sec.gov/results"], "verification_status": "official_filing_text_collected"})
            result = MODULE.reconcile(date(2026, 12, 16))
            self.assertEqual(result["updated"], [])
            self.assertEqual(result["pending"][0]["status"], "actual_release_date_review")
            self.assertEqual(MODULE.load(quarter / "event.json")["date_confidence"], "confirmed")


if __name__ == "__main__":
    unittest.main()
