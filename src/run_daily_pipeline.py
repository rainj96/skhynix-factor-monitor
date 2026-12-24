"""Single-command daily pipeline entrypoint for local and cloud (GitHub Actions / Cloud Run) execution."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from src.collectors.market_data import collect_all
from src.collectors.smart_money_monitor import run_smart_money_monitor
from src.factors.factor_engine import build_factor_dataset
from src.framework.evaluate_predictions import evaluate_predictions_and_calibrate
from src.reports.build_multi_market_report import build_multi_market_reports
from src.reports.build_report import build_all_reports


def main() -> None:
    root = Path(__file__).resolve().parent.parent
    raw_dir = root / "data" / "raw"
    proc_dir = root / "data" / "processed"
    docs_dir = root / "docs"
    reports_dir = root / "reports"

    print("[1/5] Collecting live SK Hynix market, investor flow, peer/ADR, and news data...")
    audit = collect_all(raw_dir)
    print(json.dumps(audit, ensure_ascii=False, indent=2))

    print("[2/5] Computing 6-month empirical factors, IC, event study & conservative regime...")
    summary = build_factor_dataset(raw_dir, proc_dir)
    print(json.dumps(summary["window_6m"], ensure_ascii=False, indent=2))
    print(json.dumps(summary["tactical_score"], ensure_ascii=False, indent=2))

    print("[3/5] Generating SK Hynix interactive HTML dashboard & Markdown daily review...")
    artifacts = build_all_reports(raw_dir, proc_dir, docs_dir, reports_dir)
    print(json.dumps(artifacts, ensure_ascii=False, indent=2))

    print("[4/5] Running A-share + 07709.HK Smart-Money, Consensus & OOS Risk Radar...")
    sm = run_smart_money_monitor(raw_dir, proc_dir)

    print("[5/5] Grading due predictions & calibrating self-iterating factor weights...")
    cal = evaluate_predictions_and_calibrate(root=root, write_back=True)
    sm_artifacts = build_multi_market_reports(proc_dir, docs_dir, reports_dir)
    print(json.dumps({
        "radar_07709": sm.get("radar_07709", {}).get("verdict"),
        "ledger": cal.get("ledger_summary"),
        "artifacts": sm_artifacts,
    }, ensure_ascii=False, indent=2))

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
