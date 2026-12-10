"""Restore archived market-sourced Analysis after an official-only bot overwrite.

Uses the current analysis queue so only the latest two released quarters are
considered. The current version is archived before restoring the latest prior
market version. Run without --apply to inspect the proposed changes.
"""
from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def version_files(meta: Path) -> dict[str, Path]:
    stem = meta.name.removesuffix(".meta.json")
    return {suffix: meta.with_name(stem + suffix)
            for suffix in (".md", ".meta.json", ".checks.json")}


def restore(item: dict, apply: bool) -> None:
    folder = ROOT / "database" / item["ticker"] / "earnings" / item["quarter"] / "analysis"
    current = {suffix: folder / ("analysis" + suffix)
               for suffix in (".md", ".meta.json", ".checks.json")}
    if not current[".md"].exists() or not current[".meta.json"].exists():
        raise ValueError(f"Missing current Analysis: {folder}")
    current_meta = load(current[".meta.json"])
    if str(current_meta.get("rewrite_version", "")).startswith("market-analysis-"):
        print(item["ticker"], item["quarter"], "already market-sourced")
        return

    candidates = []
    for meta in (folder / "history").glob("analysis-*.meta.json"):
        record = load(meta)
        files = version_files(meta)
        if (str(record.get("rewrite_version", "")).startswith("market-analysis-")
                and len(record.get("sources", [])) >= 2
                and files[".md"].exists()):
            candidates.append((record.get("generated_at", ""), files))
    if not candidates:
        raise ValueError(f"No archived market version: {folder}")
    _, source = max(candidates, key=lambda row: row[0])
    stamp = (str(current_meta.get("generated_at", "unknown"))
             .replace("-", "").replace(":", "").replace(".", "").replace("+", ""))
    backup = {suffix: folder / "history" / (f"analysis-{stamp}-source-limited-backup" + suffix)
              for suffix in current}
    if any(path.exists() for path in backup.values()):
        raise ValueError(f"Backup already exists: {folder}")
    print(item["ticker"], item["quarter"], "<-", source[".md"].name)
    if not apply:
        return
    for suffix, path in current.items():
        if path.exists():
            shutil.copyfile(path, backup[suffix])
    for suffix, path in source.items():
        if path.exists():
            shutil.copyfile(path, current[suffix])


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    queue = load(ROOT / "data" / "analysis_update_queue.json")
    items = [item for item in queue["items"]
             if item["status"] == "legacy_analysis_market_review_pending"]
    for item in items:
        restore(item, args.apply)
    print(f"{'restored' if args.apply else 'would restore'} {len(items)} Analysis reports")


if __name__ == "__main__":
    main()
