"""A 10-K can supply Q4 only through an explicit three-month XBRL interval."""

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / "research-tools" / "collect_sec_quarters.py"
SPEC = importlib.util.spec_from_file_location("collect_sec_quarters", SCRIPT)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)
ACCESSION = "0000000001-26-000001"
ROW = {"form": "10-K", "reportDate": "2026-09-30", "filingDate": "2026-10-25",
       "accessionNumber": ACCESSION, "primaryDocument": "report.htm"}
URL = "https://www.sec.gov/Archives/edgar/data/1/000000000126000001/report.htm"


def companyfacts(include_quarter=True):
    values = [{"accn": ACCESSION, "form": "10-K", "start": "2025-10-01",
               "end": "2026-09-30", "val": 400_000_000_000}]
    if include_quarter:
        values.append({"accn": ACCESSION, "form": "10-K", "start": "2026-07-01",
                       "end": "2026-09-30", "val": 105_000_000_000})
    return {"facts": {"us-gaap": {"Revenues": {"units": {"USD": values}}}}}


class SecQ4Tests(unittest.TestCase):
    def test_explicit_quarter_extracted_but_annual_only_rejected(self):
        self.assertIn("(quarter; 2026-07-01 to 2026-09-30;",
                      MODULE.standalone_q4_metric(companyfacts(), ACCESSION, "2026-09-30", "Revenue"))
        self.assertIsNone(MODULE.standalone_q4_metric(companyfacts(False), ACCESSION,
                                                      "2026-09-30", "Revenue"))
        duplicate = companyfacts()
        duplicate["facts"]["us-gaap"]["Revenues"]["units"]["USD"].append({
            "accn": ACCESSION, "form": "10-K", "start": "2026-07-01",
            "end": "2026-09-30", "val": 106_000_000_000})
        self.assertIsNone(MODULE.standalone_q4_metric(duplicate, ACCESSION,
                                                      "2026-09-30", "Revenue"))

    def test_collector_writes_quarter_and_annual_with_separate_labels(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            with patch.object(MODULE, "ROOT", root), \
                 patch.object(MODULE, "files_for_ticker", return_value=("META", 1, [ROW])), \
                 patch.object(MODULE, "fetch", return_value=companyfacts()):
                MODULE.collect("META", 1)
            packet = json.loads((root / "database/META/earnings/2026Q3/materials/analysis.json").read_text())
            self.assertEqual(len(packet["facts"]), 2)
            self.assertTrue(any("full fiscal year" in fact for fact in packet["facts"]))
            self.assertTrue(any("(quarter;" in fact for fact in packet["facts"]))

    def test_only_collector_owned_packet_may_gain_q4(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            path = root / "database/META/earnings/2026Q3/materials/analysis.json"
            path.parent.mkdir(parents=True)
            manual = {"verification_status": "manual_verified", "sources": [URL],
                      "facts": ["Human checked note"]}
            path.write_text(json.dumps(manual), encoding="utf-8")
            with patch.object(MODULE, "ROOT", root), \
                 patch.object(MODULE, "files_for_ticker", return_value=("META", 1, [ROW])), \
                 patch.object(MODULE, "fetch", return_value=companyfacts()):
                MODULE.collect("META", 1)
            self.assertEqual(json.loads(path.read_text(encoding="utf-8")), manual)
            path.write_text(json.dumps({"verification_status": "official_filing_text_collected",
                "sources": [URL], "facts": ["Revenue: USD 400,000,000,000 (full fiscal year, not Q4 alone; "
                "2025-10-01 to 2026-09-30; US GAAP tag Revenues)."]}), encoding="utf-8")
            with patch.object(MODULE, "ROOT", root), \
                 patch.object(MODULE, "files_for_ticker", return_value=("META", 1, [ROW])), \
                 patch.object(MODULE, "fetch", return_value=companyfacts()):
                MODULE.collect("META", 1)
            revised = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(len(revised["facts"]), 2)


if __name__ == "__main__":
    unittest.main()
