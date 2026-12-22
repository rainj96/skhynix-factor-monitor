"""Quantitative factor computation, empirical event study, and conservative regime scoring for SK Hynix (000660)."""

from __future__ import annotations

import json
import math
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd


def spearman_ic(x: pd.Series, y: pd.Series) -> tuple[float, float]:
    """Pure-pandas Spearman Rank IC and two-sided normal-approx p-value (zero scipy overhead)."""
    n = len(x)
    if n < 15:
        return (np.nan, np.nan)
    rho = float(x.rank().corr(y.rank()))
    if np.isnan(rho):
        return (np.nan, np.nan)
    if abs(rho) >= 0.999999:
        return (rho, 0.0)
    t_stat = abs(rho) * math.sqrt((n - 2) / max(1e-12, 1.0 - rho * rho))
    # Two-sided normal tail approximation (accurate for n >= 30)
    p_val = math.erfc(t_stat / math.sqrt(2.0))
    return (rho, p_val)


def compute_rsi(series: pd.Series, window: int = 14) -> pd.Series:
    delta = series.diff()
    gain = delta.clip(lower=0.0)
    loss = (-delta).clip(lower=0.0)
    avg_gain = gain.ewm(alpha=1 / window, min_periods=window, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1 / window, min_periods=window, adjust=False).mean()
    rs = avg_gain / avg_loss.replace(0, np.nan)
    return 100.0 - (100.0 / (1.0 + rs))


def compute_atr(df: pd.DataFrame, window: int = 14) -> pd.Series:
    prev_close = df["close"].shift(1)
    tr = pd.concat(
        [
            (df["high"] - df["low"]).abs(),
            (df["high"] - prev_close).abs(),
            (df["low"] - prev_close).abs(),
        ],
        axis=1,
    ).max(axis=1)
    return tr.rolling(window).mean()


def compute_consecutive_streak(series: pd.Series) -> pd.Series:
    streaks = []
    cur = 0
    for val in series:
        if pd.isna(val) or val == 0:
            cur = 0
        elif val > 0:
            cur = cur + 1 if cur > 0 else 1
        else:
            cur = cur - 1 if cur < 0 else -1
        streaks.append(cur)
    return pd.Series(streaks, index=series.index, dtype="float64")


def _safe_float(val: Any, ndigits: int = 4) -> float | None:
    if val is None or (isinstance(val, float) and (np.isnan(val) or np.isinf(val))):
        return None
    try:
        f = float(val)
        if np.isnan(f) or np.isinf(f):
            return None
        return round(f, ndigits)
    except Exception:
        return None


def _rolling_z(s: pd.Series, window: int = 60, min_periods: int = 20) -> pd.Series:
    mu = s.rolling(window, min_periods=min_periods).mean()
    sd = s.rolling(window, min_periods=min_periods).std()
    return (s - mu) / sd.replace(0, np.nan)


def build_factor_dataset(raw_dir: Path, out_dir: Path) -> dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)

    # Load primary OHLCV (prefer Naver for exact KRX KRW close/volume, fallback to yfinance)
    naver_path = raw_dir / "skhynix_ohlcv_naver.csv"
    yf_path = raw_dir / "skhynix_ohlcv_yf.csv"
    if naver_path.exists() and naver_path.stat().st_size > 10:
        df = pd.read_csv(naver_path, parse_dates=["date"])
        price_source = "Naver Finance (KRX 000660)"
    elif yf_path.exists():
        df = pd.read_csv(yf_path, parse_dates=["date"]).rename(
            columns={
                "yf_open": "open",
                "yf_high": "high",
                "yf_low": "low",
                "yf_close": "close",
                "yf_volume": "volume",
            }
        )
        price_source = "Yahoo Finance (000660.KS)"
    else:
        raise FileNotFoundError("Neither Naver nor Yahoo Finance OHLCV file exists in data/raw/")

    df = df.sort_values("date").drop_duplicates("date").reset_index(drop=True)

    # Merge Investor Flows
    flows_path = raw_dir / "skhynix_investor_flows.csv"
    has_flows = False
    if flows_path.exists() and flows_path.stat().st_size > 10:
        flows = pd.read_csv(flows_path, parse_dates=["date"])
        keep_cols = [
            c
            for c in [
                "date",
                "inst_net_vol",
                "foreign_net_vol",
                "retail_net_vol",
                "other_corp_net_vol",
                "foreign_hold_pct",
            ]
            if c in flows.columns
        ]
        df = pd.merge(df, flows[keep_cols], on="date", how="left")
        has_flows = bool(df["foreign_net_vol"].notna().sum() >= 20)

    # Merge Cross-Asset Peers
    peers_path = raw_dir / "peers_close.csv"
    peer_cols: list[str] = []
    if peers_path.exists() and peers_path.stat().st_size > 10:
        peers = pd.read_csv(peers_path, parse_dates=["date"]).sort_values("date")
        # Forward-fill US markets onto KRX dates (since US closes before next KRX open; align lag-safe)
        peers_ff = peers.set_index("date").sort_index().ffill().reset_index()
        peer_cols = [c for c in peers_ff.columns if c not in ("date", "SKHynix")]
        df = pd.merge_asof(
            df.sort_values("date"),
            peers_ff[["date"] + peer_cols].sort_values("date"),
            on="date",
            direction="backward",
        )

    # === 1. Price, Trend & Volatility Factors ===
    df["ret_1d"] = df["close"].pct_change()
    df["ret_5d"] = df["close"].pct_change(5)
    df["ret_20d"] = df["close"].pct_change(20)
    df["ret_60d"] = df["close"].pct_change(60)
    df["fwd_ret_1d"] = df["close"].shift(-1) / df["close"] - 1.0
    df["fwd_ret_5d"] = df["close"].shift(-5) / df["close"] - 1.0
    df["fwd_ret_10d"] = df["close"].shift(-10) / df["close"] - 1.0

    df["ma5"] = df["close"].rolling(5).mean()
    df["ma20"] = df["close"].rolling(20).mean()
    df["ma60"] = df["close"].rolling(60).mean()
    df["ma120"] = df["close"].rolling(120).mean()
    df["dist_ma20_pct"] = (df["close"] / df["ma20"] - 1.0) * 100.0
    df["dist_ma60_pct"] = (df["close"] / df["ma60"] - 1.0) * 100.0
    df["rsi_14"] = compute_rsi(df["close"], 14)
    df["atr_14"] = compute_atr(df, 14)
    df["atr_14_pct"] = (df["atr_14"] / df["close"]) * 100.0
    df["realized_vol_20d_ann"] = df["ret_1d"].rolling(20).std() * np.sqrt(252) * 100.0

    # === 2. Volume Surge & Turnover Factors (放量因子) ===
    df["vol_ma20"] = df["volume"].rolling(20).mean()
    df["vol_ratio_20d"] = df["volume"] / df["vol_ma20"].replace(0, np.nan)
    df["vol_z20"] = _rolling_z(df["volume"], window=20, min_periods=10)
    df["turnover_krw_t"] = (df["close"] * df["volume"]) / 1e12  # Trillion KRW
    df["signed_vol_pressure"] = np.sign(df["ret_1d"].fillna(0)) * df["vol_ratio_20d"].fillna(0)
    df["is_volume_surge"] = df["vol_ratio_20d"] >= 1.5
    df["surge_type"] = np.where(
        ~df["is_volume_surge"],
        "Normal",
        np.where(df["ret_1d"] >= 0, "Up-Volume Surge", "Down-Volume Surge"),
    )

    # === 3. Investor Flow Factors (外资/机构/散户/其他法人公司回购 四方资金博弈) ===
    if has_flows:
        df["foreign_net_krw_b"] = (df["foreign_net_vol"] * df["close"]) / 1e9  # Billion KRW
        df["inst_net_krw_b"] = (df["inst_net_vol"] * df["close"]) / 1e9
        df["retail_net_krw_b"] = (df["retail_net_vol"] * df["close"]) / 1e9 if "retail_net_vol" in df.columns else np.nan
        df["other_corp_net_krw_b"] = (df["other_corp_net_vol"] * df["close"]) / 1e9 if "other_corp_net_vol" in df.columns else np.nan
        df["foreign_cum_5d_t"] = df["foreign_net_krw_b"].rolling(5).sum() / 1000.0  # Trillion KRW
        df["foreign_cum_20d_t"] = df["foreign_net_krw_b"].rolling(20).sum() / 1000.0
        df["inst_cum_5d_t"] = df["inst_net_krw_b"].rolling(5).sum() / 1000.0
        df["inst_cum_20d_t"] = df["inst_net_krw_b"].rolling(20).sum() / 1000.0
        df["other_corp_cum_5d_t"] = df["other_corp_net_krw_b"].rolling(5).sum() / 1000.0
        df["foreign_streak"] = compute_consecutive_streak(df["foreign_net_vol"])
        df["inst_streak"] = compute_consecutive_streak(df["inst_net_vol"])
        df["foreign_hold_chg_20d"] = df["foreign_hold_pct"].diff(20)
        df["foreign_flow_pct_vol"] = (df["foreign_net_vol"] / df["volume"].replace(0, np.nan)) * 100.0
    else:
        for col in [
            "foreign_net_krw_b",
            "inst_net_krw_b",
            "retail_net_krw_b",
            "other_corp_net_krw_b",
            "foreign_cum_5d_t",
            "foreign_cum_20d_t",
            "inst_cum_5d_t",
            "inst_cum_20d_t",
            "other_corp_cum_5d_t",
            "foreign_streak",
            "inst_streak",
            "foreign_hold_chg_20d",
            "foreign_flow_pct_vol",
        ]:
            df[col] = np.nan

    # Buyback regime flag (verified 1st tranche: 2026-08-20..2026-10-21; 2nd tranche: 2026-10-29..2026-12-18)
    df["buyback_regime"] = (
        ((df["date"] >= "2026-08-20") & (df["date"] <= "2026-10-21"))
        | ((df["date"] >= "2026-10-29") & (df["date"] <= "2026-12-18"))
    ).astype(int)

    # === 4. Cross-Asset & SKHY ADR Spread Factors ===
    for p in ["KOSPI", "SOX", "NVDA", "MU", "Samsung", "USDKRW", "SKHY_ADR"]:
        if p in df.columns:
            df[f"{p}_ret_1d"] = df[p].pct_change()
            df[f"{p}_ret_20d"] = df[p].pct_change(20)
            df[f"corr20_{p}"] = df["ret_1d"].rolling(20).corr(df[f"{p}_ret_1d"])

    if "SKHY_ADR" in df.columns and "USDKRW" in df.columns:
        # Verified IPO ratio: 1 SKHY ADS = 1/10 KRX common share -> KRX equivalent = SKHY_ADR * 10 * USDKRW
        df["adr_krw_equiv"] = df["SKHY_ADR"] * 10.0 * df["USDKRW"]
        df["adr_premium_pct"] = (df["adr_krw_equiv"] / df["close"] - 1.0) * 100.0
    else:
        df["adr_krw_equiv"] = np.nan
        df["adr_premium_pct"] = np.nan

    if "Samsung" in df.columns:
        df["rel_vs_samsung"] = df["close"] / df["Samsung"]
        df["rel_vs_samsung_norm"] = df["rel_vs_samsung"] / df["rel_vs_samsung"].iloc[max(0, len(df) - 126)] * 100.0
    if "KOSPI" in df.columns:
        df["rel_vs_kospi"] = df["close"] / df["KOSPI"]
        df["rel_vs_kospi_norm"] = df["rel_vs_kospi"] / df["rel_vs_kospi"].iloc[max(0, len(df) - 126)] * 100.0

    # === Restrict 6-Month Evaluation Window ===
    latest_date = df["date"].max()
    six_m_start = latest_date - pd.DateOffset(months=6)
    df["in_6m_window"] = df["date"] >= six_m_start
    df6 = df[df["in_6m_window"]].copy().reset_index(drop=True)

    # Compute 6M peak & drawdown within 6M window
    df6["cum_high_6m"] = df6["high"].cummax()
    df6["drawdown_from_6m_high_pct"] = (df6["close"] / df6["cum_high_6m"] - 1.0) * 100.0
    if has_flows:
        df6["foreign_cum_6m_t"] = df6["foreign_net_krw_b"].fillna(0).cumsum() / 1000.0
        df6["inst_cum_6m_t"] = df6["inst_net_krw_b"].fillna(0).cumsum() / 1000.0
        df6["retail_cum_6m_t"] = df6["retail_net_krw_b"].fillna(0).cumsum() / 1000.0
        df6["other_corp_cum_6m_t"] = df6["other_corp_net_krw_b"].fillna(0).cumsum() / 1000.0

    # === 5. Empirical Factor IC Analysis (6M Window, Spearman Rank IC vs 5D & 10D Forward Return) ===
    candidate_factors = [
        ("ret_5d", "短期动量 (5日收益率)", "价量趋势"),
        ("ret_20d", "中期动量 (20日收益率)", "价量趋势"),
        ("dist_ma20_pct", "20日均线乖离率 (%)", "价量趋势"),
        ("rsi_14", "RSI(14) 相对强弱", "价量趋势"),
        ("vol_ratio_20d", "放量倍数 (成交量/20日均量)", "放量异动"),
        ("signed_vol_pressure", "带方向放量强度 (符号×放量倍数)", "放量异动"),
        ("realized_vol_20d_ann", "20日年化波动率 (%)", "风险波动"),
        ("foreign_cum_5d_t", "外资5日累计净买入 (万亿韩元)", "资金流向"),
        ("foreign_cum_20d_t", "外资20日累计净买入 (万亿韩元)", "资金流向"),
        ("inst_cum_5d_t", "机构5日累计净买入 (万亿韩元)", "资金流向"),
        ("foreign_hold_chg_20d", "外资持股比例20日变化 (pct)", "资金流向"),
        ("other_corp_cum_5d_t", "其他法人(含公司回购)5日净买入 (万亿)", "公司行为/资金"),
        ("buyback_regime", "公司回购护盘区间 (1=进行中, 0=真空期)", "公司行为/资金"),
        ("adr_premium_pct", "纳斯达克SKHY ADR对KRX溢价率 (%)", "跨市场套利"),
        ("SOX_ret_20d", "费城半导体指数(SOX) 20日涨跌", "全球半导体联动"),
        ("NVDA_ret_20d", "英伟达(NVDA) 20日涨跌", "核心客户联动"),
        ("MU_ret_20d", "美光(MU) 20日涨跌", "同业存储联动"),
        ("USDKRW_ret_20d", "美元/韩元 20日涨跌", "汇率宏观"),
    ]

    ic_rows = []
    for col, label, group in candidate_factors:
        if col not in df6.columns:
            continue
        sub5 = df6[[col, "fwd_ret_5d"]].dropna()
        sub10 = df6[[col, "fwd_ret_10d"]].dropna()
        ic5, p5 = spearman_ic(sub5[col], sub5["fwd_ret_5d"])
        ic10, p10 = spearman_ic(sub10[col], sub10["fwd_ret_10d"])
        latest_val = df6[col].dropna().iloc[-1] if df6[col].notna().any() else np.nan
        ic_rows.append(
            {
                "factor": col,
                "label": label,
                "group": group,
                "n_5d": int(len(sub5)),
                "ic_5d": _safe_float(ic5, 3),
                "p_5d": _safe_float(p5, 4),
                "n_10d": int(len(sub10)),
                "ic_10d": _safe_float(ic10, 3),
                "p_10d": _safe_float(p10, 4),
                "latest_value": _safe_float(latest_val, 3),
            }
        )
    ic_df = pd.DataFrame(ic_rows)

    # === 6. Empirical Volume Surge & Buyback Regime Statistics ===
    surge_stats = {}
    for stype in ["Up-Volume Surge", "Down-Volume Surge", "Normal"]:
        sub = df6[df6["surge_type"] == stype]
        surge_stats[stype] = {
            "count": int(len(sub)),
            "avg_t0_ret_pct": _safe_float(sub["ret_1d"].mean() * 100, 2),
            "avg_fwd_1d_pct": _safe_float(sub["fwd_ret_1d"].mean() * 100, 2),
            "avg_fwd_5d_pct": _safe_float(sub["fwd_ret_5d"].mean() * 100, 2),
            "avg_fwd_10d_pct": _safe_float(sub["fwd_ret_10d"].mean() * 100, 2),
            "win_rate_5d_pct": _safe_float((sub["fwd_ret_5d"].dropna() > 0).mean() * 100, 1)
            if sub["fwd_ret_5d"].notna().any()
            else None,
        }

    buyback_stats = {}
    for flag, name in [(1, "Buyback Active (回购护盘期)"), (0, "No Active Buyback (无回购/真空期)")]:
        sub = df6[df6["buyback_regime"] == flag]
        buyback_stats[name] = {
            "days": int(len(sub)),
            "avg_daily_ret_pct": _safe_float(sub["ret_1d"].mean() * 100, 2),
            "cum_ret_pct": _safe_float(((1 + sub["ret_1d"].fillna(0)).prod() - 1) * 100, 2),
            "avg_foreign_daily_krw_b": _safe_float(sub["foreign_net_krw_b"].mean(), 1),
            "avg_vol_ratio": _safe_float(sub["vol_ratio_20d"].mean(), 2),
        }

    # === 7. Empirical Event Study on Verified 6-Month Ledger ===
    events_path = Path("data/events_ledger.json")
    event_study: list[dict[str, Any]] = []
    if events_path.exists():
        events = json.loads(events_path.read_text(encoding="utf-8"))
        dates_idx = df["date"].reset_index(drop=True)
        for ev in events:
            ev_dt = pd.to_datetime(ev["date"])
            # Match nearest trading day on or after event date
            matches = dates_idx[dates_idx >= ev_dt]
            if matches.empty:
                continue
            pos = int(matches.index[0])
            row = df.iloc[pos]
            r0 = row["ret_1d"] * 100 if pd.notna(row["ret_1d"]) else None
            r3 = (df.iloc[pos + 3]["close"] / row["close"] - 1) * 100 if pos + 3 < len(df) else None
            r5 = (df.iloc[pos + 5]["close"] / row["close"] - 1) * 100 if pos + 5 < len(df) else None
            event_study.append(
                {
                    **ev,
                    "trading_date": str(row["date"].date()),
                    "close_krw": _safe_float(row["close"], 0),
                    "t0_ret_pct": _safe_float(r0, 2),
                    "t_plus_3d_pct": _safe_float(r3, 2),
                    "t_plus_5d_pct": _safe_float(r5, 2),
                    "vol_ratio_20d": _safe_float(row["vol_ratio_20d"], 2),
                    "foreign_net_krw_b": _safe_float(row.get("foreign_net_krw_b"), 1),
                }
            )

    # === 8. News Tone Aggregation ===
    news_path = raw_dir / "skhynix_news.json"
    news_items = json.loads(news_path.read_text(encoding="utf-8")) if news_path.exists() else []
    news_summary: dict[str, Any] = {
        "total": len(news_items),
        "positive": sum(1 for x in news_items if x.get("tone") == "Positive"),
        "negative": sum(1 for x in news_items if x.get("tone") == "Negative"),
        "mixed": sum(1 for x in news_items if x.get("tone") == "Mixed"),
        "neutral": sum(1 for x in news_items if x.get("tone") == "Neutral"),
        "by_category": {},
    }
    for cat in sorted({x.get("category", "General") for x in news_items}):
        sub_n = [x for x in news_items if x.get("category") == cat]
        news_summary["by_category"][cat] = {
            "total": len(sub_n),
            "positive": sum(1 for x in sub_n if x.get("tone") == "Positive"),
            "negative": sum(1 for x in sub_n if x.get("tone") == "Negative"),
        }
    news_tone_balance = (
        (news_summary["positive"] - news_summary["negative"]) / max(news_summary["positive"] + news_summary["negative"], 1)
    )
    news_summary["tone_balance"] = round(news_tone_balance, 3)

    # === 9. Conservative Tactical Score (-100 to +100) & Risk Envelope ===
    last = df6.iloc[-1]

    # Pillar 1: Trend & Price Structure (-20 to +20)
    p_trend = 0.0
    if pd.notna(last["ma20"]):
        p_trend += 8.0 if last["close"] > last["ma20"] else -8.0
    if pd.notna(last["ma60"]):
        p_trend += 8.0 if last["close"] > last["ma60"] else -8.0
    if pd.notna(last["rsi_14"]):
        # Conservative: oversold (<35) reduces downside momentum penalty slightly, overbought (>70) caps upside
        if last["rsi_14"] < 35:
            p_trend += 2.0
        elif last["rsi_14"] > 70:
            p_trend -= 4.0
        elif last["rsi_14"] < 45:
            p_trend -= 4.0

    # Pillar 2: Volume & Volatility (-20 to +20)
    p_vol = 0.0
    recent5_down_surges = int((df6.tail(10)["surge_type"] == "Down-Volume Surge").sum())
    recent5_up_surges = int((df6.tail(10)["surge_type"] == "Up-Volume Surge").sum())
    p_vol += (recent5_up_surges - recent5_down_surges) * 5.0
    if pd.notna(last["realized_vol_20d_ann"]) and last["realized_vol_20d_ann"] > 55:
        p_vol -= 6.0  # high realized volatility penalizes conservative score
    p_vol = float(np.clip(p_vol, -20.0, 20.0))

    # Pillar 3: Investor Flows & Buyback Floor (-25 to +25) — highest tactical weight based on 6M empirical evidence
    p_flow = 0.0
    if has_flows:
        if pd.notna(last["foreign_cum_5d_t"]):
            p_flow += float(np.clip(last["foreign_cum_5d_t"] * 6.0, -12.0, 12.0))
        if pd.notna(last["foreign_streak"]) and last["foreign_streak"] <= -5:
            p_flow -= 6.0
        elif pd.notna(last["foreign_streak"]) and last["foreign_streak"] >= 5:
            p_flow += 6.0
        if pd.notna(last["inst_cum_5d_t"]):
            p_flow += float(np.clip(last["inst_cum_5d_t"] * 4.0, -5.0, 5.0))
    if last["buyback_regime"] == 0:
        p_flow -= 5.0  # Post-buyback supply/demand vacuum risk
    else:
        p_flow += 5.0
    p_flow = float(np.clip(p_flow, -25.0, 25.0))

    # Pillar 4: Cross-Asset Semi & ADR Spread (-15 to +15)
    p_cross = 0.0
    if "SOX_ret_20d" in df6.columns and pd.notna(last.get("SOX_ret_20d")):
        p_cross += float(np.clip(last["SOX_ret_20d"] * 60.0, -8.0, 8.0))
    if "NVDA_ret_20d" in df6.columns and pd.notna(last.get("NVDA_ret_20d")):
        p_cross += float(np.clip(last["NVDA_ret_20d"] * 40.0, -5.0, 5.0))
    if pd.notna(last.get("adr_premium_pct")) and last["adr_premium_pct"] > 25.0:
        # High ADR premium signals persistent KRX discount / arbitrage overhang
        p_cross -= 3.0
    p_cross = float(np.clip(p_cross, -15.0, 15.0))

    # Pillar 5: News & Policy Overhang (-20 to +20)
    p_news = float(np.clip(news_tone_balance * 12.0, -12.0, 12.0))
    policy_neg = news_summary["by_category"].get("Policy/Geopolitics", {}).get("negative", 0)
    policy_pos = news_summary["by_category"].get("Policy/Geopolitics", {}).get("positive", 0)
    if policy_neg > policy_pos:
        p_news -= min(8.0, (policy_neg - policy_pos) * 2.5)
    p_news = float(np.clip(p_news, -20.0, 20.0))

    composite_score = round(p_trend + p_vol + p_flow + p_cross + p_news, 1)
    if composite_score <= -25:
        regime_label = "防御偏空 / 左侧筑底观察 (Defensive Bearish)"
    elif composite_score <= -5:
        regime_label = "偏弱震荡 / 保守观望 (Cautious Weak Consolidation)"
    elif composite_score < 20:
        regime_label = "中性震荡 / 等待资金拐点 (Neutral Range-Bound)"
    else:
        regime_label = "偏强修复 / 顺势跟踪 (Constructive Recovery)"

    # Volatility-anchored conservative 20-trading-day (1M) & 60-trading-day (3M) envelopes
    latest_close = float(last["close"])
    daily_vol = float(df6["ret_1d"].tail(20).std()) if df6["ret_1d"].tail(20).notna().sum() >= 10 else 0.035
    h2_low = float(df6["low"].min())
    h2_high = float(df6["high"].max())

    # Conservative drift bias: never extrapolate high positive drift; penalize downward regime
    drift_1m = min(0.02, max(-0.08, composite_score / 1000.0))
    sigma_1m = daily_vol * np.sqrt(20)
    sigma_3m = daily_vol * np.sqrt(60)

    # Save processed data
    df.to_csv(out_dir / "skhynix_factors_full.csv", index=False)
    df6.to_csv(out_dir / "skhynix_factors_6m.csv", index=False)
    ic_df.to_csv(out_dir / "factor_ic_6m.csv", index=False)

    summary = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "price_source": price_source,
        "window_6m": {
            "start": str(df6["date"].min().date()),
            "end": str(df6["date"].max().date()),
            "trading_days": int(len(df6)),
            "start_close_krw": _safe_float(df6["close"].iloc[0], 0),
            "latest_close_krw": _safe_float(latest_close, 0),
            "period_return_pct": _safe_float((latest_close / df6["close"].iloc[0] - 1) * 100, 2),
            "high_6m_krw": _safe_float(h2_high, 0),
            "high_6m_date": str(df6.loc[df6["high"].idxmax(), "date"].date()),
            "low_6m_krw": _safe_float(h2_low, 0),
            "low_6m_date": str(df6.loc[df6["low"].idxmin(), "date"].date()),
            "drawdown_from_6m_high_pct": _safe_float((latest_close / h2_high - 1) * 100, 2),
            "latest_daily_ret_pct": _safe_float(last["ret_1d"] * 100, 2),
            "latest_volume": _safe_float(last["volume"], 0),
            "latest_vol_ratio_20d": _safe_float(last["vol_ratio_20d"], 2),
            "latest_turnover_krw_t": _safe_float(last["turnover_krw_t"], 2),
            "latest_ma20": _safe_float(last["ma20"], 0),
            "latest_ma60": _safe_float(last["ma60"], 0),
            "latest_rsi14": _safe_float(last["rsi_14"], 1),
            "latest_realized_vol_20d_ann_pct": _safe_float(last["realized_vol_20d_ann"], 1),
            "latest_adr_krw_equiv": _safe_float(last.get("adr_krw_equiv"), 0),
            "latest_adr_premium_pct": _safe_float(last.get("adr_premium_pct"), 1),
        },
        "flows_6m": {
            "available": has_flows,
            "foreign_cum_6m_t": _safe_float(df6["foreign_cum_6m_t"].iloc[-1], 2) if has_flows else None,
            "inst_cum_6m_t": _safe_float(df6["inst_cum_6m_t"].iloc[-1], 2) if has_flows else None,
            "retail_cum_6m_t": _safe_float(df6["retail_cum_6m_t"].iloc[-1], 2) if has_flows else None,
            "other_corp_cum_6m_t": _safe_float(df6["other_corp_cum_6m_t"].iloc[-1], 2) if has_flows else None,
            "foreign_cum_5d_t": _safe_float(last.get("foreign_cum_5d_t"), 2) if has_flows else None,
            "foreign_cum_20d_t": _safe_float(last.get("foreign_cum_20d_t"), 2) if has_flows else None,
            "inst_cum_5d_t": _safe_float(last.get("inst_cum_5d_t"), 2) if has_flows else None,
            "other_corp_cum_5d_t": _safe_float(last.get("other_corp_cum_5d_t"), 2) if has_flows else None,
            "foreign_streak_days": _safe_float(last.get("foreign_streak"), 0) if has_flows else None,
            "foreign_hold_pct": _safe_float(last.get("foreign_hold_pct"), 2) if has_flows else None,
            "foreign_hold_chg_20d": _safe_float(last.get("foreign_hold_chg_20d"), 2) if has_flows else None,
        },
        "correlations_6m": {
            p: _safe_float(df6["ret_1d"].corr(df6[f"{p}_ret_1d"]), 3)
            for p in ["KOSPI", "SOX", "NVDA", "MU", "Samsung", "USDKRW", "SKHY_ADR"]
            if f"{p}_ret_1d" in df6.columns
        },
        "surge_stats": surge_stats,
        "buyback_stats": buyback_stats,
        "factor_ic": ic_rows,
        "event_study": event_study,
        "news_summary": news_summary,
        "tactical_score": {
            "composite": composite_score,
            "regime": regime_label,
            "pillars": {
                "trend_price": round(p_trend, 1),
                "volume_volatility": round(p_vol, 1),
                "flows_buyback": round(p_flow, 1),
                "cross_asset_adr": round(p_cross, 1),
                "news_policy": round(p_news, 1),
            },
        },
        "conservative_envelope": {
            "daily_vol_20d_pct": round(daily_vol * 100, 2),
            "horizon_1m_bear_krw": round(latest_close * (1 + drift_1m - 1.0 * sigma_1m), -3),
            "horizon_1m_base_low_krw": round(latest_close * (1 + drift_1m - 0.5 * sigma_1m), -3),
            "horizon_1m_base_high_krw": round(latest_close * (1 + drift_1m + 0.5 * sigma_1m), -3),
            "horizon_1m_bull_krw": round(latest_close * (1 + drift_1m + 1.0 * sigma_1m), -3),
            "horizon_3m_bear_krw": round(latest_close * (1 + drift_1m * 1.5 - 1.0 * sigma_3m), -3),
            "horizon_3m_base_low_krw": round(latest_close * (1 + drift_1m * 1.5 - 0.45 * sigma_3m), -3),
            "horizon_3m_base_high_krw": round(latest_close * (1 + drift_1m * 1.5 + 0.55 * sigma_3m), -3),
            "horizon_3m_bull_krw": round(latest_close * (1 + drift_1m * 1.5 + 1.0 * sigma_3m), -3),
            "key_support_1_krw": round(h2_low, -3),
            "key_resistance_ma20_krw": _safe_float(round(last["ma20"], -3), 0) if pd.notna(last["ma20"]) else None,
            "key_resistance_ma60_krw": _safe_float(round(last["ma60"], -3), 0) if pd.notna(last["ma60"]) else None,
        },
    }

    (out_dir / "factor_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return summary


if __name__ == "__main__":
    res = build_factor_dataset(Path("data/raw"), Path("data/processed"))
    print(json.dumps(res["window_6m"], ensure_ascii=False, indent=2))
    print(json.dumps(res["tactical_score"], ensure_ascii=False, indent=2))
