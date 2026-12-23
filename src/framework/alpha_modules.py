"""Lightweight, battle-tested open-source GitHub quantitative factor & regime modules.

Pure pandas/numpy (zero framework bloat), adapted from verified GitHub repos:
1. WorldQuant Alpha101 (yli188/WorldQuant_alpha101_code, popbo/alphas): Alpha#6, #12, #101.
2. Microsoft Qlib Alpha158 (microsoft/qlib): KUP, KLOW, CORD20, WVMA20, RSV20.
3. Volatility Trading (jasonstrimpel/volatility-trading): Yang-Zhang range volatility (captures overnight gaps).
4. Microstructure & Regime (bukosabino/ta, hugo2046/QuantsPlaybook, pandas-ta): CMF20, Amihud20, KER14, CHOP14.
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd


def yang_zhang_volatility(df: pd.DataFrame, window: int = 20) -> pd.Series:
    """Annualized Yang-Zhang OHLC range volatility (explicitly prices overnight gap risk)."""
    o, h, l, c = df["open"], df["high"], df["low"], df["close"]
    prev_c = c.shift(1)
    log_ho = np.log((h / o).replace(0, np.nan))
    log_lo = np.log((l / o).replace(0, np.nan))
    log_co = np.log((c / o).replace(0, np.nan))
    log_oc = np.log((o / prev_c).replace(0, np.nan))
    log_hc = np.log((h / c).replace(0, np.nan))
    log_lc = np.log((l / c).replace(0, np.nan))

    rs = (log_ho * log_hc + log_lo * log_lc).rolling(window, min_periods=max(5, window // 2)).mean()
    open_var = log_oc.rolling(window, min_periods=max(5, window // 2)).var()
    close_var = log_co.rolling(window, min_periods=max(5, window // 2)).var()

    k = 0.34 / (1.34 + (window + 1.0) / max(window - 1.0, 1.0))
    yz_var = (open_var + k * close_var + (1.0 - k) * rs).clip(lower=0.0)
    return np.sqrt(yz_var) * math.sqrt(252.0)


def kaufman_efficiency_ratio(close: pd.Series, window: int = 14) -> pd.Series:
    """KER in [0, 1]: high = clean directional trend, low (<0.25) = noisy chop."""
    direction = (close - close.shift(window)).abs()
    volatility = close.diff().abs().rolling(window, min_periods=window).sum()
    return direction / volatility.replace(0, np.nan)


def choppiness_index(df: pd.DataFrame, window: int = 14) -> pd.Series:
    """CHOP in [0, 100]: >61.8 = choppy sideways (disable trend-chasing), <38.2 = strong trend."""
    prev_c = df["close"].shift(1)
    tr = pd.concat(
        [(df["high"] - df["low"]).abs(), (df["high"] - prev_c).abs(), (df["low"] - prev_c).abs()],
        axis=1,
    ).max(axis=1)
    tr_sum = tr.rolling(window, min_periods=window).sum()
    hh = df["high"].rolling(window, min_periods=window).max()
    ll = df["low"].rolling(window, min_periods=window).min()
    ratio = tr_sum / (hh - ll).replace(0, np.nan)
    return 100.0 * np.log10(ratio.clip(lower=1e-9)) / math.log10(window)


def add_github_alpha_modules(df: pd.DataFrame) -> pd.DataFrame:
    """Append OOS-resilient GitHub quant factor & microstructure columns to an OHLCV DataFrame."""
    out = df.copy()
    o, h, l, c, v = out["open"], out["high"], out["low"], out["close"], out["volume"]
    ret = c.pct_change()

    # 1. WorldQuant Alpha101 (OOS-resilient subset)
    out["wq_alpha006"] = -1.0 * o.rolling(10, min_periods=6).corr(v)
    out["wq_alpha012"] = np.sign(v.diff(1)) * (-1.0 * c.diff(1) / c.shift(1).replace(0, np.nan))
    out["wq_alpha101"] = (c - o) / ((h - l) + 1e-6 * c)

    # 2. Microsoft Qlib Alpha158 core factors
    out["qlib_kup"] = (h - np.maximum(o, c)) / o.replace(0, np.nan)
    out["qlib_klow"] = (np.minimum(o, c) - l) / o.replace(0, np.nan)
    vol_chg = np.log((v / v.shift(1).replace(0, np.nan)).clip(lower=1e-6))
    out["qlib_cord20"] = (c / c.shift(1)).rolling(20, min_periods=10).corr(vol_chg)
    hh20 = h.rolling(20, min_periods=10).max()
    ll20 = l.rolling(20, min_periods=10).min()
    out["qlib_rsv20"] = (c - ll20) / (hh20 - ll20).replace(0, np.nan)
    abs_rv = ret.abs() * v
    out["qlib_wvma20"] = abs_rv.rolling(20, min_periods=10).std() / (
        abs_rv.rolling(20, min_periods=10).mean() + 1e-12
    )

    # 3. Microstructure, Liquidity & Range Volatility
    mfm = ((c - l) - (h - c)) / (h - l).replace(0, np.nan)
    out["cmf_20d"] = (mfm * v).rolling(20, min_periods=10).sum() / v.rolling(20, min_periods=10).sum().replace(0, np.nan)
    dollar_vol = out["amount"] if "amount" in out.columns else (c * v)
    out["amihud_20d"] = (ret.abs() / (dollar_vol + 1e-8)).rolling(20, min_periods=10).mean() * 1e9
    out["vol_yz_20d_ann"] = yang_zhang_volatility(out, window=20)
    out["ker_14d"] = kaufman_efficiency_ratio(c, window=14)
    out["chop_14d"] = choppiness_index(out, window=14)

    return out
