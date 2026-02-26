from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path


def _run_step(root: Path, title: str, module: str, args: list[str]) -> None:
    print(f"\n==> {title}")
    cmd = [sys.executable, "-m", module, *args]
    print("$", " ".join(cmd))
    subprocess.run(cmd, cwd=root, check=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the full OKX_Boost pipeline in one command")
    parser.add_argument("--skip-monitor", action="store_true", help="Skip boost monitor step")
    parser.add_argument("--headless", action="store_true", help="Run monitor in headless mode")
    parser.add_argument("--channel", default="", help="Browser channel for monitor (e.g. chrome)")
    parser.add_argument("--start-page", type=int, default=1)
    parser.add_argument("--end-page", type=int, default=5)
    parser.add_argument("--timeout-ms", type=int, default=60000)
    parser.add_argument("--delay-ms", type=int, default=20, help="Group lookup delay ms")
    args = parser.parse_args()

    root = Path(__file__).resolve().parents[2]

    if not args.skip_monitor:
        mon_args = [
            "--start-page",
            str(args.start_page),
            "--end-page",
            str(args.end_page),
            "--timeout-ms",
            str(args.timeout_ms),
        ]
        if args.headless:
            mon_args.append("--headless")
        if args.channel:
            mon_args.extend(["--channel", args.channel])

        _run_step(root, "Monitor boost tokens", "okx_boost.boost_monitor", mon_args)

    _run_step(root, "Build ranking csv", "okx_boost.ranking_build", [])
    _run_step(
        root,
        "Lookup token groups and update ranking",
        "okx_boost.group_lookup",
        ["--update-ranking", "--delay-ms", str(args.delay_ms)],
    )
    _run_step(root, "Generate final run report", "okx_boost.main", [])

    latest = root / "data" / "runs" / "latest.json"
    if latest.exists():
        latest_obj = json.loads(latest.read_text(encoding="utf-8"))
        report_json = Path(latest_obj.get("report_json", ""))
        summary = {}
        recommendations = []
        if report_json.exists():
            report_obj = json.loads(report_json.read_text(encoding="utf-8"))
            summary = report_obj.get("summary", {})
            recommendations = report_obj.get("recommendations", [])

        print("\n=== Run-All Summary ===")
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        if recommendations:
            top = recommendations[0]
            print(
                "Top recommendation:",
                f"{top.get('symbol')}/{top.get('quote_symbol')} ({top.get('chain')})",
                f"bonus={top.get('bonus_percent')}%",
                f"token_ca={top.get('token_ca')}",
            )
        print(f"Latest pointer: {latest}")


if __name__ == "__main__":
    main()
