from __future__ import annotations

from datetime import datetime
from pathlib import Path

from .models import GasWindow, PairCandidate, RunReport


def render_report(candidates: list[PairCandidate], gas_windows: list[GasWindow]) -> str:
    """Legacy renderer kept for backward compatibility."""
    lines: list[str] = []
    lines.append("# OKX Boost Screener Report\n")
    lines.append(f"Generated at: {datetime.now().isoformat(timespec='seconds')}\n")

    lines.append("## A) Strict candidates (0.85x + bonus, token=other, quote=group1)")
    if not candidates:
        lines.append("- No candidate passed strict filters.")
    else:
        for i, c in enumerate(candidates, 1):
            lines.append(
                f"- {i}. {c.symbol} / {c.quote_symbol} ({c.chain}, {c.dex}) | bonus={c.bonus_percent}% | "
                f"token_group={c.token_group} | token_ca={c.address} | "
                f"liq=${c.liquidity_usd:,.0f} | vol24h=${c.volume_24h_usd:,.0f}"
            )

    lines.append("\n## B) Suggested low-fee execution windows (UTC)")
    if not gas_windows:
        lines.append("- Missing local gas snapshots (data/gas_snapshots.csv)")
    else:
        for g in gas_windows:
            lines.append(
                f"- {g.chain}: {g.weekday} {g.hour_utc:02d}:00 UTC | avg fee={g.avg_fee_native:.8f} ({g.note})"
            )

    lines.append("\n## C) Execution checklist")
    lines.append("- Use only one main wallet (already aligned with your setup)")
    lines.append("- Enable MEV protection")
    lines.append("- Only trade strict-qualified pairs: token(other) vs quote(group1)")
    lines.append("- Split orders into small clips in selected windows")
    lines.append("- Re-check Boost inclusion before increasing size")
    lines.append("- Stop if pair becomes illiquid or spread expands")
    return "\n".join(lines) + "\n"


def render_report_from_run(run: RunReport) -> str:
    lines: list[str] = []
    lines.append("# OKX Boost Screener Report\n")
    lines.append(f"Run ID: {run.meta.run_id}")
    lines.append(f"Generated at: {run.meta.generated_at}\n")

    lines.append("## Summary")
    for k, v in run.summary.items():
        lines.append(f"- {k}: {v}")

    lines.append("\n## Recommendations")
    if not run.recommendations:
        lines.append("- No candidate passed strict filters.")
    else:
        for r in run.recommendations:
            lines.append(
                f"- {r.rank}. {r.symbol} / {r.quote_symbol} ({r.chain}, {r.dex}) | bonus={r.bonus_percent}% | "
                f"token_group={r.token_group} | token_ca={r.token_ca} | "
                f"liq=${r.liquidity_usd:,.0f} | vol24h=${r.volume_24h_usd:,.0f}"
            )

    lines.append("\n## Gas windows (UTC)")
    if not run.gas_windows:
        lines.append("- Missing local gas snapshots (data/gas_snapshots.csv)")
    else:
        for g in run.gas_windows:
            lines.append(
                f"- {g.chain}: {g.weekday} {g.hour_utc:02d}:00 UTC | avg fee={g.avg_fee_native:.8f} ({g.note})"
            )

    return "\n".join(lines) + "\n"


def write_report(text: str, out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    path = out_dir / f"report_{ts}.md"
    path.write_text(text, encoding="utf-8")
    return path
