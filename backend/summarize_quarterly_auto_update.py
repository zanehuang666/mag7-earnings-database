"""Expose incomplete new-quarter research in the GitHub Actions run summary."""

import json
import os
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    queue = ROOT / "data" / "quarterly_auto_update.json"
    rows = json.loads(queue.read_text(encoding="utf-8")).get("items", []) if queue.exists() else []
    summary = ["## Quarterly earnings update", "", "| Company | Quarter | Analysis | EPS | HTML | Status |",
               "| --- | --- | --- | --- | --- | --- |"]
    for row in rows:
        ticker = row.get("ticker", "?")
        quarter = row.get("quarter", "?")
        status = row.get("status", "pending")
        summary.append("| " + " | ".join(str(row.get(key, "pending")).replace("|", "/")
                                          for key in ("ticker", "quarter", "analysis", "eps", "html", "status")) + " |")
        if status != "complete":
            print(f"::warning title=Quarterly earnings pending::{ticker} {quarter}: "
                  f"Analysis={row.get('analysis')}, EPS={row.get('eps')}, HTML={row.get('html')}")
    if not rows:
        summary.append("| — | — | — | — | — | No newly reported quarter |")
    path = os.getenv("GITHUB_STEP_SUMMARY")
    if path:
        with open(path, "a", encoding="utf-8") as handle:
            handle.write("\n".join(summary) + "\n")
    print(f"Quarterly updates: {sum(row.get('status') == 'complete' for row in rows)} complete, "
          f"{sum(row.get('status') != 'complete' for row in rows)} pending")


if __name__ == "__main__":
    main()
