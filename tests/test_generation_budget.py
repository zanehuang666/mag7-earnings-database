"""The scheduled Preview writer must honor the existing ledger ceiling."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "research-tools"))
import generate_budgeted as budgeted  # noqa: E402


class GenerationBudgetTests(unittest.TestCase):
    def test_existing_ledger_limit_prevents_paid_call(self):
        prior = budgeted.STATE["ledger"]
        try:
            budgeted.STATE["ledger"] = {"limit_rmb": 30.0, "spent_rmb_estimate": 29.9,
                                         "reserved_rmb": 0.0}
            with tempfile.TemporaryDirectory() as temporary:
                result = budgeted.generate(("AVGO", "2026Q4", "preview",
                    {"sources": ["https://example.com/release"], "facts": ["Revenue grew"] * 8},
                    Path(temporary) / "preview.md"))
            self.assertEqual(result[1], "BUDGET_STOP")
        finally:
            budgeted.STATE["ledger"] = prior


if __name__ == "__main__":
    unittest.main()
