import importlib.util
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / "backend" / "summarize_quarterly_auto_update.py"
SPEC = importlib.util.spec_from_file_location("summarize_quarterly_auto_update", SCRIPT)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class QuarterlyUpdateAlertTests(unittest.TestCase):
    def run_summary(self, rows):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "data").mkdir()
            (root / "data/quarterly_auto_update.json").write_text(
                json.dumps({"items": rows}), encoding="utf-8")
            summary = root / "summary.md"
            output = io.StringIO()
            with (patch.object(MODULE, "ROOT", root),
                  patch("sys.argv", ["summarize_quarterly_auto_update.py", "--fail-on-pending"]),
                  patch.dict("os.environ", {"GITHUB_STEP_SUMMARY": str(summary)}),
                  redirect_stdout(output)):
                result = MODULE.main()
            return result, output.getvalue(), summary.read_text(encoding="utf-8")

    def test_pending_content_fails_after_publication_with_specific_reason(self):
        result, output, summary = self.run_summary([{
            "ticker": "MU", "quarter": "2026Q4", "status": "pending",
            "analysis": "pending", "eps": "complete", "html": "pending",
            "reasons": ["HTML: source mapping pending"]}])
        self.assertEqual(result, 1)
        self.assertIn("::error title=Earnings content update incomplete", output)
        self.assertIn("MU 2026Q4", output)
        self.assertIn("source mapping pending", output)
        self.assertIn("Pages deployment was dispatched", summary)

    def test_complete_content_keeps_sync_successful(self):
        result, output, summary = self.run_summary([{
            "ticker": "MU", "quarter": "2026Q4", "status": "complete",
            "analysis": "complete", "eps": "complete", "html": "published", "reasons": []}])
        self.assertEqual(result, 0)
        self.assertNotIn("::error", output)
        self.assertIn("MU | 2026Q4 | complete", summary)


if __name__ == "__main__":
    unittest.main()
