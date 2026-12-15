import importlib.util
import hashlib
import json
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / "research-tools" / "run_quarterly_auto_update.py"
SPEC = importlib.util.spec_from_file_location("run_quarterly_auto_update", SCRIPT)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


def put(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")


class QuarterlyAutoUpdateTests(unittest.TestCase):
    def test_manual_legacy_html_requires_matching_quarter_and_file_hash(self):
        with tempfile.TemporaryDirectory() as tmp:
            MODULE.ROOT = Path(tmp)
            output = MODULE.ROOT / "database/ORCL/html-research/output/overview.html"
            output.parent.mkdir(parents=True)
            output.write_text("<html>FY2027Q2</html>\n", encoding="utf-8")
            digest = hashlib.sha256(output.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
            audit = {"calendar_quarter": "2026Q4", "source_url": "https://example.com/results",
                     "has_group_revenue": True, "has_group_operating_profit": True,
                     "html_sha256_lf": digest}
            put(MODULE.ROOT / "data/legacy_html_period_audit.json", {"records": {"ORCL": audit}})
            self.assertTrue(MODULE.manual_html_ready("ORCL", "2026Q4"))
            self.assertFalse(MODULE.manual_html_ready("ORCL", "2027Q1"))
            output.write_text("<html>changed</html>\n", encoding="utf-8")
            self.assertFalse(MODULE.manual_html_ready("ORCL", "2026Q4"))

    def test_only_new_verified_release_enters_rolling_queue(self):
        with tempfile.TemporaryDirectory() as tmp:
            MODULE.ROOT = Path(tmp)
            put(MODULE.ROOT / "data/library_index.json", {"events": [
                {"ticker": "AVGO", "quarter": "2026Q4", "date": "2026-12-09",
                 "released": True, "date_confidence": "reported", "folder": "database/AVGO/earnings/2026Q4"},
                {"ticker": "ORCL", "quarter": "2026Q4", "date": "2026-12-14",
                 "released": True, "date_confidence": "reported", "folder": "database/ORCL/earnings/2026Q4"},
                {"ticker": "META", "quarter": "2026Q4", "date": "2026-12-15",
                 "released": False, "date_confidence": "confirmed", "folder": "database/META/earnings/2026Q4"}]})
            put(MODULE.ROOT / "database/ORCL/earnings/2026Q4/materials/analysis.json",
                {"official_release_confirmed": True, "sources": ["https://example.com/results"]})
            rows = MODULE.targets(date(2026, 12, 15))
            self.assertEqual([(row["ticker"], row["quarter"]) for row in rows], [("ORCL", "2026Q4")])

    def test_component_gates_allow_only_complete_quarter(self):
        with tempfile.TemporaryDirectory() as tmp:
            MODULE.ROOT = Path(tmp)
            folder = MODULE.ROOT / "database/ORCL/earnings/2026Q4"
            (folder / "analysis").mkdir(parents=True)
            (folder / "analysis/analysis.md").write_text("# Reviewed", encoding="utf-8")
            put(folder / "analysis/analysis.meta.json", {"status": "manual_verified"})
            put(folder / "eps-surprise.json", {"ticker": "ORCL", "quarter": "2026Q4",
                "result": "beat", "report_date": "2026-12-14",
                "source_url": "https://example.com/eps", "actual_eps": 1.2,
                "consensus_eps": 1.0, "difference": 0.2, "surprise_pct": 20.0})
            row = {"ticker": "ORCL", "quarter": "2026Q4", "date": "2026-12-14",
                   "folder": "database/ORCL/earnings/2026Q4"}
            def results(script, *args, **kwargs):
                if script == "publish_latest_html.py":
                    return {"status": "pending", "reasons": ["segment data missing"]}
                if script == "html_quarter_candidate.py":
                    return {"status": "candidate_only"}
                return {"items": [], "pending": []}
            with patch.object(MODULE, "run", side_effect=results):
                outcome = MODULE.update_one(row)
            self.assertEqual(outcome["status"], "pending")
            self.assertEqual((outcome["analysis"], outcome["eps"]), ("complete", "complete"))
            self.assertIn("segment data missing", outcome["reasons"][0])
            put(folder / "eps-surprise.json", {"ticker": "ORCL", "quarter": "2026Q4",
                "result": "beat", "report_date": "2026-12-14",
                "source_url": "https://example.com/eps", "actual_eps": 1.2,
                "consensus_eps": 1.0, "difference": 0.1, "surprise_pct": 20.0})
            with self.assertRaisesRegex(ValueError, "EPS difference"):
                MODULE.eps_ready(folder, "ORCL", "2026Q4", "2026-12-14")
            with self.assertRaisesRegex(ValueError, "EPS company, quarter or release date"):
                MODULE.eps_ready(folder, "ORCL", "2026Q3", "2026-12-14")

    def test_one_component_failure_does_not_skip_other_updates(self):
        with tempfile.TemporaryDirectory() as tmp:
            MODULE.ROOT = Path(tmp)
            folder = MODULE.ROOT / "database/ORCL/earnings/2026Q4"
            (folder / "analysis").mkdir(parents=True)
            (folder / "analysis/analysis.md").write_text("# Reviewed", encoding="utf-8")
            put(folder / "analysis/analysis.meta.json", {"status": "manual_verified"})
            attempted = []

            def failing_eps(script, *args, **kwargs):
                attempted.append(script)
                if script == "update_eps_latest.py":
                    raise MODULE.QuarterRunError("EPS endpoint timed out")
                if script == "publish_latest_html.py":
                    return {"status": "pending", "reasons": ["segment data missing"]}
                return {"status": "pending"}

            with patch.object(MODULE, "run", side_effect=failing_eps):
                outcome = MODULE.update_one({"ticker": "ORCL", "quarter": "2026Q4",
                    "date": "2026-12-14", "folder": "database/ORCL/earnings/2026Q4"})
            self.assertEqual(len(attempted), 4)
            self.assertEqual(outcome["analysis"], "complete")
            self.assertIn("EPS endpoint timed out", "; ".join(outcome["reasons"]))


if __name__ == "__main__":
    unittest.main()
