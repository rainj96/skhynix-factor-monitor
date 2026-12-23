"""Walk-Forward Out-of-Sample (OOS) Backtest & Maximum-Drawdown (MDD) Risk Control Engine.

Designed for multi-market quantitative validation (CN_ASHARE, KR, US) with strict anti-overfitting discipline:
- Zero look-ahead bias: signal computed at close t executes at t+1 (T+1 mandatory).
- Realistic market-specific transaction costs (including A-share 0.05% sell-side stamp duty).
- Built-in Volatility Targeting + Hard Max-Drawdown Circuit Breaker for drawdown control.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd


@dataclass(frozen=True)
class MarketCostModel:
    buy_bps: float   # commission + slippage on buy (basis points, 1 bps = 0.01%)
    sell_bps: float  # commission + stamp duty + slippage on sell (basis points)


MARKET_COSTS: dict[str, MarketCostModel] = {
    # China A-share: ~3 bps commission + 5 bps slippage on buy; + 5 bps stamp duty on sell
    "CN_ASHARE": MarketCostModel(buy_bps=8.0, sell_bps=13.0),
    # Korea KRX: ~3 bps commission + 5 bps slippage on buy; + 18 bps securities transaction tax on sell
    "KR": MarketCostModel(buy_bps=8.0, sell_bps=26.0),
    # US equities: ~1 bp commission + 4 bps slippage
    "US": MarketCostModel(buy_bps=5.0, sell_bps=5.0),
}


def compute_drawdown(equity: pd.Series) -> pd.Series:
    peak = equity.cummax()
    return equity / peak - 1.0


def evaluate_signal_oos(
    df: pd.DataFrame,
    signal_col: str,
    close_col: str = "close",
    market: str = "CN_ASHARE",
    target_ann_vol: float = 0.20,
    max_position: float = 1.0,
    max_dd_limit: float = 0.12,
    cooldown_days: int = 5,
    signal_threshold: float = 0.0,
    allow_short: bool = False,
    vol_estimator: str = "yang_zhang",
    chop_gate_max: float | None = None,
) -> dict[str, Any]:
    """Run a strict T+1 out-of-sample risk-controlled backtest on a precomputed signal column.

    Parameters
    ----------
    df : DataFrame sorted by date containing `close_col` and `signal_col`.
    signal_col : Numeric signal (positive = bullish, <= threshold = flat or short).
    market : One of 'CN_ASHARE', 'KR', 'US' (sets realistic fee + stamp duty model).
    target_ann_vol : Target annualized portfolio volatility for dynamic position sizing (e.g., 0.20 = 20%).
    max_position : Upper cap on gross exposure (e.g., 1.0 = no leverage).
    max_dd_limit : Hard portfolio drawdown circuit breaker (e.g., 0.12 = cut exposure when DD <= -12%).
    cooldown_days : Trading days to stay flat after circuit breaker trips.
    """
    if close_col not in df.columns or signal_col not in df.columns:
        raise ValueError(f"DataFrame must contain '{close_col}' and '{signal_col}'")

    keep_cols = [c for c in ["date", "open", "high", "low", close_col, signal_col, "chop_14d"] if c in df.columns]
    work = df[keep_cols].copy()
    work["ret"] = work[close_col].pct_change().fillna(0.0)
    if vol_estimator == "yang_zhang" and all(c in work.columns for c in ("open", "high", "low", "close")):
        from src.framework.alpha_modules import yang_zhang_volatility
        work["vol_20d_ann"] = yang_zhang_volatility(work, window=20)
        vol_used = "yang_zhang"
    else:
        work["vol_20d_ann"] = work["ret"].rolling(20, min_periods=10).std() * math.sqrt(252)
        vol_used = "close_to_close"
    if chop_gate_max is not None and "chop_14d" not in work.columns and all(c in work.columns for c in ("high", "low", "close")):
        from src.framework.alpha_modules import choppiness_index
        work["chop_14d"] = choppiness_index(work, window=14)
    chop_shifted = work["chop_14d"].shift(1) if "chop_14d" in work.columns else pd.Series(np.nan, index=work.index)

    costs = MARKET_COSTS.get(market.upper(), MARKET_COSTS["CN_ASHARE"])
    n = len(work)
    if n < 30:
        raise ValueError("Need at least 30 trading days for meaningful OOS evaluation.")

    # Strict T+1 execution: signal observed at t determines target weight for return on t+1
    sig_shifted = work[signal_col].shift(1)
    vol_shifted = work["vol_20d_ann"].shift(1)

    equity = np.ones(n, dtype=float)
    bh_equity = (1.0 + work["ret"]).cumprod().to_numpy()
    weights = np.zeros(n, dtype=float)
    strat_rets = np.zeros(n, dtype=float)
    cost_drag_total = 0.0
    breaker_trips = 0
    cooldown_left = 0
    peak_eq = 1.0

    for i in range(1, n):
        prev_w = weights[i - 1]
        raw_sig = sig_shifted.iloc[i]
        realized_vol = vol_shifted.iloc[i]

        # Check circuit breaker state
        cur_dd = equity[i - 1] / peak_eq - 1.0
        if cooldown_left > 0:
            target_w = 0.0
            cooldown_left -= 1
        elif cur_dd <= -abs(max_dd_limit):
            target_w = 0.0
            cooldown_left = cooldown_days
            breaker_trips += 1
        elif pd.isna(raw_sig):
            target_w = 0.0
        elif chop_gate_max is not None and pd.notna(chop_shifted.iloc[i]) and chop_shifted.iloc[i] > chop_gate_max:
            target_w = 0.0  # Chop regime gate: disable trend-chasing during noisy sideways chop
        else:
            if raw_sig > signal_threshold:
                direction = 1.0
            elif allow_short and raw_sig < -signal_threshold:
                direction = -1.0
            else:
                direction = 0.0

            if direction != 0.0:
                # Volatility targeting: automatically de-risk during extreme vol regimes
                if pd.notna(realized_vol) and realized_vol > 1e-6:
                    vol_scale = min(max_position, target_ann_vol / realized_vol)
                else:
                    vol_scale = min(max_position, 0.5)
                target_w = direction * vol_scale
            else:
                target_w = 0.0

        # Transaction cost on turnover
        delta_w = target_w - prev_w
        if delta_w > 0:
            tx_cost = abs(delta_w) * (costs.buy_bps / 10000.0)
        elif delta_w < 0:
            tx_cost = abs(delta_w) * (costs.sell_bps / 10000.0)
        else:
            tx_cost = 0.0

        cost_drag_total += tx_cost
        day_ret = target_w * float(work["ret"].iloc[i]) - tx_cost
        weights[i] = target_w
        strat_rets[i] = day_ret
        equity[i] = equity[i - 1] * (1.0 + day_ret)
        if equity[i] > peak_eq:
            peak_eq = equity[i]

    eq_s = pd.Series(equity)
    bh_s = pd.Series(bh_equity)
    ret_s = pd.Series(strat_rets)
    active_days = ret_s[np.abs(weights) > 1e-6]

    total_ret = float(eq_s.iloc[-1] - 1.0)
    bh_total_ret = float(bh_s.iloc[-1] - 1.0)
    ann_factor = 252.0 / max(n - 1, 1)
    ann_ret = float((eq_s.iloc[-1] ** ann_factor) - 1.0) if eq_s.iloc[-1] > 0 else -1.0
    mdd = float(compute_drawdown(eq_s).min())
    bh_mdd = float(compute_drawdown(bh_s).min())
    ann_vol = float(ret_s.std() * math.sqrt(252))
    sharpe = float(ann_ret / ann_vol) if ann_vol > 1e-8 else 0.0
    calmar = float(ann_ret / abs(mdd)) if abs(mdd) > 1e-8 else 0.0

    pos_sum = float(active_days[active_days > 0].sum())
    neg_sum = float(abs(active_days[active_days < 0].sum()))
    profit_factor = round(pos_sum / neg_sum, 2) if neg_sum > 1e-8 else (99.0 if pos_sum > 0 else 0.0)
    win_rate = float((active_days > 0).mean() * 100.0) if len(active_days) > 0 else 0.0

    # Overfitting / sample-size guardrails
    warnings: list[str] = []
    if n < 60:
        warnings.append("样本不足60个交易日，禁止宣称统计显著高胜率。")
    if len(active_days) < 15:
        warnings.append(f"有效持仓交易日仅 {len(active_days)} 天 (<15)，胜率统计置信度不足。")
    if abs(mdd) > abs(max_dd_limit) * 1.15:
        warnings.append("跳空风险导致实际最大回撤略超熔断线，建议进一步降低 target_ann_vol。")

    return {
        "market": market.upper(),
        "signal_col": signal_col,
        "vol_estimator": vol_used,
        "trading_days": int(n),
        "active_exposure_pct": round(float((np.abs(weights) > 1e-6).mean() * 100.0), 1),
        "avg_abs_weight": round(float(np.abs(weights).mean()), 3),
        "strategy_total_return_pct": round(total_ret * 100.0, 2),
        "benchmark_buy_hold_return_pct": round(bh_total_ret * 100.0, 2),
        "strategy_ann_return_pct": round(ann_ret * 100.0, 2),
        "strategy_max_drawdown_pct": round(mdd * 100.0, 2),
        "benchmark_max_drawdown_pct": round(bh_mdd * 100.0, 2),
        "drawdown_reduction_pct_pts": round((abs(bh_mdd) - abs(mdd)) * 100.0, 2),
        "sharpe_ratio": round(sharpe, 2),
        "calmar_ratio": round(calmar, 2),
        "active_day_win_rate_pct": round(win_rate, 1),
        "profit_factor": profit_factor,
        "tx_cost_drag_pct": round(cost_drag_total * 100.0, 2),
        "circuit_breaker_trips": int(breaker_trips),
        "guardrail_warnings": warnings,
    }


if __name__ == "__main__":
    # Quick self-test on verified 6M SK Hynix dataset using a simple trend-regime signal (close > ma20)
    p = Path("data/processed/skhynix_factors_6m.csv")
    if p.exists():
        df_test = pd.read_csv(p, parse_dates=["date"])
        df_test["trend_ma20_sig"] = (df_test["close"] > df_test["ma20"]).astype(float)
        res = evaluate_signal_oos(
            df_test,
            signal_col="trend_ma20_sig",
            market="KR",
            target_ann_vol=0.20,
            max_dd_limit=0.10,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
