"""Multi-Market Smart-Money, Institutional Consensus & Crowding Risk-Control Monitor.

Tailored specifically to the user's tradable universe (NO 688 STAR Market):
- China A-shares: ICBC (601398, defensive core holding), NAURA (002371), Innolight (300308),
  Changchuan (300604), Leadshine (002979), plus CSI300 & ChiNext benchmarks.
- HKEX / KRX: 07709.HK (CSOP SK Hynix 2x target), 03096.HK (CSOP USD Money Market cash park),
  000660.KS (underlying SK Hynix 4-player KRX flows), HSI & HSTECH.

Verified Zero-Auth, Zero-CAPTCHA Data Sources:
- Tencent Finance fqkline (web.ifzq.gtimg.cn): primary OHLCV (qfq & hfq) for A-shares & HKEX.
- Eastmoney DataCenter (datacenter-web.eastmoney.com):
  - Dragon-Tiger List institutional seat net buys (RPT_ORGANIZATION_TRADE_DETAILS, unit: CNY).
  - Southbound HK Stock Connect flows (RPT_MUTUAL_DEAL_HISTORY, unit: million HKD -> /100 = 亿 HKD).
- Eastmoney Research Report API (reportapi.eastmoney.com/report/list): 90-day broker ratings & PE consensus.
- Eastmoney push2his fflow (optional enrichment, gracefully skipped if Eastmoney throttles).
- Local SK Hynix raw cache (data/raw/skhynix_ohlcv.csv & skhynix_investor_flows.csv) from Naver pipeline.
- GitHub Open-Source Alpha Modules (Yang-Zhang vol, KER14, CHOP14, CMF20, WQ Alpha#101, Qlib RSV20).
- Walk-Forward OOS Max-Drawdown Risk Engine (src/framework/risk_engine.py).
"""

from __future__ import annotations

import json
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx
import numpy as np
import pandas as pd

from src.collectors.cn_ashare_data import HEADERS, fetch_em_capital_flows
from src.collectors.macro_guardrail import collect_macro_guardrail
from src.framework.alpha_modules import add_github_alpha_modules
from src.framework.risk_engine import evaluate_signal_oos

ASHARE_WATCHLIST: list[dict[str, str]] = [
    {"code": "601398", "secid": "1.601398", "tx_sym": "sh601398", "name": "工商银行", "role": "当前防守底仓", "board": "沪主板(±10%)"},
    {"code": "002371", "secid": "0.002371", "tx_sym": "sz002371", "name": "北方华创", "role": "进攻备选(设备龙头)", "board": "深主板(±10%)"},
    {"code": "300308", "secid": "0.300308", "tx_sym": "sz300308", "name": "中际旭创", "role": "进攻备选(光模块)", "board": "创业板(±20%)"},
    {"code": "300604", "secid": "0.300604", "tx_sym": "sz300604", "name": "长川科技", "role": "进攻备选(测试设备)", "board": "创业板(±20%)"},
    {"code": "002979", "secid": "0.002979", "tx_sym": "sz002979", "name": "雷赛智能", "role": "进攻备选(机器人伺服)", "board": "深主板(±10%)"},
]

HK_WATCHLIST: list[dict[str, str]] = [
    {"code": "07709.HK", "tx_sym": "hk07709", "name": "南方两倍做多海力士", "role": "核心盯盘目标(2x杠杆)"},
    {"code": "03096.HK", "tx_sym": "hk03096", "name": "南方美元货币ETF", "role": "备用现金避风港(流动性较清淡)"},
    {"code": "HSI", "tx_sym": "hkHSI", "name": "恒生指数", "role": "港股大盘基准"},
    {"code": "HSTECH", "tx_sym": "hkHSTECH", "name": "恒生科技指数", "role": "港股科技情绪基准"},
]

ASHARE_SECTOR_ETFS: list[dict[str, str]] = [
    {"code": "512800", "tx_sym": "sh512800", "name": "银行ETF", "style": "防守红利"},
    {"code": "512880", "tx_sym": "sh512880", "name": "证券ETF", "style": "情绪旗手"},
    {"code": "562500", "tx_sym": "sh562500", "name": "机器人ETF", "style": "游资快钱"},
    {"code": "159995", "tx_sym": "sz159995", "name": "芯片ETF", "style": "硬科技"},
    {"code": "159819", "tx_sym": "sz159819", "name": "人工智能ETF", "style": "AI算力应用"},
    {"code": "515880", "tx_sym": "sh515880", "name": "通信ETF", "style": "光模块CPO"},
    {"code": "512100", "tx_sym": "sh512100", "name": "中证1000ETF", "style": "小盘情绪"},
    {"code": "518880", "tx_sym": "sh518880", "name": "黄金ETF", "style": "宏观避险"},
]


def fetch_tencent_kline(tx_sym: str, count: int = 200, adj: str = "qfq") -> pd.DataFrame:
    """Fetch reliable daily OHLCV from Tencent Finance for A-shares (sh/sz) and HK (hk)."""
    url = f"https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={tx_sym},day,,,{count},{adj}"
    with httpx.Client(headers={"User-Agent": HEADERS["User-Agent"]}, timeout=15.0, follow_redirects=True) as client:
        resp = client.get(url)
        resp.raise_for_status()
        payload = resp.json()
    node = (payload.get("data") or {}).get(tx_sym) or {}
    bars = node.get(f"{adj}day") or node.get("qfqday") or node.get("hfqday") or node.get("day") or []
    rows = []
    for b in bars:
        if len(b) < 6:
            continue
        rows.append(
            {
                "date": pd.to_datetime(b[0]),
                "open": float(b[1]),
                "close": float(b[2]),
                "high": float(b[3]),
                "low": float(b[4]),
                "volume": float(b[5]),
            }
        )
    df = pd.DataFrame(rows).drop_duplicates("date").sort_values("date").reset_index(drop=True)
    if not df.empty:
        df["pct_chg"] = df["close"].pct_change() * 100.0
    return df


def fetch_em_lhb_institution(code: str, lookback_days: int = 90) -> dict[str, Any]:
    """Fetch Eastmoney DataCenter Dragon-Tiger List institutional seat activity (last 90d, unit: CNY)."""
    url = "https://datacenter-web.eastmoney.com/api/data/v1/get"
    cutoff = (datetime.now() - timedelta(days=lookback_days)).strftime("%Y-%m-%d")
    params = {
        "sortColumns": "TRADE_DATE",
        "sortTypes": "-1",
        "pageSize": "30",
        "pageNumber": "1",
        "reportName": "RPT_ORGANIZATION_TRADE_DETAILS",
        "columns": "TRADE_DATE,SECURITY_CODE,NET_BUY_AMT,BUY_AMT,SELL_AMT,EXPLANATION",
        "filter": f'(SECURITY_CODE="{code}")(TRADE_DATE>=\'{cutoff}\')',
    }
    try:
        with httpx.Client(headers={"User-Agent": HEADERS["User-Agent"]}, timeout=15.0, follow_redirects=True) as client:
            resp = client.get(url, params=params)
            resp.raise_for_status()
            payload = resp.json()
        rows = ((payload.get("result") or {}).get("data")) or []
        if not rows:
            return {"ok": True, "appearances_90d": 0, "inst_net_buy_90d_wan": 0.0, "latest": None}
        net_sum = sum(float(r.get("NET_BUY_AMT") or 0.0) for r in rows) / 1e4
        latest = rows[0]
        return {
            "ok": True,
            "appearances_90d": len(rows),
            "inst_net_buy_90d_wan": round(net_sum, 1),
            "latest": {
                "date": str(latest.get("TRADE_DATE") or "")[:10],
                "inst_net_buy_wan": round(float(latest.get("NET_BUY_AMT") or 0.0) / 1e4, 1),
                "explanation": latest.get("EXPLANATION") or "",
            },
        }
    except Exception as exc:
        return {"ok": False, "error": str(exc), "appearances_90d": 0, "inst_net_buy_90d_wan": 0.0}


def fetch_em_broker_consensus(code: str, lookback_days: int = 90) -> dict[str, Any]:
    """Fetch 90-day broker research ratings & consensus PE from reportapi.eastmoney.com."""
    url = "https://reportapi.eastmoney.com/report/list"
    end_d = datetime.now().strftime("%Y-%m-%d")
    beg_d = (datetime.now() - timedelta(days=lookback_days)).strftime("%Y-%m-%d")
    params = {
        "industryCode": "*",
        "pageSize": "30",
        "industry": "*",
        "rating": "*",
        "ratingChange": "*",
        "beginTime": beg_d,
        "endTime": end_d,
        "pageNo": "1",
        "fields": "",
        "qType": "0",
        "code": code,
    }
    try:
        with httpx.Client(headers={"User-Agent": HEADERS["User-Agent"]}, timeout=15.0, follow_redirects=True) as client:
            resp = client.get(url, params=params)
            resp.raise_for_status()
            rows = resp.json().get("data") or []
        if not rows:
            return {"ok": True, "available": False, "reports_90d": 0}
        pe_this, pe_next = [], []
        buy_add = 0
        orgs = set()
        for r in rows:
            if r.get("orgSName"):
                orgs.add(r["orgSName"])
            rating = str(r.get("emRatingName") or "")
            if any(k in rating for k in ("买入", "增持", "推荐", "强推")):
                buy_add += 1
            for key, bucket in (("predictThisYearPe", pe_this), ("predictNextYearPe", pe_next)):
                v = r.get(key)
                if v not in (None, "", "-"):
                    try:
                        fv = float(v)
                        if 0 < fv < 500:
                            bucket.append(fv)
                    except ValueError:
                        pass
        latest = rows[0]
        return {
            "ok": True,
            "available": True,
            "reports_90d": len(rows),
            "org_count": len(orgs),
            "buy_add_ratio_pct": round(buy_add / len(rows) * 100.0, 1),
            "pe_this_year": round(float(np.median(pe_this)), 1) if pe_this else None,
            "pe_next_year": round(float(np.median(pe_next)), 1) if pe_next else None,
            "latest_broker": f"{latest.get('orgSName', '')} ({str(latest.get('publishDate', ''))[:10]}, {latest.get('emRatingName', '')})",
        }
    except Exception as exc:
        return {"ok": False, "available": False, "error": str(exc)}


def fetch_southbound_flows(days: int = 10) -> dict[str, Any]:
    """Fetch Mainland-to-HK Southbound Stock Connect net flows (RPT_MUTUAL_DEAL_HISTORY, unit: million HKD -> /100 = 亿 HKD)."""
    url = "https://datacenter-web.eastmoney.com/api/data/v1/get"
    params = {
        "sortColumns": "TRADE_DATE",
        "sortTypes": "-1",
        "pageSize": str(days * 2),
        "pageNumber": "1",
        "reportName": "RPT_MUTUAL_DEAL_HISTORY",
        "columns": "TRADE_DATE,MUTUAL_TYPE,NET_DEAL_AMT,BUY_AMT,SELL_AMT",
        "filter": '(MUTUAL_TYPE in ("002","004"))',
    }
    try:
        with httpx.Client(headers={"User-Agent": HEADERS["User-Agent"]}, timeout=15.0, follow_redirects=True) as client:
            resp = client.get(url, params=params)
            resp.raise_for_status()
            payload = resp.json()
        rows = ((payload.get("result") or {}).get("data")) or []
        if not rows:
            return {"ok": False, "error": "empty southbound rows"}
        by_date: dict[str, float] = {}
        for r in rows:
            d = str(r.get("TRADE_DATE") or "")[:10]
            # Verified unit: NET_DEAL_AMT is in 百万元 (million HKD); divide by 100 -> 亿 HKD
            by_date[d] = by_date.get(d, 0.0) + float(r.get("NET_DEAL_AMT") or 0.0) / 100.0
        ordered = sorted(by_date.items(), key=lambda x: x[0], reverse=True)[:days]
        latest_date, latest_val = ordered[0]
        sum_5d = sum(v for _, v in ordered[:5])
        return {
            "ok": True,
            "unit": "亿港元",
            "latest_date": latest_date,
            "latest_net_yi": round(latest_val, 2),
            "sum_5d_yi": round(sum_5d, 2),
            "history": [{"date": d, "net_yi": round(v, 2)} for d, v in ordered[:5]],
        }
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def _compute_signal_and_decision(
    df: pd.DataFrame,
    market: str,
    is_defensive: bool = False,
    target_vol: float = 0.20,
    max_dd: float = 0.10,
) -> dict[str, Any]:
    """Run GitHub alpha modules + Walk-Forward OOS risk engine and emit traffic-light action."""
    feat = add_github_alpha_modules(df)
    feat["ma20"] = feat["close"].rolling(20).mean()
    feat["ma60"] = feat["close"].rolling(60).mean()
    feat["vol_ma20"] = feat["volume"].rolling(20).mean()
    feat["vol_ratio_20d"] = feat["volume"] / feat["vol_ma20"].replace(0, np.nan)
    feat["vol_pct_rank_6m"] = feat["volume"].rolling(120, min_periods=20).rank(pct=True) * 100.0

    # Unified, non-overfitted OOS signal: Trend (close > MA20) + Accumulation (CMF20 > -0.02)
    feat["smart_trend_sig"] = ((feat["close"] > feat["ma20"]) & (feat["cmf_20d"] > -0.02)).astype(float)

    oos = evaluate_signal_oos(
        feat,
        signal_col="smart_trend_sig",
        close_col="hfq_close" if "hfq_close" in feat.columns else "close",
        market=market,
        target_ann_vol=target_vol,
        max_position=1.0,
        max_dd_limit=max_dd,
        vol_estimator="yang_zhang",
        chop_gate_max=61.8,
    )

    latest = feat.iloc[-1]
    yz_vol = float(latest["vol_yz_20d_ann"]) if pd.notna(latest["vol_yz_20d_ann"]) else 0.35
    ker14 = float(latest["ker_14d"]) if pd.notna(latest["ker_14d"]) else 0.25
    chop14 = float(latest["chop_14d"]) if pd.notna(latest["chop_14d"]) else 50.0
    cmf20 = float(latest["cmf_20d"]) if pd.notna(latest["cmf_20d"]) else 0.0
    rsv20 = float(latest["qlib_rsv20"]) if pd.notna(latest["qlib_rsv20"]) else 0.5
    alpha101 = float(latest["wq_alpha101"]) if pd.notna(latest["wq_alpha101"]) else 0.0
    vol_pct_rank = float(latest["vol_pct_rank_6m"]) if pd.notna(latest["vol_pct_rank_6m"]) else 50.0
    vol_ratio = float(latest["vol_ratio_20d"]) if pd.notna(latest["vol_ratio_20d"]) else 1.0
    above_ma20 = bool(latest["close"] > latest["ma20"]) if pd.notna(latest["ma20"]) else False
    above_ma60 = bool(latest["close"] > latest["ma60"]) if pd.notna(latest["ma60"]) else False
    dd_from_6m_high = float((latest["close"] / feat["high"].tail(125).max() - 1.0) * 100.0)

    pos_cap_pct = round(min(100.0, (target_vol / max(yz_vol, 0.08)) * 100.0), 1)
    crowding_flag = "高拥挤警惕" if vol_pct_rank >= 85.0 else ("缩量冰点" if vol_pct_rank <= 25.0 else "正常")
    regime_label = (
        "强震荡绞肉区(禁止追高)"
        if (chop14 > 61.8 or ker14 < 0.22)
        else ("顺畅趋势区" if (chop14 < 45.0 and ker14 >= 0.35) else "温和过渡区")
    )

    if is_defensive:
        if above_ma20 and cmf20 >= -0.02 and vol_pct_rank < 88.0:
            light, action = "🟢 持有防守", "趋势与资金健康，继续作为大A避险底仓持有"
        elif vol_pct_rank >= 88.0:
            light, action = "🟡 防守过热", "避险抱团放量偏热，谨防大盘反弹时短线回吐，不追加"
        else:
            light, action = "🟡 观察支撑", "跌破MA20或资金转弱，守住MA60可继续持有，破位减半"
    else:
        if above_ma20 and cmf20 > 0.02 and chop14 <= 58.0 and ker14 >= 0.28 and vol_pct_rank < 85.0:
            light, action = "🟢 右侧可参与", f"趋势+资金共振且未过热，建议单票上限≤{min(pos_cap_pct, 30.0):.0f}%"
        elif not above_ma20 and cmf20 < -0.02:
            light, action = "🔴 观望/回避", "位于MA20下方且20日资金净流出，严禁左侧硬接飞刀"
        elif chop14 > 61.8 or ker14 < 0.22:
            light, action = "🟡 震荡观望", "处于高噪音震荡区，等待放量站稳MA20且KER>0.30"
        else:
            light, action = "🟡 轻仓试探/观察", f"信号分歧，严格控制单票仓位≤{min(pos_cap_pct, 15.0):.0f}%"

    return {
        "latest_date": str(latest["date"].date()),
        "latest_close": round(float(latest["close"]), 3),
        "latest_pct_chg": round(float(latest["pct_chg"]), 2),
        "dd_from_6m_high_pct": round(dd_from_6m_high, 2),
        "above_ma20": above_ma20,
        "above_ma60": above_ma60,
        "ma20": round(float(latest["ma20"]), 3) if pd.notna(latest["ma20"]) else None,
        "ma60": round(float(latest["ma60"]), 3) if pd.notna(latest["ma60"]) else None,
        "vol_yz_20d_ann_pct": round(yz_vol * 100.0, 1),
        "ker_14d": round(ker14, 3),
        "chop_14d": round(chop14, 1),
        "cmf_20d": round(cmf20, 3),
        "qlib_rsv20": round(rsv20, 3),
        "wq_alpha101": round(alpha101, 3),
        "vol_ratio_20d": round(vol_ratio, 2),
        "vol_pct_rank_6m": round(vol_pct_rank, 1),
        "crowding_flag": crowding_flag,
        "regime_label": regime_label,
        "vol_target_pos_cap_pct": pos_cap_pct,
        "traffic_light": light,
        "action_advice": action,
        "oos_backtest": {
            "strategy_ret_pct": oos["strategy_total_return_pct"],
            "bh_ret_pct": oos["benchmark_buy_hold_return_pct"],
            "strategy_mdd_pct": oos["strategy_max_drawdown_pct"],
            "bh_mdd_pct": oos["benchmark_max_drawdown_pct"],
            "mdd_saved_pct_pts": oos["drawdown_reduction_pct_pts"],
            "win_rate_pct": oos["active_day_win_rate_pct"],
            "profit_factor": oos["profit_factor"],
            "calmar": oos["calmar_ratio"],
            "exposure_pct": oos["active_exposure_pct"],
        },
    }


def build_07709_reentry_radar(hk_7709_df: pd.DataFrame, raw_dir: Path) -> dict[str, Any]:
    """Evaluate the 5 strict quantitative triggers for rotating from 03096.HK back into 07709.HK."""
    feat_7709 = add_github_alpha_modules(hk_7709_df)
    feat_7709["ma20"] = feat_7709["close"].rolling(20).mean()
    lat_7709 = feat_7709.iloc[-1]
    px_7709 = float(lat_7709["close"])
    ma20_7709 = float(lat_7709["ma20"]) if pd.notna(lat_7709["ma20"]) else px_7709
    yz_7709 = float(lat_7709["vol_yz_20d_ann"]) * 100.0 if pd.notna(lat_7709["vol_yz_20d_ann"]) else 120.0

    sk_px_path = raw_dir / "skhynix_ohlcv_naver.csv"
    sk_fl_path = raw_dir / "skhynix_investor_flows.csv"
    sk_info: dict[str, Any] = {}
    foreign_streak = 0
    foreign_5d_bn = 0.0
    sk_above_ma20 = False
    sk_ker14 = 0.20
    sk_chop14 = 60.0
    sk_cmf20 = 0.0

    sk_df = pd.DataFrame()
    if sk_px_path.exists():
        sk_df = pd.read_csv(sk_px_path, parse_dates=["date"]).sort_values("date").reset_index(drop=True)
        sk_df = add_github_alpha_modules(sk_df)
        sk_df["ma20"] = sk_df["close"].rolling(20).mean()
        lat_sk = sk_df.iloc[-1]
        sk_above_ma20 = bool(lat_sk["close"] > lat_sk["ma20"]) if pd.notna(lat_sk["ma20"]) else False
        sk_ker14 = float(lat_sk["ker_14d"]) if pd.notna(lat_sk["ker_14d"]) else 0.20
        sk_chop14 = float(lat_sk["chop_14d"]) if pd.notna(lat_sk["chop_14d"]) else 60.0
        sk_cmf20 = float(lat_sk["cmf_20d"]) if pd.notna(lat_sk["cmf_20d"]) else 0.0
        sk_info = {
            "date": str(lat_sk["date"].date()),
            "close_krw": int(round(float(lat_sk["close"]))),
            "ma20_krw": int(round(float(lat_sk["ma20"]))) if pd.notna(lat_sk["ma20"]) else None,
            "above_ma20": sk_above_ma20,
            "vol_yz_20d_ann_pct": round(float(lat_sk["vol_yz_20d_ann"]) * 100.0, 1) if pd.notna(lat_sk["vol_yz_20d_ann"]) else None,
            "ker_14d": round(sk_ker14, 3),
            "chop_14d": round(sk_chop14, 1),
            "cmf_20d": round(sk_cmf20, 3),
        }

    if sk_fl_path.exists():
        fl = pd.read_csv(sk_fl_path, parse_dates=["date"]).sort_values("date").reset_index(drop=True)
        fcol = "foreign_net_vol" if "foreign_net_vol" in fl.columns else ("foreign_net_shares" if "foreign_net_shares" in fl.columns else None)
        if fcol:
            vals = fl[fcol].dropna().to_list()
            if vals:
                last_sign = 1 if vals[-1] > 0 else (-1 if vals[-1] < 0 else 0)
                cnt = 0
                for v in reversed(vals):
                    if (last_sign > 0 and v > 0) or (last_sign < 0 and v < 0):
                        cnt += 1
                    else:
                        break
                foreign_streak = cnt * last_sign
            if "trend_close" in fl.columns:
                foreign_5d_bn = float((fl[fcol] * fl["trend_close"]).tail(5).sum()) / 1e9
            elif not sk_df.empty:
                m = pd.merge(fl[["date", fcol]], sk_df[["date", "close"]], on="date", how="inner")
                foreign_5d_bn = float((m[fcol] * m["close"]).tail(5).sum()) / 1e9
            sk_info["foreign_streak_days"] = int(foreign_streak)
            sk_info["foreign_5d_net_krw_bn"] = round(foreign_5d_bn, 1)

    today_str = datetime.now().strftime("%Y-%m-%d")
    triggers = [
        {
            "id": "T1_FOREIGN_FLOW",
            "name": "外资连续净买入 ≥ 2天 (000660.KS)",
            "passed": foreign_streak >= 2,
            "current": f"连续{'净买' if foreign_streak > 0 else '净卖'} {abs(foreign_streak)} 天 (5日净额 {foreign_5d_bn:+.1f}B KRW)",
            "threshold": "连续净买 ≥ 2 天",
        },
        {
            "id": "T2_EXIT_CHOP",
            "name": "脱离震荡损耗区 (KER14 ≥ 0.30 且 CHOP14 ≤ 55)",
            "passed": (sk_ker14 >= 0.30 and sk_chop14 <= 55.0),
            "current": f"KER14={sk_ker14:.3f}, CHOP14={sk_chop14:.1f}",
            "threshold": "KER14 ≥ 0.30 & CHOP14 ≤ 55",
        },
        {
            "id": "T3_TREND_RECLAIM",
            "name": "正股与7709双双站稳MA20且CMF20>0",
            "passed": (sk_above_ma20 and px_7709 > ma20_7709 and sk_cmf20 > 0),
            "current": f"07709={px_7709:.2f} (MA20={ma20_7709:.2f}), 正股CMF20={sk_cmf20:+.3f}",
            "threshold": "双站MA20 + CMF20 > 0",
        },
        {
            "id": "T4_POLICY_CLEAR",
            "name": "12/31 BIS无锡/大连年度许可续期落地",
            "passed": today_str >= "2027-01-01",
            "current": f"当前日期 {today_str} (距12/31事件窗口未过)",
            "threshold": "2027-01-01 后靴子落地",
        },
        {
            "id": "T5_PANIC_LEFT_SIDE",
            "name": "左侧极端恐慌低吸线 (07709 < 10.50 HKD)",
            "passed": px_7709 < 10.50,
            "current": f"当前 {px_7709:.2f} HKD (距10.50尚差 {(10.50 / px_7709 - 1) * 100:.1f}%)",
            "threshold": "< 10.50 HKD 轻仓试探 / < 9.00 HKD 恐慌加档",
        },
    ]

    right_side_score = sum(1 for t in triggers[:4] if t["passed"])
    if right_side_score >= 3:
        verdict = "🟢 右侧共振触发：可从 03096.HK 分批切回 07709.HK (单笔≤25%港股仓位)"
    elif triggers[4]["passed"]:
        verdict = "🟡 左侧恐慌区触发：仅限轻仓试探 (≤15%港股仓位)，严设-8%硬止损"
    else:
        verdict = "🔴 继续持有 03096.HK 吃息等待：07709 仍处高波动震荡损耗区，严禁提前接回"

    return {
        "latest_date": str(lat_7709["date"].date()),
        "price_07709_hkd": round(px_7709, 2),
        "ma20_07709_hkd": round(ma20_7709, 2),
        "vol_yz_20d_ann_pct": round(yz_7709, 1),
        "right_side_score": f"{right_side_score}/4",
        "verdict": verdict,
        "underlying_skhynix": sk_info,
        "triggers": triggers,
    }


def run_smart_money_monitor(
    raw_dir: Path = Path("data/raw"),
    proc_dir: Path = Path("data/processed"),
) -> dict[str, Any]:
    out_raw = raw_dir / "smart_money"
    out_raw.mkdir(parents=True, exist_ok=True)
    proc_dir.mkdir(parents=True, exist_ok=True)

    result: dict[str, Any] = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "macro_guardrail": collect_macro_guardrail(),
        "southbound_hk_flows": fetch_southbound_flows(days=10),
        "ashare_benchmarks": {},
        "ashare_sector_sentiment": [],
        "ashare_sentiment_summary": {},
        "ashare_watchlist": [],
        "hk_watchlist": [],
        "radar_07709": {},
    }

    # 1. A-share benchmarks (via Tencent Finance)
    for b_code, b_tx, b_name in [("000300", "sh000300", "沪深300"), ("399006", "sz399006", "创业板指")]:
        try:
            bdf = fetch_tencent_kline(b_tx, count=200, adj="qfq")
            bdf = add_github_alpha_modules(bdf)
            lat = bdf.iloc[-1]
            result["ashare_benchmarks"][b_code] = {
                "name": b_name,
                "date": str(lat["date"].date()),
                "close": round(float(lat["close"]), 2),
                "pct_chg": round(float(lat["pct_chg"]), 2),
                "ker_14d": round(float(lat["ker_14d"]), 3) if pd.notna(lat["ker_14d"]) else None,
                "chop_14d": round(float(lat["chop_14d"]), 1) if pd.notna(lat["chop_14d"]) else None,
                "vol_yz_20d_ann_pct": round(float(lat["vol_yz_20d_ann"]) * 100.0, 1) if pd.notna(lat["vol_yz_20d_ann"]) else None,
            }
        except Exception as exc:
            result["ashare_benchmarks"][b_code] = {"name": b_name, "error": str(exc)}

    # 2. A-share watchlist (Tencent primary OHLCV + Eastmoney DataCenter LHB & Broker Consensus)
    for item in ASHARE_WATCHLIST:
        code, secid, tx_sym = item["code"], item["secid"], item["tx_sym"]
        is_def = code == "601398"
        rec: dict[str, Any] = dict(item)
        try:
            qfq = fetch_tencent_kline(tx_sym, count=200, adj="qfq")
            hfq = fetch_tencent_kline(tx_sym, count=200, adj="hfq")
            if len(hfq) == len(qfq):
                qfq["hfq_close"] = hfq["close"].values
            else:
                qfq["hfq_close"] = qfq["close"].values

            # Optional Eastmoney main-force flow (never fail the stock if push2his throttles)
            main_5d, main_20d = None, None
            try:
                flows = fetch_em_capital_flows(secid, lmt=60)
                if not flows.empty:
                    qfq = pd.merge(qfq, flows, on="date", how="left")
                    main_5d = round(float(qfq["main_net_cny"].tail(5).fillna(0).sum()) / 1e8, 2)
                    main_20d = round(float(qfq["main_net_cny"].tail(20).fillna(0).sum()) / 1e8, 2)
            except Exception:
                pass

            qfq.to_csv(out_raw / f"{code}_daily.csv", index=False)
            rec["quant"] = _compute_signal_and_decision(
                qfq, market="CN_ASHARE", is_defensive=is_def, target_vol=0.18 if is_def else 0.22, max_dd=0.10
            )
            rec["main_flow_5d_yi"] = main_5d
            rec["main_flow_20d_yi"] = main_20d
            rec["lhb_institution_90d"] = fetch_em_lhb_institution(code, lookback_days=90)
            rec["broker_consensus"] = fetch_em_broker_consensus(code, lookback_days=90)
            rec["ok"] = True
        except Exception as exc:
            rec["ok"] = False
            rec["error"] = str(exc)
        result["ashare_watchlist"].append(rec)
        time.sleep(0.1)

    # 3. HKEX Watchlist & 07709.HK Re-Entry Radar (via Tencent Finance)
    df_7709 = pd.DataFrame()
    for item in HK_WATCHLIST:
        code, tx_sym = item["code"], item["tx_sym"]
        rec = dict(item)
        try:
            hdf = fetch_tencent_kline(tx_sym, count=200, adj="qfq")
            hdf.to_csv(out_raw / f"{code.replace('.', '_')}_daily.csv", index=False)
            if code == "07709.HK":
                df_7709 = hdf.copy()
            feat = add_github_alpha_modules(hdf)
            feat["ma20"] = feat["close"].rolling(20).mean()
            lat = feat.iloc[-1]
            rec["latest_date"] = str(lat["date"].date())
            rec["close"] = round(float(lat["close"]), 3)
            rec["pct_chg"] = round(float(lat["pct_chg"]), 2)
            rec["ma20"] = round(float(lat["ma20"]), 3) if pd.notna(lat["ma20"]) else None
            rec["above_ma20"] = bool(lat["close"] > lat["ma20"]) if pd.notna(lat["ma20"]) else None
            rec["vol_yz_20d_ann_pct"] = round(float(lat["vol_yz_20d_ann"]) * 100.0, 1) if pd.notna(lat["vol_yz_20d_ann"]) else None
            rec["ker_14d"] = round(float(lat["ker_14d"]), 3) if pd.notna(lat["ker_14d"]) else None
            rec["chop_14d"] = round(float(lat["chop_14d"]), 1) if pd.notna(lat["chop_14d"]) else None
            rec["cmf_20d"] = round(float(lat["cmf_20d"]), 3) if pd.notna(lat["cmf_20d"]) else None
            rec["ok"] = True
        except Exception as exc:
            rec["ok"] = False
            rec["error"] = str(exc)
        result["hk_watchlist"].append(rec)
        time.sleep(0.1)

    if not df_7709.empty:
        result["radar_07709"] = build_07709_reentry_radar(df_7709, raw_dir)

    # 4. A-share Sector Sentiment & Fast-Money Rotation Radar (zero 688 restriction)
    sector_rows: list[dict[str, Any]] = []
    for sec in ASHARE_SECTOR_ETFS:
        code, tx_sym = sec["code"], sec["tx_sym"]
        srec: dict[str, Any] = dict(sec)
        try:
            sdf = fetch_tencent_kline(tx_sym, count=200, adj="qfq")
            sdf.to_csv(out_raw / f"etf_{code}_daily.csv", index=False)
            q = _compute_signal_and_decision(sdf, market="CN_ASHARE", is_defensive=(sec["style"] in ("防守红利", "宏观避险")), target_vol=0.20, max_dd=0.10)
            ret_5d = round((float(sdf["close"].iloc[-1]) / float(sdf["close"].iloc[-6]) - 1.0) * 100.0, 2) if len(sdf) >= 6 else 0.0
            ret_20d = round((float(sdf["close"].iloc[-1]) / float(sdf["close"].iloc[-21]) - 1.0) * 100.0, 2) if len(sdf) >= 21 else 0.0
            above_ma20 = q["above_ma20"]
            cmf20 = q["cmf_20d"]
            vr = q["vol_ratio_20d"]
            vrank = q["vol_pct_rank_6m"]

            if above_ma20 and cmf20 > 0.03 and vr >= 1.2 and vrank < 88.0:
                stag = "🔥 主线加速"
            elif above_ma20 and vrank >= 88.0:
                stag = "⚠️ 高潮拥挤(防回落)"
            elif above_ma20 and cmf20 >= -0.02:
                stag = "🌱 情绪回暖"
            elif not above_ma20 and cmf20 < 0:
                stag = "❄️ 冰点退潮(观望)"
            else:
                stag = "〰️ 轮动震荡"

            srec.update({
                "ok": True,
                "latest_date": q["latest_date"],
                "close": q["latest_close"],
                "pct_chg": q["latest_pct_chg"],
                "ret_5d_pct": ret_5d,
                "ret_20d_pct": ret_20d,
                "above_ma20": above_ma20,
                "vol_ratio_20d": vr,
                "vol_pct_rank_6m": vrank,
                "cmf_20d": cmf20,
                "ker_14d": q["ker_14d"],
                "chop_14d": q["chop_14d"],
                "sentiment_tag": stag,
                "oos_mdd_pct": q["oos_backtest"]["strategy_mdd_pct"],
                "bh_mdd_pct": q["oos_backtest"]["bh_mdd_pct"],
            })
        except Exception as exc:
            srec.update({"ok": False, "error": str(exc)})
        sector_rows.append(srec)
        time.sleep(0.08)

    ok_sectors = [r for r in sector_rows if r.get("ok")]
    ok_sectors.sort(key=lambda r: (r.get("ret_5d_pct", -999.0), r.get("cmf_20d", -1.0)), reverse=True)
    result["ashare_sector_sentiment"] = ok_sectors + [r for r in sector_rows if not r.get("ok")]

    if ok_sectors:
        above_cnt = sum(1 for r in ok_sectors if r.get("above_ma20"))
        breadth = round(above_cnt / len(ok_sectors) * 100.0, 1)
        hot_names = [r["name"] for r in ok_sectors if "主线" in r.get("sentiment_tag", "") or "回暖" in r.get("sentiment_tag", "")][:3]
        if breadth >= 65.0:
            temp = "🟢 情绪做多期：快钱活跃，可跟随主线ETF（严设-10%止损）"
        elif breadth >= 35.0:
            temp = "🟡 结构轮动期：电风扇行情，只低吸主线不追高，拿稳工商银行底仓"
        else:
            temp = "🔴 情绪退潮期：多数板块破位，拿稳工商银行/现金防守，严禁重仓抄底"
        result["ashare_sentiment_summary"] = {
            "sectors_above_ma20": f"{above_cnt}/{len(ok_sectors)}",
            "breadth_pct": breadth,
            "temperature": temp,
            "top_momentum_sectors": hot_names,
        }

    out_json = proc_dir / "smart_money_monitor.json"
    out_json.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return result


if __name__ == "__main__":
    summary = run_smart_money_monitor()
    print(json.dumps({
        "southbound_yi_hkd": summary["southbound_hk_flows"].get("latest_net_yi"),
        "radar_07709": summary["radar_07709"].get("verdict"),
        "ashare_lights": [
            {
                "name": x["name"],
                "close": x.get("quant", {}).get("latest_close"),
                "pct": x.get("quant", {}).get("latest_pct_chg"),
                "light": x.get("quant", {}).get("traffic_light"),
                "mdd_saved": x.get("quant", {}).get("oos_backtest", {}).get("mdd_saved_pct_pts"),
                "lhb_90d_wan": x.get("lhb_institution_90d", {}).get("inst_net_buy_90d_wan"),
                "broker_pe_next": x.get("broker_consensus", {}).get("pe_next_year"),
            }
            for x in summary["ashare_watchlist"]
        ],
    }, ensure_ascii=False, indent=2))
