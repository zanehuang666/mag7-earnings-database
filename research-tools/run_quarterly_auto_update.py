"""Retry and publish sourced Analysis, EPS and HTML for newly released quarters.

Each component writes only after its own evidence gate. A missing source stays
in the queue; the static site can still show the correct released calendar.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import subprocess
import sys
from datetime import date
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
START = date.fromisoformat(os.getenv("AUTO_QUARTER_START_DATE", "2026-12-10"))
QUEUE = ROOT / "data" / "quarterly_auto_update.json"
VALID_EPS = {"beat", "miss", "in_line"}


class QuarterRunError(RuntimeError):
    """One company's source or subprocess failed; other companies may proceed."""


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def save_if_changed(path: Path, payload: dict) -> None:
    content = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    if path.exists() and path.read_text(encoding="utf-8") == content:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def run(script: str, *args: str, pending_code: int | None = None, timeout: int = 900) -> dict:
    try:
        result = subprocess.run([sys.executable, str(ROOT / "research-tools" / script), *args],
                                cwd=ROOT, capture_output=True, text=True, encoding="utf-8",
                                errors="replace", timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        raise QuarterRunError(f"{script} timed out after {timeout}s") from exc
    if result.returncode not in ({0, pending_code} if pending_code is not None else {0}):
        raise QuarterRunError(f"{script} failed ({result.returncode}): {(result.stderr or result.stdout)[-500:]}")
    lines = [line for line in result.stdout.splitlines() if line.strip()]
    if not lines:
        return {"status": "pending", "reason": "script returned no result"}
    try:
        return json.loads(lines[-1])
    except json.JSONDecodeError:
        # The market Analysis command prints a multi-line JSON result.
        return json.loads(result.stdout)


def targets(today: date) -> list[dict]:
    events = load(ROOT / "data" / "library_index.json").get("events", [])
    latest = {}
    for row in events:
        raw = row.get("date")
        if not raw or not row.get("released") or row.get("date_confidence") != "reported":
            continue
        try:
            day = date.fromisoformat(raw)
        except ValueError:
            continue
        if not START <= day <= today or (today - day).days > 120:
            continue
        folder = ROOT / row["folder"]
        packet = load(folder / "materials" / "analysis.json")
        if not packet.get("official_release_confirmed") or not packet.get("sources"):
            continue
        ticker = row["ticker"]
        if ticker not in latest or row["date"] > latest[ticker]["date"]:
            latest[ticker] = row
    return sorted(latest.values(), key=lambda row: (row["date"], row["ticker"]))


def analysis_ready(folder: Path) -> bool:
    output = folder / "analysis" / "analysis.md"
    meta = load(folder / "analysis" / "analysis.meta.json")
    if not output.exists():
        return False
    if meta.get("status") == "manual_verified":
        return True
    if meta.get("status") != "automated_source_checked":
        return False
    audit = load(folder / "analysis" / "analysis.checks.json")
    if not audit.get("ok") or int(audit.get("market_sources_count") or 0) < 2:
        raise ValueError(f"auto Analysis lacks successful source audit: {folder}")
    if hashlib.sha256(output.read_bytes()).hexdigest() != meta.get("output_sha256"):
        raise ValueError(f"auto Analysis hash does not match: {folder}")
    return True


def eps_ready(folder: Path, ticker: str, quarter: str, release_date: str) -> bool:
    eps = load(folder / "eps-surprise.json")
    if eps.get("result") not in VALID_EPS:
        return False
    if (eps.get("ticker"), eps.get("quarter"), eps.get("report_date")) != (
            ticker, quarter, release_date):
        raise ValueError(f"EPS company, quarter or release date does not match calendar: {folder}")
    if not eps.get("source_url") or not eps.get("report_date"):
        raise ValueError(f"sourced EPS date missing: {folder}")
    actual, consensus = eps.get("actual_eps"), eps.get("consensus_eps")
    if (not isinstance(actual, (float, int)) or isinstance(actual, bool)
            or not isinstance(consensus, (float, int)) or isinstance(consensus, bool)
            or not math.isfinite(actual) or not math.isfinite(consensus)):
        raise ValueError(f"EPS actual/consensus missing: {folder}")
    difference = actual - consensus
    if eps.get("difference") is None or abs(difference - float(eps["difference"])) > 0.011:
        raise ValueError(f"EPS difference does not reconcile: {folder}")
    if consensus and (eps.get("surprise_pct") is None or
                      abs(difference / abs(consensus) * 100 - float(eps["surprise_pct"])) > 0.75):
        raise ValueError(f"EPS surprise percentage does not reconcile: {folder}")
    expected = "beat" if difference > 0 else "miss" if difference < 0 else "in_line"
    if expected != eps["result"]:
        raise ValueError(f"EPS verdict does not reconcile: {folder}")
    return True


def manual_html_ready(ticker: str, quarter: str) -> bool:
    """Accept a human-verified legacy report only while its audited bytes match."""
    audit = load(ROOT / "data" / "legacy_html_period_audit.json").get("records", {}).get(ticker, {})
    output = ROOT / "database" / ticker / "html-research" / "output" / "overview.html"
    if (audit.get("calendar_quarter") != quarter or not output.exists()
            or not audit.get("has_group_revenue") or not audit.get("has_group_operating_profit")
            or not str(audit.get("source_url", "")).startswith("https://")):
        return False
    digest = hashlib.sha256(output.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
    return digest == audit.get("html_sha256_lf")


def update_one(row: dict) -> dict:
    ticker, quarter = row["ticker"], row["quarter"]
    folder = ROOT / row["folder"]
    def component(script: str, *args: str, **kwargs) -> dict:
        try:
            return run(script, *args, **kwargs)
        except QuarterRunError as exc:
            return {"status": "pending", "reason": str(exc)}

    eps_run = component("update_eps_latest.py", "--ticker", ticker, "--quarter", quarter, timeout=90)
    market_run = component("auto_market_analysis.py", "--ticker", ticker, "--quarter", quarter, timeout=900)
    if manual_html_ready(ticker, quarter):
        candidate, html = {}, {"status": "manual_verified"}
    else:
        candidate = component("html_quarter_candidate.py", "--ticker", ticker, "--quarter", quarter, timeout=90)
        html = component("publish_latest_html.py", "--ticker", ticker, "--quarter", quarter,
                         pending_code=2, timeout=180)
    analysis_ok = analysis_ready(folder)
    eps_ok = eps_ready(folder, ticker, quarter, row["date"])
    html_ok = html.get("status") in {"published", "current", "manual_verified"}
    reasons = []
    if not analysis_ok:
        market_rows = market_run.get("items", [])
        issue = next((item.get("reason") for item in market_rows
                      if item.get("ticker") == ticker and item.get("quarter") == quarter and item.get("reason")), None)
        reasons.append("Analysis: " + (issue or market_run.get("reason") or "market source review pending"))
    if not eps_ok:
        eps_rows = eps_run.get("pending", [])
        issue = next((item.get("reason") for item in eps_rows
                      if item.get("ticker") == ticker and item.get("quarter") == quarter and item.get("reason")), None)
        reasons.append("EPS: " + (issue or eps_run.get("reason") or "comparable consensus pending"))
    if not html_ok:
        reasons.append("HTML: " + "; ".join(html.get("reasons") or [html.get("reason") or
                       candidate.get("reason") or "source review pending"]))
    return {"ticker": ticker, "quarter": quarter, "release_date": row["date"],
            "status": "complete" if analysis_ok and eps_ok and html_ok else "pending",
            "analysis": "complete" if analysis_ok else "pending",
            "eps": "complete" if eps_ok else "pending",
            "html": html.get("status"), "reasons": reasons}


def main() -> None:
    today = date.today()
    rows = targets(today)
    limit = max(1, int(os.getenv("AUTO_QUARTER_RUN_LIMIT", "3")))
    state = load(QUEUE)
    previous = state.get("items", [])
    old = {(row["ticker"], row["quarter"]): row for row in previous}
    cursor = int(state.get("cursor") or 0) % max(len(rows), 1)
    ordered = rows[cursor:] + rows[:cursor]
    selected = ordered[:limit]
    for row in selected:
        try:
            current = update_one(row)
        except QuarterRunError as exc:
            current = {"ticker": row["ticker"], "quarter": row["quarter"],
                       "release_date": row["date"], "status": "pending",
                       "analysis": "pending", "eps": "pending", "html": "pending",
                       "reasons": [str(exc)]}
        old[(current["ticker"], current["quarter"])] = current
        print(json.dumps(current, ensure_ascii=False), flush=True)
    current_keys = {(row["ticker"], row["quarter"]) for row in rows}
    items = sorted((value for key, value in old.items() if key in current_keys),
                   key=lambda row: (row["release_date"], row["ticker"]))
    next_cursor = (cursor + len(selected)) % len(rows) if len(rows) > limit else 0
    save_if_changed(QUEUE, {"schema_version": 1, "activation_date": START.isoformat(),
                            "cursor": next_cursor, "items": items})
    print(json.dumps({"targets": len(rows), "processed": len(selected),
                      "complete": sum(row["status"] == "complete" for row in items),
                      "pending": sum(row["status"] == "pending" for row in items)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
