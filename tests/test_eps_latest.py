"""Exercise EPS source matching, write gating and idempotence without network."""
from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from datetime import date
from pathlib import Path


SOURCE = Path(__file__).resolve().parents[1] / "research-tools/update_eps_latest.py"
spec = importlib.util.spec_from_file_location("update_eps_latest", SOURCE)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class EpsLatestTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.folder = self.root / "database/AVGO/earnings/2026Q4"
        (self.folder / "materials").mkdir(parents=True)
        (self.root / "data").mkdir()
        (self.root / "data/library_index.json").write_text(
            json.dumps({"companies": [{"ticker": "AVGO", "company": "Broadcom"}]}), encoding="utf-8")
        (self.folder / "event.json").write_text(json.dumps({
            "earnings_date": "2026-12-09", "date_confidence": "reported",
            "date_source": "https://investors.broadcom.com/news-release"}), encoding="utf-8")
        (self.folder / "materials/analysis.json").write_text(json.dumps({
            "sources": ["https://investors.broadcom.com/news-release"],
            "official_release_confirmed": True}), encoding="utf-8")
        self.row = {"data": {"earningsSurpriseTable": {"rows": [{
            "dateReported": "12/9/2026", "fiscalQtrEnd": "Oct 2026",
            "eps": "3.91", "consensusForecast": "3.82", "percentageSurprise": "2.36"}]}}}

    def test_creates_sourced_record_once(self):
        result = module.update(self.root, today=date(2026, 12, 10), source=lambda ticker: self.row,
                               fallback=lambda ticker: self.fail("Nasdaq was sufficient"))
        self.assertEqual(result["created"], ["AVGO/2026Q4"])
        record = json.loads((self.folder / "eps-surprise.json").read_text(encoding="utf-8"))
        self.assertEqual((record["actual_eps"], record["consensus_eps"], record["result"]),
                         (3.91, 3.82, "beat"))
        self.assertEqual(record["report_date"], "2026-12-09")
        self.assertEqual(record["source_url"], module.NASDAQ.format(ticker="AVGO"))
        original = (self.folder / "eps-surprise.json").read_bytes()
        result = module.update(self.root, today=date(2026, 12, 11),
                               source=lambda ticker: self.fail("reviewed row was fetched again"),
                               fallback=lambda ticker: self.fail("reviewed row was fetched again"))
        self.assertEqual(result["created"], [])
        self.assertEqual((self.folder / "eps-surprise.json").read_bytes(), original)

    def test_rejects_stale_or_arithmetically_inconsistent_row(self):
        bad = {"data": {"earningsSurpriseTable": {"rows": [{**self.row["data"]["earningsSurpriseTable"]["rows"][0],
            "percentageSurprise": "9.99"}]}}}
        result = module.update(self.root, today=date(2026, 12, 10), source=lambda ticker: bad,
                               fallback=lambda ticker: "")
        self.assertEqual(result["created"], [])
        self.assertIn("no_comparable_nasdaq_row", result["pending"][0]["reason"])
        self.assertFalse((self.folder / "eps-surprise.json").exists())
        self.assertTrue((self.root / module.QUEUE).exists())

    def test_requires_reported_issuer_date(self):
        event = json.loads((self.folder / "event.json").read_text(encoding="utf-8"))
        event["date_confidence"] = "confirmed"
        (self.folder / "event.json").write_text(json.dumps(event), encoding="utf-8")
        result = module.update(self.root, today=date(2026, 12, 10),
                               source=lambda ticker: self.fail("unverified quarter was queried"),
                               fallback=lambda ticker: self.fail("unverified quarter was queried"))
        self.assertEqual(result["pending"][0]["reason"], "issuer_release_date_not_verified")

    def test_yahoo_fallback_requires_same_column_and_official_eps(self):
        html = """<h2>Earnings History</h2><table><thead><tr><th>Currency in USD</th>
        <th>8/31/2026</th><th>11/30/2026</th></tr></thead><tbody>
        <tr><td>EPS Est.</td><td>31.82</td><td>38.44</td></tr>
        <tr><td>EPS Actual</td><td>33.42</td><td>39.93</td></tr>
        <tr><td>Difference</td><td>1.60</td><td>1.49</td></tr>
        <tr><td>Surprise %</td><td>5.03%</td><td>3.88%</td></tr>
        </tbody></table>"""
        event = json.loads((self.folder / "event.json").read_text(encoding="utf-8"))
        event.update({"earnings_date": "2026-12-17", "period_end": "2026-12-03"})
        (self.folder / "event.json").write_text(json.dumps(event), encoding="utf-8")
        packet = json.loads((self.folder / "materials/analysis.json").read_text(encoding="utf-8"))
        packet["facts"] = ["Non-GAAP diluted earnings per share $39.93"]
        (self.folder / "materials/analysis.json").write_text(json.dumps(packet), encoding="utf-8")
        result = module.update(self.root, today=date(2026, 12, 18), source=lambda ticker: {},
                               fallback=lambda ticker: html)
        self.assertEqual(result["created"], ["AVGO/2026Q4"])
        record = json.loads((self.folder / "eps-surprise.json").read_text(encoding="utf-8"))
        self.assertEqual((record["actual_eps"], record["consensus_eps"], record["source_name"]),
                         (39.93, 38.44, "Yahoo Finance Earnings History"))
        self.assertEqual(record["source_reported_period"], "2026-11-30")
        self.assertEqual(module.select_yahoo_row(html, date(2026, 12, 17), "2026-12-03", ["EPS 9.99"])[0], None)


if __name__ == "__main__":
    unittest.main()
