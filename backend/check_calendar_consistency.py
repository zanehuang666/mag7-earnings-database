"""Check that each quarterly calendar entry has one current date and release state."""

from __future__ import annotations

import json
from collections import Counter
from datetime import date
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def embedded_research() -> dict:
    page = (ROOT / "calendar.html").read_text(encoding="utf-8")
    start = "const QUARTER_RESEARCH="
    end = ";const FIRST_TIER_RESEARCH="
    if start not in page or end not in page:
        return {}
    return json.loads(page.split(start, 1)[1].split(end, 1)[0])


def main() -> None:
    library = load(ROOT / "data" / "library_index.json").get("events", [])
    research = load(ROOT / "data" / "research_index.json").get("events", {})
    snapshot = embedded_research()
    market_events = load(ROOT / "data" / "mag7.json").get("calendar", {}).get("formal", {}).get("events", [])
    issues: list[str] = []
    pending_dates = {(item.get("ticker"), item.get("quarter"))
                     for item in load(ROOT / "data" / "calendar_update_queue.json").get("pending", [])}

    library_keys = Counter((row.get("ticker"), row.get("quarter")) for row in library)
    research_keys = Counter((row.get("ticker"), row.get("quarter")) for row in research.values())
    snapshot_keys = Counter((row.get("ticker"), row.get("quarter")) for row in snapshot.values())
    for label, keys in (("library", library_keys), ("research", research_keys), ("embedded", snapshot_keys)):
        issues.extend(f"{label}: duplicate {ticker}/{quarter} ({count})"
                      for (ticker, quarter), count in keys.items() if count > 1)

    by_ticker: dict[str, list[dict]] = {}
    for event in market_events:
        if event.get("ticker") and event.get("date"):
            by_ticker.setdefault(event["ticker"], []).append(event)
    for ticker, events in by_ticker.items():
        ordered = sorted(events, key=lambda event: event["date"])
        for earlier, later in zip(ordered, ordered[1:]):
            if (date.fromisoformat(later["date"][:10]) -
                    date.fromisoformat(earlier["date"][:10])).days <= 45:
                issues.append(f"{ticker}: duplicate calendar dates {earlier['date']} and {later['date']}")

    research_by_quarter = {(row.get("ticker"), row.get("quarter")): (event_id, row)
                           for event_id, row in research.items()}
    snapshot_by_quarter = {(row.get("ticker"), row.get("quarter")): (event_id, row)
                           for event_id, row in snapshot.items()}
    warnings: list[str] = []
    for row in library:
        ticker, quarter = row.get("ticker"), row.get("quarter")
        label = f"{ticker}/{quarter}"
        folder = ROOT / str(row.get("folder", ""))
        event = load(folder / "event.json")
        eps = load(folder / "eps-surprise.json")
        packet = load(folder / "materials" / "analysis.json")
        valid_eps = (eps.get("actual_eps") is not None
                     and eps.get("result") in {"beat", "miss", "in_line", "inline", "meet"}
                     and bool(eps.get("source_url") and eps.get("report_date")))
        evidence_released = bool(packet.get("official_release_confirmed")) or valid_eps
        if row.get("released") is not evidence_released:
            issues.append(f"{label}: released state differs from official/EPS evidence")

        confidence = event.get("date_confidence")
        if confidence in {"confirmed", "reported"}:
            official_date = event.get("earnings_date")
            expected_id = f"{ticker.lower()}-{official_date}" if official_date else None
            if not event.get("date_source"):
                issues.append(f"{label}: {confidence} date has no source")
            if not official_date or row.get("date") != official_date:
                issues.append(f"{label}: library date differs from sourced event date")
            if expected_id and row.get("id") != expected_id:
                issues.append(f"{label}: library retains old dated event ID")
            if row.get("date_confidence") != confidence:
                issues.append(f"{label}: date confidence differs from event record")
            if confidence == "confirmed" and row.get("released"):
                message = f"{label}: released quarter still marked confirmed; verify actual release date"
                (warnings if (ticker, quarter) in pending_dates else issues).append(message)
            if confidence == "reported" and not row.get("released"):
                issues.append(f"{label}: reported date without released financial evidence")
            if confidence == "reported" and valid_eps and eps["report_date"] != official_date:
                warnings.append(f"{label}: EPS website date differs from official release date; verify time zone")

        indexed = research_by_quarter.get((ticker, quarter))
        if confidence == "reported" and official_date and official_date >= "2026-12-10":
            if not indexed:
                issues.append(f"{label}: new reported quarter missing research index")
            if (ticker, quarter) not in snapshot_by_quarter:
                issues.append(f"{label}: new reported quarter missing embedded research entry")
        if indexed and indexed[1].get("date") != row.get("date"):
            message = f"{label}: research index differs from library date"
            (issues if confidence in {"confirmed", "reported"} else warnings).append(message)
        if confidence in {"confirmed", "reported"}:
            for name, item in (("research", indexed), ("embedded", snapshot_by_quarter.get((ticker, quarter)))):
                if item and (item[0] != expected_id or item[1].get("date") != official_date):
                    issues.append(f"{label}: {name} calendar retains old dated event")

    result = {"quarters": len(library), "research_events": len(research),
              "embedded_events": len(snapshot),
              "issues": issues, "legacy_date_warnings": warnings}
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if issues:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
