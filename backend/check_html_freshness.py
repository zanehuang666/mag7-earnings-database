"""Track official quarter packets not yet reflected in each HTML data series."""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def load(path, default):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


def quarter(value):
    match = re.search(r"(20\d{2})Q([1-4])", str(value or ""), re.I)
    return int(match.group(1)) * 4 + int(match.group(2)) if match else None


def period_quarter(row):
    explicit = quarter(row.get("calendar_quarter"))
    if explicit:
        return explicit
    end = row.get("quarter_end")
    if end and re.match(r"20\d\d-\d\d-\d\d", end):
        return int(end[:4]) * 4 + ((int(end[5:7]) - 1) // 3 + 1)
    return quarter(row.get("period_id"))


def main():
    companies = load(ROOT / "data" / "library_index.json", {}).get("companies", [])
    manual_audit = load(ROOT / "data" / "legacy_html_period_audit.json", {})
    legacy_audits = manual_audit.get("records", {})
    rows = []
    for company in companies:
        ticker = company["ticker"]
        root = ROOT / "database" / ticker
        view = load(root / "html-research" / "data" / "report-view.json", {})
        records = load(root / "html-research" / "data" / "periods.json", {}).get("records", [])
        displayed = [q for q in (period_quarter(r) for r in records) if q]
        available = []
        official_packets = []
        for packet_path in (root / "earnings").glob("20*Q*/materials/analysis.json"):
            packet = load(packet_path, {})
            if packet.get("official_release_confirmed"):
                q = quarter(packet_path.parents[1].name)
                if q:
                    if ticker == "AAPL":
                        q -= 1  # Apple packet folders use fiscal quarters; HTML uses period-end calendar quarters.
                    entry = (q, packet_path.relative_to(ROOT).as_posix())
                    official_packets.append(entry)
                    available.append(entry)
        # An independently verified EPS result also confirms that a new quarter
        # has been released, even when the official analysis packet is late.
        for eps_path in (root / "earnings").glob("20*Q*/eps-surprise.json"):
            eps = load(eps_path, {})
            if eps.get("actual_eps") is None or eps.get("result") not in {"beat", "miss", "in_line"}:
                continue
            q = quarter(eps_path.parent.name)
            if q:
                if ticker == "AAPL":
                    q -= 1
                available.append((q, eps_path.relative_to(ROOT).as_posix()))
        latest = max(available, default=(None, None))
        current = max(displayed, default=None)
        html = root / "html-research" / "output" / "overview.html"
        legacy_html = not records and html.exists()
        legacy_audit = legacy_audits.get(ticker, {}) if legacy_html else {}
        audited_quarter = quarter(legacy_audit.get("calendar_quarter"))
        legacy_verified = bool(
            audited_quarter and legacy_audit.get("has_group_revenue")
            and legacy_audit.get("has_group_operating_profit")
            and legacy_audit.get("html_sha256_lf") == hashlib.sha256(
                html.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
        ) if legacy_html else False
        if legacy_verified:
            current = audited_quarter
        pending = sorted({path for q, path in available if current is None or q > current})
        status = ("no_public_earnings" if ticker == "SPACEX" else
                  "legacy_html_unverified" if legacy_html and not legacy_verified else
                  "needs_source_mapping" if pending and not view.get("auto_generated_from_official_packets") else
                  "auto_refresh_pending" if pending else
                  "legacy_html_verified_current" if legacy_verified else "current_or_source_limited")
        rows.append({"ticker": ticker, "status": status,
                     "latest_official_packet": max(official_packets, default=(None, None))[1],
                     "latest_release_evidence": latest[1],
                     "latest_verified_html_quarter": legacy_audit.get("calendar_quarter") if legacy_verified else None,
                    "manual_html_audit_at": (legacy_audit.get("verified_at") or manual_audit.get("verified_at"))
                    if legacy_verified else None,
                     "pending_packets": [] if legacy_html and not legacy_verified else pending,
                     "auto_generated_html": bool(view.get("auto_generated_from_official_packets")),
                     "note": ("Embedded HTML manually checked; a changed file or newer release reopens review."
                              if legacy_verified else
                              "No structured period data: review embedded HTML figures manually."
                              if legacy_html else
                              "A period match does not certify chart completeness or source verification.")})
    output = {"generated_at": datetime.now(timezone.utc).isoformat(), "companies": rows}
    (ROOT / "data" / "html_update_queue.json").write_text(
        json.dumps(output, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print({s: sum(r["status"] == s for r in rows) for s in sorted({r["status"] for r in rows})})


if __name__ == "__main__":
    main()
