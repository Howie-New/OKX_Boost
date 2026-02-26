from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class BoostToken(BaseModel):
    symbol: str
    chain: str
    address: str
    group: str
    bonus_percent: int
    in_boost_ranking_since: str
    multiplier: float


class PairCandidate(BaseModel):
    symbol: str
    chain: str
    address: str
    token_group: str
    liquidity_usd: float
    volume_24h_usd: float
    price_change_24h_pct: float
    bonus_percent: int
    multiplier: float
    dex: str
    pair_address: str
    pair_url: str
    quote_symbol: str
    quote_address: str
    quote_group: str
    score: float


class GasWindow(BaseModel):
    chain: str
    weekday: str
    hour_utc: int
    avg_fee_native: float
    note: str


class Recommendation(BaseModel):
    rank: int
    symbol: str
    quote_symbol: str
    chain: str
    dex: str
    bonus_percent: int
    token_group: str
    quote_group: str
    token_ca: str
    liquidity_usd: float
    volume_24h_usd: float
    score: float


class RunMeta(BaseModel):
    run_id: str
    generated_at: str
    source_ranking_csv: str
    filters: dict[str, Any] = Field(default_factory=dict)


class RunReport(BaseModel):
    meta: RunMeta
    summary: dict[str, Any] = Field(default_factory=dict)
    recommendations: list[Recommendation] = Field(default_factory=list)
    gas_windows: list[GasWindow] = Field(default_factory=list)
