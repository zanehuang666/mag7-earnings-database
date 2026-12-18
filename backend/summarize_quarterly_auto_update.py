"""Expose incomplete new-quarter research after the public snapshot is dispatched."""

import argparse
import json
import os
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--fail-on-pending", action="store_true",
                        help="fail after commit and Pages dispatch when a released quarter is incomplete")
    args = parser.parse_args()
    queue = ROOT / "data" / "quarterly_auto_update.json"
    rows = json.loads(queue.read_text(encoding="utf-8")).get("items", []) if queue.exists() else []
    pending = [row for row in rows if row.get("status") != "complete"]
    summary = ["## Quarterly earnings update", "", "| Company | Quarter | Analysis | EPS | HTML | Status |",
               "| --- | --- | --- | --- | --- | --- |"]
    for row in rows:
        ticker = row.get("ticker", "?")
        quarter = row.get("quarter", "?")
        status = row.get("status", "pending")
        summary.append("| " + " | ".join(str(row.get(key, "pending")).replace("|", "/")
                                          for key in ("ticker", "quarter", "analysis", "eps", "html", "status")) + " |")
        if status != "complete":
            reasons = "; ".join(str(reason).replace("\n", " ") for reason in row.get("reasons", []))
            print(f"::warning title=Quarterly earnings pending::{ticker} {quarter}: "
                  f"Analysis={row.get('analysis')}, EPS={row.get('eps')}, HTML={row.get('html')}. {reasons}")
    if not rows:
        summary.append("| — | — | — | — | — | No newly reported quarter |")
    if pending:
        summary.extend(["", "The calendar and verified content were committed; Pages deployment was dispatched. "
                        "The quarters above still need content updates."])
    path = os.getenv("GITHUB_STEP_SUMMARY")
    if path:
        with open(path, "a", encoding="utf-8") as handle:
            handle.write("\n".join(summary) + "\n")
    print(f"Quarterly updates: {len(rows) - len(pending)} complete, {len(pending)} pending")
    if pending and args.fail_on_pending:
        print("::error title=Earnings content update incomplete::Calendar and verified content were committed "
              "and Pages deployment was dispatched, but released-quarter content remains pending: " +
              ", ".join(f"{row.get('ticker', '?')} {row.get('quarter', '?')}" for row in pending))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
