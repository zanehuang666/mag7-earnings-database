"""Regressions for the source and publication gates of scheduled Analysis."""

import json
import hashlib
import io
import sys
import tempfile
import unittest
import urllib.error
from datetime import date
from pathlib import Path
from unittest.mock import patch


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "research-tools"))
import auto_market_analysis as auto  # noqa: E402


class AutoMarketAnalysisTests(unittest.TestCase):
    def test_analysis_api_retries_a_transient_connection_timeout(self):
        response = io.BytesIO(b'{"choices": [{"message": {"content": "ok"}}]}')
        with patch.dict("os.environ", {"PARATERA_API_KEY": "test-key"}), \
             patch.object(auto.writer.urllib.request, "urlopen",
                          side_effect=[urllib.error.URLError(TimeoutError("temporary")), response]) as request, \
             patch.object(auto.writer.time, "sleep") as pause:
            result = auto.writer.api("test-model", "system", {"test": True})
        self.assertEqual(result["choices"][0]["message"]["content"], "ok")
        self.assertEqual(request.call_count, 2)
        pause.assert_called_once_with(5)

    def test_pending_market_draft_can_retry_but_manual_edit_is_preserved(self):
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary) / "database" / "AVGO" / "earnings" / "2026Q4"
            analysis = folder / "analysis"
            analysis.mkdir(parents=True)
            report = analysis / "analysis.md"
            report.write_text("# Pending market draft\n", encoding="utf-8")
            (analysis / "analysis.meta.json").write_text(json.dumps({
                "status": "generated_review_pending", "rewrite_version": "market-analysis-v1",
                "output_sha256": hashlib.sha256(report.read_bytes()).hexdigest()}), encoding="utf-8")
            self.assertTrue(auto.needs_analysis(folder))
            report.write_text("# Human edited report\n", encoding="utf-8")
            self.assertFalse(auto.needs_analysis(folder))

    def test_release_source_is_required_before_writing(self):
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary) / "database" / "AVGO" / "earnings" / "2026Q4"
            (folder / "materials").mkdir(parents=True)
            (folder / "event.json").write_text(json.dumps({
                "earnings_date": "2026-12-09", "date_confidence": "confirmed",
                "date_source": "https://example.com/schedule"}), encoding="utf-8")
            (folder / "materials" / "analysis.json").write_text(json.dumps({
                "official_release_confirmed": True, "sources": ["https://example.com/release"],
                "facts": ["Revenue 35.4 billion", "AI revenue 22.3 billion", "EPS 3.91"]}),
                encoding="utf-8")
            packet, reason = auto.official_packet(folder)
            self.assertFalse(packet)
            self.assertEqual(reason, "calendar release date not verified")
            (folder / "event.json").write_text(json.dumps({
                "earnings_date": "2026-12-09", "date_confidence": "reported",
                "date_source": "https://example.com/release"}), encoding="utf-8")
            packet, reason = auto.official_packet(folder)
            self.assertEqual(reason, "ready")
            self.assertEqual(len(packet["facts"]), 3)
            (folder / "event.json").write_text(json.dumps({
                "earnings_date": "2026-12-09", "date_confidence": "reported",
                "date_source": "https://example.com/release", "filing_form": "10-K"}), encoding="utf-8")
            source = json.loads((folder / "materials" / "analysis.json").read_text(encoding="utf-8"))
            source["verification_status"] = "official_filing_text_collected"
            (folder / "materials" / "analysis.json").write_text(json.dumps(source), encoding="utf-8")
            packet, reason = auto.official_packet(folder)
            self.assertFalse(packet)
            self.assertEqual(reason, "Q4 standalone financial facts need verification")

    def test_preview_headline_is_not_post_release_evidence(self):
        body = ("Broadcom reported revenue of 35.4 billion, analysts expected 34.8 billion, "
                "and shares rose after earnings. ") * 12
        article = {"title": "Broadcom earnings preview: What to expect", "published_date": "2026-12-09"}
        self.assertFalse(auto.relevant_article(article, body, "Broadcom", "AVGO", date(2026, 12, 9)))
        article["title"] = "Broadcom beats earnings estimates as shares rise"
        self.assertTrue(auto.relevant_article(article, body, "Broadcom", "AVGO", date(2026, 12, 9)))

    def test_published_evidence_keeps_links_not_full_article_copies(self):
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary) / "database" / "AVGO" / "earnings" / "2026Q4"
            (folder / "materials").mkdir(parents=True)
            article = {"title": "Broadcom earnings reaction", "url": "https://www.cnbc.com/example",
                       "published_date": "2026-12-09", "article_text": "COPYRIGHTED FULL ARTICLE"}
            auto.publish(folder, "# Title\n\n## ① 主要结论\n\n正文", {"passed": True},
                         {"sources": ["https://example.com/release"], "release_date": "2026-12-09"}, [article])
            saved = (folder / "materials" / "market.json").read_text(encoding="utf-8")
            self.assertIn(article["url"], saved)
            self.assertNotIn(article["article_text"], saved)

    def test_existing_broadcom_report_meets_editorial_gate(self):
        folder = Path(__file__).resolve().parents[1] / "database" / "AVGO" / "earnings" / "2026Q4"
        metadata = json.loads((folder / "analysis" / "analysis.meta.json").read_text(encoding="utf-8"))
        payload = {"official_sources": metadata["sources"][:1],
                   "market_reporting": [{"url": url} for url in metadata["sources"][1:]]}
        markdown = (folder / "analysis" / "analysis.md").read_text(encoding="utf-8")
        self.assertEqual(auto.final_checks(markdown, payload), [])


if __name__ == "__main__":
    unittest.main()
