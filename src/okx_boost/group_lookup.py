from __future__ import annotations

import argparse
import csv
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import requests

FEE_TOKEN_SEARCH_URL = "https://web3.okx.com/priapi/v1/dx/trade/multi/feeToken/search"


def _norm_group(tag: str | None) -> str:
    if not tag:
        return "other"
    t = tag.strip().lower()
    if t == "group1":
        return "group1"
    if t == "group2":
        return "group2"
    return "other"


def _parse_bonus_set(text: str) -> set[int]:
    out: set[int] = set()
    for p in text.split(","):
        p = p.strip()
        if not p:
            continue
        out.add(int(p))
    return out


def _lookup_one(session: requests.Session, token_address: str, timeout: int) -> dict[str, Any]:
    params = {
        "tokenAddress": token_address,
        "t": int(time.time() * 1000),
    }
    headers = {
        "accept": "application/json",
        "app-type": "web",
        "x-locale": "zh_CN",
        "referer": "https://web3.okx.com/zh-hans/dex-fees/tokens",
        "user-agent": "Mozilla/5.0",
    }
    r = session.get(FEE_TOKEN_SEARCH_URL, params=params, headers=headers, timeout=timeout)
    result: dict[str, Any] = {
        "http_status": r.status_code,
        "ok": False,
        "code": None,
        "group_tag": "",
        "group": "other",
        "resp_symbol": "",
        "resp_chain": "",
        "error": "",
    }

    try:
        payload = r.json()
    except Exception as e:  # pragma: no cover
        result["error"] = f"json_error: {e}"
        return result

    result["code"] = payload.get("code")
    if payload.get("code") != 0:
        result["error"] = str(payload.get("msg") or payload.get("error_message") or "api_error")
        return result

    data = payload.get("data")
    if not isinstance(data, list) or not data:
        # not found => treat as other
        result["ok"] = True
        result["group"] = "other"
        return result

    first = data[0] if isinstance(data[0], dict) else {}
    tag = str(first.get("tag") or "")
    result["ok"] = True
    result["group_tag"] = tag
    result["group"] = _norm_group(tag)
    result["resp_symbol"] = str(first.get("symbol") or "")
    result["resp_chain"] = str(first.get("chainName") or first.get("chainId") or "")
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description="Query OKX fee-token API for group1/group2/other by token address")
    parser.add_argument("--input", default="data/okx_boost_ranking.csv", help="Input ranking csv")
    parser.add_argument("--bonus", default="50,20", help="Bonus filter, comma-separated (default: 50,20)")
    parser.add_argument("--multiplier", type=float, default=0.85, help="Multiplier filter (default: 0.85)")
    parser.add_argument("--timeout", type=int, default=20, help="HTTP timeout seconds")
    parser.add_argument("--delay-ms", type=int, default=120, help="Delay between requests")
    parser.add_argument(
        "--output",
        default="",
        help="Output csv path (default: data/boost_monitor/group_lookup_<timestamp>.csv)",
    )
    parser.add_argument(
        "--update-ranking",
        action="store_true",
        help="Write queried group results back into input ranking csv (group column)",
    )
    args = parser.parse_args()

    root = Path(__file__).resolve().parents[2]
    input_path = (root / args.input).resolve() if not Path(args.input).is_absolute() else Path(args.input)
    if not input_path.exists():
        raise SystemExit(f"Input not found: {input_path}")

    bonus_set = _parse_bonus_set(args.bonus)

    rows: list[dict[str, Any]] = []
    with input_path.open("r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            rows.append(dict(row))

    targets: list[dict[str, Any]] = []
    for row in rows:
        try:
            b = int(float(str(row.get("bonus_percent", 0))))
            m = float(str(row.get("multiplier", 0)))
        except Exception:
            continue
        if b in bonus_set and abs(m - args.multiplier) < 1e-9:
            if row.get("address"):
                targets.append(row)

    if not targets:
        raise SystemExit("No targets matched filters.")

    now = datetime.now().strftime("%Y%m%d_%H%M%S")
    if args.output:
        out_path = (root / args.output).resolve() if not Path(args.output).is_absolute() else Path(args.output)
    else:
        out_path = root / "data" / "boost_monitor" / f"group_lookup_{now}.csv"
    out_path.parent.mkdir(parents=True, exist_ok=True)

    session = requests.Session()
    results: list[dict[str, Any]] = []
    group_map: dict[str, str] = {}

    for i, row in enumerate(targets, 1):
        address = str(row.get("address", "")).strip()
        lookup = _lookup_one(session, address, timeout=args.timeout)
        record = {
            "symbol": row.get("symbol", ""),
            "chain": row.get("chain", ""),
            "address": address,
            "bonus_percent": row.get("bonus_percent", ""),
            "multiplier": row.get("multiplier", ""),
            "http_status": lookup["http_status"],
            "api_code": lookup["code"],
            "ok": lookup["ok"],
            "group_tag": lookup["group_tag"],
            "group": lookup["group"],
            "resp_symbol": lookup["resp_symbol"],
            "resp_chain": lookup["resp_chain"],
            "error": lookup["error"],
        }
        results.append(record)
        if lookup["ok"]:
            group_map[address.lower()] = lookup["group"]

        print(f"[{i}/{len(targets)}] {row.get('symbol','')} {address} -> {lookup['group']} ({lookup['group_tag']})")
        time.sleep(max(args.delay_ms, 0) / 1000)

    with out_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "symbol",
                "chain",
                "address",
                "bonus_percent",
                "multiplier",
                "http_status",
                "api_code",
                "ok",
                "group_tag",
                "group",
                "resp_symbol",
                "resp_chain",
                "error",
            ],
        )
        writer.writeheader()
        writer.writerows(results)

    if args.update_ranking:
        with input_path.open("w", encoding="utf-8", newline="") as f:
            if not rows:
                raise SystemExit("No rows to update")
            fieldnames = list(rows[0].keys())
            if "group" not in fieldnames:
                fieldnames.append("group")
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            for row in rows:
                addr = str(row.get("address", "")).strip().lower()
                if addr in group_map:
                    row["group"] = group_map[addr]
                writer.writerow(row)

    ok_count = sum(1 for r in results if r["ok"])
    g1 = sum(1 for r in results if r["group"] == "group1")
    g2 = sum(1 for r in results if r["group"] == "group2")
    other = sum(1 for r in results if r["group"] == "other")

    print(f"\nDone. Queried: {len(results)}, OK: {ok_count}")
    print(f"Group summary: group1={g1}, group2={g2}, other={other}")
    print(f"Saved: {out_path}")
    if args.update_ranking:
        print(f"Ranking updated in-place: {input_path}")


if __name__ == "__main__":
    main()
