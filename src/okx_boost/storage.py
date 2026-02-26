from __future__ import annotations

import csv
import json
from pathlib import Path

from .models import RunReport
from .reporter import render_report_from_run


def write_run_outputs(run: RunReport, root: Path) -> dict[str, Path]:
    run_dir = root / "data" / "runs" / run.meta.run_id
    run_dir.mkdir(parents=True, exist_ok=True)

    report_json = run_dir / "report.json"
    report_json.write_text(run.model_dump_json(indent=2), encoding="utf-8")

    rec_csv = run_dir / "recommendations.csv"
    with rec_csv.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "rank",
                "symbol",
                "quote_symbol",
                "chain",
                "dex",
                "bonus_percent",
                "token_group",
                "quote_group",
                "token_ca",
                "liquidity_usd",
                "volume_24h_usd",
                "score",
            ],
        )
        writer.writeheader()
        for r in run.recommendations:
            writer.writerow(r.model_dump())

    report_md = root / "reports" / f"report_{run.meta.run_id}.md"
    report_md.parent.mkdir(parents=True, exist_ok=True)
    report_md.write_text(render_report_from_run(run), encoding="utf-8")

    latest = root / "data" / "runs" / "latest.json"
    latest.write_text(
        json.dumps(
            {
                "run_id": run.meta.run_id,
                "generated_at": run.meta.generated_at,
                "report_json": str(report_json),
                "report_md": str(report_md),
                "recommendations_csv": str(rec_csv),
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    return {
        "run_dir": run_dir,
        "report_json": report_json,
        "recommendations_csv": rec_csv,
        "report_md": report_md,
        "latest": latest,
    }
