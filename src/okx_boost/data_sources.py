from __future__ import annotations

import csv
import statistics
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

import requests

from .models import BoostToken, PairCandidate, GasWindow

DEXSCREENER = "https://api.dexscreener.com/latest/dex/tokens/{address}"
FEE_TOKEN_SEARCH = "https://web3.okx.com/priapi/v1/dx/trade/multi/feeToken/search"

_GROUP_CACHE: dict[str, str] = {}


def load_boost_tokens(csv_path: Path) -> list[BoostToken]:
    rows: list[BoostToken] = []
    with csv_path.open("r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            rows.append(BoostToken(**row))
    return rows


def lookup_token_group(token_address: str) -> str:
    if not token_address:
        return "other"
    key = token_address.lower().strip()
    if key in _GROUP_CACHE:
        return _GROUP_CACHE[key]

    if not key.startswith("0x"):
        _GROUP_CACHE[key] = "unknown"
        return "unknown"

    try:
        r = requests.get(
            FEE_TOKEN_SEARCH,
            params={"tokenAddress": token_address, "t": int(time.time() * 1000)},
            headers={
                "accept": "application/json",
                "app-type": "web",
                "x-locale": "zh_CN",
                "referer": "https://web3.okx.com/zh-hans/dex-fees/tokens",
                "user-agent": "Mozilla/5.0",
            },
            timeout=15,
        )
        r.raise_for_status()
        payload = r.json()
    except Exception:
        _GROUP_CACHE[key] = "unknown"
        return "unknown"

    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, list) or not data:
        _GROUP_CACHE[key] = "other"
        return "other"

    first = data[0] if isinstance(data[0], dict) else {}
    tag = str(first.get("tag") or "").strip().lower()
    if tag == "group1":
        g = "group1"
    elif tag == "group2":
        g = "group2"
    else:
        g = "other"

    _GROUP_CACHE[key] = g
    return g


def fetch_dex_metrics(token: BoostToken) -> PairCandidate | None:
    r = requests.get(DEXSCREENER.format(address=token.address), timeout=20)
    r.raise_for_status()
    data = r.json()
    pairs = data.get("pairs") or []
    if not pairs:
        return None

    best = max(
        pairs,
        key=lambda p: float((p.get("liquidity") or {}).get("usd") or 0),
    )
    liquidity = float((best.get("liquidity") or {}).get("usd") or 0)
    volume_24h = float((best.get("volume") or {}).get("h24") or 0)
    change_24h = float((best.get("priceChange") or {}).get("h24") or 0)

    quote = best.get("quoteToken") or {}
    quote_symbol = str(quote.get("symbol") or "")
    quote_address = str(quote.get("address") or "")
    quote_group = lookup_token_group(quote_address)

    score = (liquidity ** 0.5) * (volume_24h ** 0.5) * (token.multiplier + token.bonus_percent / 100)
    return PairCandidate(
        symbol=token.symbol,
        chain=token.chain,
        address=token.address,
        token_group=token.group,
        liquidity_usd=liquidity,
        volume_24h_usd=volume_24h,
        price_change_24h_pct=change_24h,
        bonus_percent=token.bonus_percent,
        multiplier=token.multiplier,
        dex=str(best.get("dexId") or ""),
        pair_address=str(best.get("pairAddress") or ""),
        pair_url=str(best.get("url") or ""),
        quote_symbol=quote_symbol,
        quote_address=quote_address,
        quote_group=quote_group,
        score=score,
    )


def filter_candidates(candidates: list[PairCandidate], min_liq: float, min_vol: float) -> list[PairCandidate]:
    return [
        c for c in candidates if c.liquidity_usd >= min_liq and c.volume_24h_usd >= min_vol
    ]


def best_gas_windows_from_history(gas_snapshots_csv: Path) -> list[GasWindow]:
    # gas_snapshots.csv columns: chain,timestamp_iso,fee_native
    buckets: dict[tuple[str, str, int], list[float]] = defaultdict(list)
    with gas_snapshots_csv.open("r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            ts = datetime.fromisoformat(row["timestamp_iso"]).astimezone(timezone.utc)
            key = (row["chain"], ts.strftime("%A"), ts.hour)
            buckets[key].append(float(row["fee_native"]))

    out: list[GasWindow] = []
    for (chain, weekday, hour), fees in buckets.items():
        if len(fees) < 2:
            continue
        out.append(
            GasWindow(
                chain=chain,
                weekday=weekday,
                hour_utc=hour,
                avg_fee_native=statistics.mean(fees),
                note="from local 7d snapshots",
            )
        )

    out.sort(key=lambda x: (x.chain, x.avg_fee_native))
    best_by_chain: dict[str, GasWindow] = {}
    for w in out:
        if w.chain not in best_by_chain:
            best_by_chain[w.chain] = w
    return list(best_by_chain.values())
