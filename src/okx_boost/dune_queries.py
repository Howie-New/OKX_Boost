from __future__ import annotations

import argparse
import json
import os
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests
import yaml


API_BASE = "https://api.dune.com/api/v1"


@dataclass
class DuneQueryDef:
    key: str
    name: str
    query_id: int
    category: str
    freshness_hours: int = 24
    note: str = ""


def _read_config(path: Path) -> list[DuneQueryDef]:
    obj = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    out: list[DuneQueryDef] = []
    for r in obj.get("queries", []):
        out.append(
            DuneQueryDef(
                key=str(r["key"]),
                name=str(r["name"]),
                query_id=int(r["query_id"]),
                category=str(r.get("category", "general")),
                freshness_hours=int(r.get("freshness_hours", 24)),
                note=str(r.get("note", "")),
            )
        )
    return out


def _headers(api_key: str) -> dict[str, str]:
    return {"X-Dune-API-Key": api_key, "Content-Type": "application/json"}


def _execute_query(api_key: str, query_id: int) -> str:
    r = requests.post(f"{API_BASE}/query/{query_id}/execute", headers=_headers(api_key), json={}, timeout=30)
    r.raise_for_status()
    payload = r.json()
    return str(payload["execution_id"])


def _wait_status(api_key: str, execution_id: str, timeout_s: int = 240, poll_s: float = 2.0) -> dict[str, Any]:
    start = time.time()
    last: dict[str, Any] = {}
    while time.time() - start < timeout_s:
        try:
            r = requests.get(
                f"{API_BASE}/execution/{execution_id}/status",
                headers=_headers(api_key),
                timeout=45,
            )
            r.raise_for_status()
            last = r.json()
        except requests.RequestException:
            # transient network/read timeout: continue polling
            time.sleep(poll_s)
            continue

        state = str(last.get("state", ""))
        if state in {"QUERY_STATE_COMPLETED", "QUERY_STATE_FAILED", "QUERY_STATE_CANCELLED", "QUERY_STATE_EXPIRED"}:
            return last
        time.sleep(poll_s)
    raise TimeoutError(f"execution {execution_id} timed out")


def _get_results(api_key: str, execution_id: str, limit: int = 20) -> dict[str, Any]:
    r = requests.get(
        f"{API_BASE}/execution/{execution_id}/results",
        headers=_headers(api_key),
        params={"limit": limit},
        timeout=30,
    )
    r.raise_for_status()
    return r.json()


def _parse_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    v = value.replace("Z", "+00:00")
    try:
        return datetime.fromisoformat(v)
    except ValueError:
        return None


def _freshness_note(ended_at: str | None, freshness_hours: int) -> tuple[bool, str]:
    dt = _parse_dt(ended_at)
    if dt is None:
        return False, "无法判断时效"
    now = datetime.now(timezone.utc)
    age_h = (now - dt).total_seconds() / 3600
    ok = age_h <= freshness_hours
    return ok, f"{age_h:.1f}h"


def _summarize_rows(rows: list[dict[str, Any]]) -> dict[str, Any]:
    if not rows:
        return {"rows_preview": 0, "preview": []}
    return {
        "rows_preview": len(rows),
        "preview": rows[:5],
    }


def run_dune_pack(root: Path, limit: int = 20) -> dict[str, Any]:
    cfg_path = root / "config" / "dune_queries.yaml"
    if not cfg_path.exists():
        raise FileNotFoundError(f"missing config: {cfg_path}")

    api_key = os.getenv("DUNE_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("DUNE_API_KEY is missing. Use process-level env injection from ~/.secrets/dune.env")

    query_defs = _read_config(cfg_path)
    run_id = datetime.now().strftime("%Y%m%d_%H%M%S")
    generated_at = datetime.now(timezone.utc).isoformat()

    results: list[dict[str, Any]] = []
    for q in query_defs:
        item: dict[str, Any] = {
            "key": q.key,
            "name": q.name,
            "query_id": q.query_id,
            "category": q.category,
            "note": q.note,
        }
        try:
            execution_id = _execute_query(api_key, q.query_id)
            status = _wait_status(api_key, execution_id)
            item["execution_id"] = execution_id
            item["state"] = status.get("state")
            item["submitted_at"] = status.get("submitted_at")
            item["execution_ended_at"] = status.get("execution_ended_at")
            item["result_metadata"] = status.get("result_metadata", {})

            if item["state"] == "QUERY_STATE_COMPLETED":
                payload = _get_results(api_key, execution_id, limit=limit)
                rows = ((payload.get("result") or {}).get("rows") or [])
                item["result_preview"] = _summarize_rows(rows)
                fresh_ok, age = _freshness_note(item.get("execution_ended_at"), q.freshness_hours)
                item["freshness_ok"] = fresh_ok
                item["freshness_age"] = age
                item["freshness_threshold_hours"] = q.freshness_hours
            else:
                item["error"] = f"state={item['state']}"
        except Exception as e:
            item["state"] = "ERROR"
            item["error"] = str(e)

        results.append(item)

    summary = {
        "total": len(results),
        "completed": sum(1 for r in results if r.get("state") == "QUERY_STATE_COMPLETED"),
        "freshness_alerts": sum(
            1
            for r in results
            if r.get("state") == "QUERY_STATE_COMPLETED" and not bool(r.get("freshness_ok"))
        ),
        "errors": sum(1 for r in results if r.get("state") in {"ERROR", "QUERY_STATE_FAILED", "QUERY_STATE_CANCELLED", "QUERY_STATE_EXPIRED"}),
    }

    obj = {
        "meta": {
            "run_id": run_id,
            "generated_at": generated_at,
            "source": str(cfg_path),
        },
        "summary": summary,
        "queries": results,
    }

    out_dir = root / "data" / "runs" / run_id
    out_dir.mkdir(parents=True, exist_ok=True)
    out_json = out_dir / "dune_queries.json"
    out_md = root / "reports" / f"dune_queries_{run_id}.md"

    out_json.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    out_md.write_text(render_markdown(obj), encoding="utf-8")

    return {
        "run_id": run_id,
        "json": str(out_json),
        "md": str(out_md),
        "summary": summary,
    }


def render_markdown(obj: dict[str, Any]) -> str:
    lines: list[str] = []
    meta = obj.get("meta", {})
    summary = obj.get("summary", {})
    lines.append("# OKX Boost · Dune 查询巡检\n")
    lines.append(f"Run ID: {meta.get('run_id')}")
    lines.append(f"Generated at (UTC): {meta.get('generated_at')}\n")

    lines.append("## Summary")
    for k in ["total", "completed", "freshness_alerts", "errors"]:
        lines.append(f"- {k}: {summary.get(k, 0)}")

    lines.append("\n## Query Details")
    for q in obj.get("queries", []):
        lines.append(f"\n### {q.get('name')} (id={q.get('query_id')})")
        lines.append(f"- key: {q.get('key')}")
        lines.append(f"- category: {q.get('category')}")
        lines.append(f"- state: {q.get('state')}")
        if q.get("note"):
            lines.append(f"- note: {q.get('note')}")
        if q.get("state") == "QUERY_STATE_COMPLETED":
            lines.append(
                f"- freshness: {'OK' if q.get('freshness_ok') else 'STALE'} "
                f"(age={q.get('freshness_age')}, threshold={q.get('freshness_threshold_hours')}h)"
            )
            md = q.get("result_metadata") or {}
            lines.append(f"- rows_total: {md.get('total_row_count', md.get('row_count', 'n/a'))}")
            preview = ((q.get("result_preview") or {}).get("preview") or [])
            if preview:
                lines.append("- preview:")
                for row in preview[:3]:
                    lines.append(f"  - `{json.dumps(row, ensure_ascii=False)}`")
        if q.get("error"):
            lines.append(f"- error: {q.get('error')}")

    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description="Run configured Dune queries for OKX_Boost and generate a summary report")
    parser.add_argument("--limit", type=int, default=20, help="result preview rows per query")
    args = parser.parse_args()

    root = Path(__file__).resolve().parents[2]
    outputs = run_dune_pack(root, limit=args.limit)

    print(f"Run ID: {outputs['run_id']}")
    print(f"Dune JSON: {outputs['json']}")
    print(f"Dune Markdown: {outputs['md']}")
    print(f"Summary: {json.dumps(outputs['summary'], ensure_ascii=False)}")


if __name__ == "__main__":
    main()
