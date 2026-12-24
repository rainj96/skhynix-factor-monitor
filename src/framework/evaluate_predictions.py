"""Automatic Prediction Verification & Self-Iterating Factor Weight Calibrator.

Closes the compounding memory loop required by AGENTS.md:
1. Reads `knowledge/predictions_ledger.jsonl` and checks due predictions against realized closes
   in `data/raw/` (100% offline/deterministic from verified collector outputs).
2. Grades matured predictions (`WIN` / `LOSS` / `PARTIAL`) and updates `predictions_ledger.jsonl`.
3. Computes dynamic, self-iterating factor weights from:
   - 6M empirical factor IC (`data/processed/factor_ic_6m.csv`), down-weighting weak/noisy factors;
   - Multi-market OOS Risk-Engine scorecard (`data/processed/smart_money_monitor.json`);
   - Closed prediction win-rate summary.
4. Writes `data/processed/factor_calibration.json`.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd


def _load_price_series(asset: str, raw_dir: Path) -> pd.Series | None:
    """Resolve an asset symbol to a date-indexed close price Series from local raw CSVs."""
    candidates: list[Path] = []
    if asset.startswith("000660"):
        candidates.append(raw_dir / "skhynix_ohlcv_naver.csv")
    elif asset.startswith("07709"):
        candidates.append(raw_dir / "smart_money" / "07709_HK_daily.csv")
    elif asset.startswith("601398"):
        candidates.append(raw_dir / "smart_money" / "601398_daily.csv")
    else:
        code = asset.split(".")[0]
        candidates.extend([
            raw_dir / "smart_money" / f"{code}_daily.csv",
            raw_dir / "cn_ashare" / f"{code}_daily.csv",
            raw_dir / "cn_tech_leaders" / f"{code}_daily.csv",
        ])

    for p in candidates:
        if p.exists():
            df = pd.read_csv(p, parse_dates=["date"]).sort_values("date").dropna(subset=["close"])
            if not df.empty:
                return df.set_index("date")["close"].astype(float)
    return None


def _due_date_of(rec: dict[str, Any]) -> str | None:
    if rec.get("review_due"):
        return str(rec["review_due"])[:10]
    tw = str(rec.get("target_window") or "")
    if ".." in tw:
        return tw.split("..")[-1][:10]
    return None


def _base_date_of(rec: dict[str, Any]) -> str | None:
    return str(rec.get("logged_at") or rec.get("created_at") or "")[:10] or None


def _grade_prediction(rec: dict[str, Any], actual_pct: float) -> str:
    direction = str(rec.get("direction") or "").lower()
    rng = rec.get("expected_range_pct")
    low = rec.get("expected_pct_low") if rec.get("expected_pct_low") is not None else (rng[0] if isinstance(rng, list) and len(rng) == 2 else None)
    high = rec.get("expected_pct_high") if rec.get("expected_pct_high") is not None else (rng[1] if isinstance(rng, list) and len(rng) == 2 else None)

    in_range = (low is not None and high is not None and low <= actual_pct <= high)
    if any(k in direction for k in ("up", "rebound", "bull")):
        dir_ok = actual_pct > 0
    elif any(k in direction for k in ("bear", "down")):
        dir_ok = actual_pct <= 0
    else:
        dir_ok = in_range

    if dir_ok and in_range:
        return "WIN"
    if dir_ok or in_range:
        return "PARTIAL"
    return "LOSS"


def evaluate_predictions_and_calibrate(
    root: Path = Path("."),
    write_back: bool = True,
) -> dict[str, Any]:
    raw_dir = root / "data" / "raw"
    proc_dir = root / "data" / "processed"
    ledger_path = root / "knowledge" / "predictions_ledger.jsonl"
    proc_dir.mkdir(parents=True, exist_ok=True)

    records: list[dict[str, Any]] = []
    if ledger_path.exists():
        for line in ledger_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line:
                records.append(json.loads(line))

    updated_count = 0
    for rec in records:
        if rec.get("status") != "open":
            continue
        asset = str(rec.get("asset") or rec.get("ticker") or "")
        due_str = _due_date_of(rec)
        base_str = _base_date_of(rec)
        if not asset or not due_str or "_" in asset or "/" in asset:
            continue  # Skip composite relative-spread pairs without single-ticker series

        series = _load_price_series(asset, raw_dir)
        if series is None or series.empty:
            continue
        latest_dt = series.index.max().strftime("%Y-%m-%d")
        if latest_dt < due_str:
            continue  # Not yet matured

        # Resolve base price and due price
        base_px = rec.get("base_price")
        if base_px is None and base_str:
            sub_base = series[series.index <= pd.to_datetime(base_str)]
            if not sub_base.empty:
                base_px = float(sub_base.iloc[-1])
        sub_due = series[series.index <= pd.to_datetime(due_str)]
        if base_px is None or sub_due.empty:
            continue
        due_px = float(sub_due.iloc[-1])
        actual_pct = round((due_px / float(base_px) - 1.0) * 100.0, 2)

        rec["actual_pct"] = actual_pct
        rec["evaluated_close"] = round(due_px, 4)
        rec["evaluated_at"] = latest_dt
        rec["grade"] = _grade_prediction(rec, actual_pct)
        rec["status"] = "closed"
        updated_count += 1

    if write_back and updated_count > 0 and ledger_path.exists():
        ledger_path.write_text(
            "\n".join(json.dumps(r, ensure_ascii=False) for r in records) + "\n",
            encoding="utf-8",
        )

    closed = [r for r in records if r.get("status") == "closed"]
    open_recs = [r for r in records if r.get("status") == "open"]
    wins = sum(1 for r in closed if r.get("grade") == "WIN")
    partials = sum(1 for r in closed if r.get("grade") == "PARTIAL")
    losses = sum(1 for r in closed if r.get("grade") == "LOSS")
    win_rate = round((wins + 0.5 * partials) / len(closed) * 100.0, 1) if closed else None

    # Self-iterating factor weights from 6M empirical IC
    factor_weights: list[dict[str, Any]] = []
    ic_path = proc_dir / "factor_ic_6m.csv"
    if ic_path.exists():
        ic_df = pd.read_csv(ic_path)
        if not ic_df.empty and "factor" in ic_df.columns:
            ic_col = "ic_10d" if "ic_10d" in ic_df.columns else ic_df.columns[-1]
            ic_df["abs_ic"] = ic_df[ic_col].abs().fillna(0.0)
            # Decay weak noise factors (<0.08 |IC|) by 0.5x to prevent overfitting noise
            ic_df["raw_weight"] = ic_df.apply(
                lambda r: r["abs_ic"] * (0.5 if r["abs_ic"] < 0.08 else 1.0), axis=1
            )
            tot = float(ic_df["raw_weight"].sum())
            for _, r in ic_df.sort_values("raw_weight", ascending=False).head(8).iterrows():
                w_pct = round(float(r["raw_weight"]) / tot * 100.0, 1) if tot > 0 else 0.0
                status_tag = "核心有效" if r["abs_ic"] >= 0.15 else ("降权观察" if r["abs_ic"] < 0.08 else "辅助因子")
                factor_weights.append({
                    "factor": str(r["factor"]),
                    "ic_value": round(float(r[ic_col]), 3) if pd.notna(r[ic_col]) else 0.0,
                    "calibrated_weight_pct": w_pct,
                    "status": status_tag,
                })

    # Multi-market OOS strategy health
    oos_summary: list[dict[str, Any]] = []
    sm_path = proc_dir / "smart_money_monitor.json"
    if sm_path.exists():
        sm = json.loads(sm_path.read_text(encoding="utf-8"))
        for item in sm.get("ashare_watchlist") or []:
            if item.get("ok") and item.get("quant", {}).get("oos_backtest"):
                ob = item["quant"]["oos_backtest"]
                oos_summary.append({
                    "code": item["code"],
                    "name": item["name"],
                    "win_rate_pct": ob.get("win_rate_pct"),
                    "profit_factor": ob.get("profit_factor"),
                    "mdd_saved_pct_pts": ob.get("mdd_saved_pct_pts"),
                })

    calibration = {
        "calibrated_at_utc": datetime.now(timezone.utc).isoformat(),
        "ledger_summary": {
            "total_predictions": len(records),
            "closed_count": len(closed),
            "open_count": len(open_recs),
            "newly_closed_today": updated_count,
            "wins": wins,
            "partials": partials,
            "losses": losses,
            "closed_win_rate_pct": win_rate,
            "next_due_dates": sorted({d for d in (_due_date_of(r) for r in open_recs) if d})[:5],
        },
        "self_iterating_factor_weights": factor_weights,
        "ashare_oos_scorecard": oos_summary,
    }
    (proc_dir / "factor_calibration.json").write_text(
        json.dumps(calibration, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return calibration


if __name__ == "__main__":
    print(json.dumps(evaluate_predictions_and_calibrate(), ensure_ascii=False, indent=2))
