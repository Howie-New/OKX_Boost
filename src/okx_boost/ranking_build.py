from __future__ import annotations

import argparse
import csv
import json
from datetime import datetime
from pathlib import Path


def build_ranking_from_capture(root: Path, source_file: Path | None = None) -> Path:
    monitor_dir = root / "data" / "boost_monitor"
    if source_file is None:
        files = sorted(monitor_dir.glob("captured_tokens_*.json"))
        if not files:
            raise FileNotFoundError("No captured_tokens_*.json found in data/boost_monitor")
        source_file = files[-1]

    rows = json.loads(source_file.read_text(encoding="utf-8"))
    if not isinstance(rows, list):
        raise ValueError(f"Invalid json rows in {source_file}")

    dedup: dict[tuple[str, str], dict] = {}
    for r in rows:
        chain = str(r.get("chain", "unknown")).strip().lower()
        address = str(r.get("address", "")).strip()
        if not address:
            continue
        key = (chain, address.lower())
        bonus = int(r.get("bonus_percent", 0) or 0)
        prev = dedup.get(key)
        if prev is None or bonus > int(prev.get("bonus_percent", 0) or 0):
            dedup[key] = {
                "symbol": str(r.get("symbol", "")).upper(),
                "chain": chain,
                "address": address,
                "bonus_percent": bonus,
            }

    out = root / "data" / "okx_boost_ranking.csv"
    rank_date = datetime.now().strftime("%Y-%m-%d")
    with out.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(
            f,
            fieldnames=[
                "symbol",
                "chain",
                "address",
                "group",
                "bonus_percent",
                "in_boost_ranking_since",
                "multiplier",
            ],
        )
        w.writeheader()
        for item in sorted(dedup.values(), key=lambda x: (-x["bonus_percent"], x["symbol"], x["chain"])):
            w.writerow(
                {
                    "symbol": item["symbol"],
                    "chain": item["chain"],
                    "address": item["address"],
                    "group": "other",
                    "bonus_percent": item["bonus_percent"],
                    "in_boost_ranking_since": rank_date,
                    "multiplier": 0.85,
                }
            )

    return out


def main() -> None:
    parser = argparse.ArgumentParser(description="Build okx_boost_ranking.csv from captured boost tokens json")
    parser.add_argument("--source", default="", help="Optional captured_tokens_*.json path")
    args = parser.parse_args()

    root = Path(__file__).resolve().parents[2]
    src = Path(args.source) if args.source else None
    if src and not src.is_absolute():
        src = (root / src).resolve()

    out = build_ranking_from_capture(root, src)
    print(f"Ranking generated: {out}")


if __name__ == "__main__":
    main()
