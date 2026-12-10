"""Promote sourced earnings releases and remove superseded calendar dates.

Issuer release dates or dated SEC 8-K earnings exhibits are authoritative. An
undated filing never silently replaces a company-announced earnings date.
"""

from __future__ import annotations

import json
from datetime import date, datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
START = "const QUARTER_RESEARCH="
END = ";const FIRST_TIER_RESEARCH="


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def save(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def same_quarter(row: dict, ticker: str, old_date: str, new_date: str) -> bool:
    if row.get("ticker") != ticker or not row.get("date"):
        return False
    try:
        day = date.fromisoformat(row["date"][:10])
        return any(abs((day - date.fromisoformat(value)).days) <= 45 for value in (old_date, new_date) if value)
    except ValueError:
        return False


def stage_record(folder: Path, stage: str) -> dict:
    markdown = folder / "analysis" / f"{stage}.md"
    meta = load(folder / "analysis" / f"{stage}.meta.json")
    packet_path = folder / "materials" / f"{stage}.json"
    packet = load(packet_path)
    adopted = markdown.exists() and meta.get("status") not in {"rejected", "superseded"}
    return {
        "status": (meta.get("status") or "manual") if adopted else
                  "source_ready" if packet.get("sources") else "unavailable",
        "path": markdown.relative_to(ROOT).as_posix() if adopted else None,
        "source_packet": packet_path.relative_to(ROOT).as_posix() if packet_path.exists() else None,
        "cutoff": meta.get("cutoff") or packet.get("cutoff"),
        "source_digest": meta.get("source_digest"),
        "historical_reconstruction": bool(meta.get("historical_reconstruction") or
                                          packet.get("historical_reconstruction")),
    }


def update_index(events: dict, ticker: str, quarter: str, new_date: str, folder: Path) -> bool:
    matches = [(key, value) for key, value in events.items()
               if value.get("ticker") == ticker and value.get("quarter") == quarter]
    if len(matches) > 1:
        raise ValueError(f"duplicate research calendar quarter: {ticker}/{quarter}")
    old_key, record = matches[0] if matches else (None, {})
    new_key = f"{ticker.lower()}-{new_date}"
    if new_key in events and new_key != old_key:
        raise ValueError(f"calendar ID collision: {new_key}")
    desired = {**record, "ticker": ticker, "quarter": quarter, "date": new_date,
               "stages": {stage: stage_record(folder, stage) for stage in ("preview", "analysis")}}
    if old_key == new_key and record == desired:
        return False
    if old_key is not None and old_key != new_key:
        del events[old_key]
    events[new_key] = desired
    return True


def update_embedded(ticker: str, quarter: str, new_date: str, folder: Path) -> bool:
    path = ROOT / "calendar.html"
    page = path.read_text(encoding="utf-8")
    if page.count(START) != 1 or page.count(END) != 1:
        raise ValueError("embedded research markers are missing or duplicated")
    prefix, rest = page.split(START, 1)
    body, suffix = rest.split(END, 1)
    events = json.loads(body)
    changed = update_index(events, ticker, quarter, new_date, folder)
    if changed:
        path.write_text(prefix + START + json.dumps(events, ensure_ascii=False) + END + suffix, encoding="utf-8")
    return changed


def update_market_calendar(ticker: str, quarter: str, old_date: str, new_date: str, source: str) -> bool:
    path = ROOT / "data" / "mag7.json"
    payload = load(path)
    formal = payload.get("calendar", {}).get("formal", {}).get("events", [])
    aliases = [row for row in formal if same_quarter(row, ticker, old_date, new_date)]
    if not aliases:
        company = next((row for row in payload.get("companies", []) if row.get("ticker") == ticker), None)
        if not company:
            return False  # Other companies are indexed by library_index.json, not mag7.json.
        formal.append({"id": f"{ticker.lower()}-{new_date}", "ticker": ticker,
                       "company": company["company"], "date": new_date,
                       "fiscal_period": quarter, "status": "reported", "date_confidence": "reported",
                       "source": {"label": "公司官方季度业绩稿", "url": source},
                       "preview": {"verdict": "季度前瞻见公司文件", "summary": "", "points": [], "risks": []},
                       "aftercheck": {"verdict": "季度分析见公司文件", "summary": "", "points": [], "risks": []}})
        save(path, payload)
        return True
    previous = next((row for row in aliases if row.get("date") == new_date), aliases[0])
    source_record = (previous.get("source") if previous.get("source", {}).get("url") == source
                     else {"label": "公司官方季度业绩稿", "url": source})
    desired = {**previous, "id": f"{ticker.lower()}-{new_date}", "date": new_date,
               "status": "reported", "date_confidence": "reported",
               "source": source_record}
    first = next(i for i, row in enumerate(formal) if same_quarter(row, ticker, old_date, new_date))
    next_rows = [row for row in formal if not same_quarter(row, ticker, old_date, new_date)]
    next_rows.insert(first, desired)
    if next_rows == formal:
        return False
    payload["calendar"]["formal"]["events"] = next_rows
    save(path, payload)
    return True


def authoritative_date(packet: dict, event: dict, today: date) -> str | None:
    value = packet.get("release_date")
    if value:
        try:
            day = date.fromisoformat(value[:10])
        except ValueError:
            return None
        return day.isoformat() if day <= today else None
    return None


def reconcile(today: date | None = None) -> dict:
    today = today or date.today()
    research_path = ROOT / "data" / "research_index.json"
    research = load(research_path)
    research_events = research.get("events", {})
    changed_research = False
    updated = []
    pending = []
    for folder in sorted((ROOT / "database").glob("*/earnings/20*Q*")):
        ticker, quarter = folder.parents[1].name, folder.name
        packet = load(folder / "materials" / "analysis.json")
        if not packet.get("official_release_confirmed") or not packet.get("sources"):
            continue
        event_path = folder / "event.json"
        event = load(event_path)
        if (event.get("date_confidence") == "reported" and event.get("date_source")
                and (not packet.get("release_date") or packet["release_date"][:10] == event.get("earnings_date"))):
            recorded_date = event.get("earnings_date")
            if recorded_date:
                try:
                    recent = 0 <= (today - date.fromisoformat(recorded_date[:10])).days <= 45
                except ValueError:
                    recent = False
                if recent:
                    changed_research |= update_index(research_events, ticker, quarter, recorded_date[:10], folder)
                    update_embedded(ticker, quarter, recorded_date[:10], folder)
                    update_market_calendar(ticker, quarter, recorded_date[:10], recorded_date[:10],
                                           event["date_source"])
            continue
        value = event.get("earnings_date") or event.get("release_date") or packet.get("release_date")
        try:
            old_day = date.fromisoformat(value[:10]) if value else None
        except ValueError:
            old_day = None
        if old_day and abs((today - old_day).days) > 45:
            continue
        new_date = authoritative_date(packet, event, today)
        if not new_date:
            if event.get("date_confidence") != "confirmed" and packet.get("verification_status") not in {
                    "official_release_discovered", "sec_8k_earnings_exhibit_discovered"}:
                continue
            pending.append({"ticker": ticker, "quarter": quarter, "status": "actual_release_date_review",
                            "source": packet["sources"][0]})
            continue
        if (today - date.fromisoformat(new_date)).days > 45:
            continue
        source = packet.get("earnings_release_source_url") or packet["sources"][0]
        if not isinstance(source, str) or not source.startswith("https://"):
            pending.append({"ticker": ticker, "quarter": quarter, "status": "official_release_source_review"})
            continue
        old_date = old_day.isoformat() if old_day else new_date
        if abs((date.fromisoformat(new_date) - date.fromisoformat(old_date)).days) > 45:
            pending.append({"ticker": ticker, "quarter": quarter, "status": "date_change_over_45_days_review"})
            continue
        next_event = {**event, "ticker": ticker, "quarter": quarter, "earnings_date": new_date,
                      "date_confidence": "reported", "date_source": source}
        save(event_path, next_event)
        changed_research |= update_index(research_events, ticker, quarter, new_date, folder)
        update_embedded(ticker, quarter, new_date, folder)
        update_market_calendar(ticker, quarter, old_date, new_date, source)
        updated.append({"ticker": ticker, "quarter": quarter, "date": new_date, "source": source})
    if changed_research:
        research["generated_at"] = datetime.now(timezone.utc).isoformat()
        save(research_path, research)
    save(ROOT / "data" / "calendar_update_queue.json", {
        "checked_at": datetime.now(timezone.utc).isoformat(), "updated": updated, "pending": pending})
    return {"updated": updated, "pending": pending}


if __name__ == "__main__":
    print(json.dumps(reconcile(), ensure_ascii=False, indent=2))
