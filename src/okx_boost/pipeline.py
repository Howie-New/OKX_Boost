from __future__ import annotations

from datetime import datetime
from pathlib import Path

import yaml

from .data_sources import best_gas_windows_from_history, fetch_dex_metrics, filter_candidates, load_boost_tokens
from .models import Recommendation, RunMeta, RunReport


def build_run_report(root: Path) -> RunReport:
    config_path = root / "config" / "wallet.yaml"
    ranking_csv = root / "data" / "okx_boost_ranking.csv"
    gas_csv = root / "data" / "gas_snapshots.csv"

    if not ranking_csv.exists():
        raise FileNotFoundError("Missing data/okx_boost_ranking.csv")

    cfg = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    min_liq = float(cfg["filters"]["min_liquidity_usd"])
    min_vol = float(cfg["filters"]["min_24h_volume_usd"])

    tokens = load_boost_tokens(ranking_csv)
    stage_tokens = [
        t
        for t in tokens
        if t.multiplier == 0.85 and t.bonus_percent in {50, 20} and str(t.group).lower() == "other"
    ]

    fetched_candidates = []
    for t in stage_tokens:
        c = fetch_dex_metrics(t)
        if c:
            fetched_candidates.append(c)

    strict_all = [c for c in fetched_candidates if c.quote_group == "group1"]
    strict_market = filter_candidates(strict_all, min_liq, min_vol)

    tier_50_market = sorted([c for c in strict_market if c.bonus_percent == 50], key=lambda x: x.score, reverse=True)
    tier_20_market = sorted([c for c in strict_market if c.bonus_percent == 20], key=lambda x: x.score, reverse=True)

    picked = tier_50_market[:3]
    if len(picked) < 3:
        picked.extend(tier_20_market[: 3 - len(picked)])

    # fallback: if market thresholds leave <3,补位 from strict_all (still token=other + quote=group1)
    if len(picked) < 3:
        used = {(c.chain, c.address.lower()) for c in picked}
        tier_50_fallback = [
            c
            for c in sorted([x for x in strict_all if x.bonus_percent == 50], key=lambda x: x.score, reverse=True)
            if (c.chain, c.address.lower()) not in used
        ]
        for c in tier_50_fallback:
            if len(picked) >= 3:
                break
            picked.append(c)
            used.add((c.chain, c.address.lower()))

    if len(picked) < 3:
        used = {(c.chain, c.address.lower()) for c in picked}
        tier_20_fallback = [
            c
            for c in sorted([x for x in strict_all if x.bonus_percent == 20], key=lambda x: x.score, reverse=True)
            if (c.chain, c.address.lower()) not in used
        ]
        for c in tier_20_fallback:
            if len(picked) >= 3:
                break
            picked.append(c)
            used.add((c.chain, c.address.lower()))

    recommendations = [
        Recommendation(
            rank=i,
            symbol=c.symbol,
            quote_symbol=c.quote_symbol,
            chain=c.chain,
            dex=c.dex,
            bonus_percent=c.bonus_percent,
            token_group=c.token_group,
            quote_group=c.quote_group,
            token_ca=c.address,
            liquidity_usd=c.liquidity_usd,
            volume_24h_usd=c.volume_24h_usd,
            score=c.score,
        )
        for i, c in enumerate(picked, 1)
    ]

    gas_windows = best_gas_windows_from_history(gas_csv) if gas_csv.exists() else []

    run_id = datetime.now().strftime("%Y%m%d_%H%M%S")
    meta = RunMeta(
        run_id=run_id,
        generated_at=datetime.now().isoformat(timespec="seconds"),
        source_ranking_csv=str(ranking_csv),
        filters={
            "multiplier": 0.85,
            "bonus_allowed": [50, 20],
            "token_group": "other",
            "quote_group": "group1",
            "min_liquidity_usd": min_liq,
            "min_volume_24h_usd": min_vol,
        },
    )

    summary = {
        "tokens_total": len(tokens),
        "tokens_after_strict_token_filter": len(stage_tokens),
        "candidates_fetched": len(fetched_candidates),
        "candidates_after_quote_group_filter": len(strict_all),
        "candidates_after_market_filter": len(strict_market),
        "recommendations_count": len(recommendations),
        "filled_by_fallback": max(0, len(recommendations) - len(tier_50_market[:3]) - len(tier_20_market[: max(0, 3 - len(tier_50_market[:3]))])),
    }

    return RunReport(
        meta=meta,
        summary=summary,
        recommendations=recommendations,
        gas_windows=gas_windows,
    )
