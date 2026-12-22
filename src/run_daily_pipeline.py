"""Single-command daily pipeline entrypoint for local and cloud (GitHub Actions / Cloud Run) execution."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from src.collectors.market_data import collect_all
from src.factors.factor_engine import build_factor_dataset
from src.reports.build_report import build_all_reports


def main() -> None:
    root = Path(__file__).resolve().parent.parent
    raw_dir = root / "data" / "raw"
    proc_dir = root / "data" / "processed"
    docs_dir = root / "docs"
    reports_dir = root / "reports"

    print("[1/3] Collecting live market, investor flow, peer/ADR, and news data...")
    audit = collect_all(raw_dir)
    print(json.dumps(audit, ensure_ascii=False, indent=2))

    print("[2/3] Computing 6-month empirical factors, IC, event study & conservative regime...")
    summary = build_factor_dataset(raw_dir, proc_dir)
    print(json.dumps(summary["window_6m"], ensure_ascii=False, indent=2))
    print(json.dumps(summary["tactical_score"], ensure_ascii=False, indent=2))

    print("[3/3] Generating interactive HTML dashboard & Markdown daily review...")
    artifacts = build_all_reports(raw_dir, proc_dir, docs_dir, reports_dir)
    print(json.dumps(artifacts, ensure_ascii=False, indent=2))

    # Append run log to data/processed/run_history.jsonl for cloud auditability
    history_path = proc_dir / "run_history.jsonl"
    record = {
        "run_at_utc": datetime.now(timezone.utc).isoformat(),
        "latest_trading_date": summary["window_6m"]["end"],
        "latest_close_krw": summary["window_6m"]["latest_close_krw"],
        "tactical_score": summary["tactical_score"]["composite"],
        "regime": summary["tactical_score"]["regime"],
        "news_count": summary["news_summary"]["total"],
    }
    with history_path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")
    print("Pipeline completed successfully.")


if __name__ == "__main__":
    main()
