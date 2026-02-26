from __future__ import annotations

from pathlib import Path

from .pipeline import build_run_report
from .storage import write_run_outputs


def main() -> None:
    root = Path(__file__).resolve().parents[2]
    run = build_run_report(root)
    outputs = write_run_outputs(run, root)

    print(f"Run ID: {run.meta.run_id}")
    print(f"Report JSON: {outputs['report_json']}")
    print(f"Recommendations CSV: {outputs['recommendations_csv']}")
    print(f"Report Markdown: {outputs['report_md']}")
    print(f"Latest pointer: {outputs['latest']}")


if __name__ == "__main__":
    main()
