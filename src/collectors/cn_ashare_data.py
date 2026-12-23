"""Evidence-first China A-share collector with dual-source cross-check and anomaly-day announcement matching.

Zero paid API keys, pure httpx + pandas:
1. Eastmoney push2his kline: qfq (for charts/levels) & hfq (for true backtest returns) + turnover_rate.
2. Tencent Finance fqkline: independent dual-source close price cross-check.
3. Eastmoney fflow daykline: daily Main-Force / Super-Large / Large / Retail net capital inflows (CNY).
4. Eastmoney stock snapshot: live PE-TTM, PB, Total/Float market cap.
5. Eastmoney/CNINFO announcements API: pulls 6-month official announcements & matches T0/T-1 announcements
   to every historical anomaly day (|pct_chg| >= 5% or vol_ratio_20d >= 1.8x).
"""

from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
import numpy as np
import pandas as pd

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36"
    ),
    "Referer": "https://quote.eastmoney.com/",
    "Accept": "application/json, text/plain, */*",
}

DEFAULT_WATCHLIST = [
    {"code": "300604", "secid": "0.300604", "tx_sym": "sz300604", "name": "长川科技", "board": "创业板(±20%)"},
    {"code": "600667", "secid": "1.600667", "tx_sym": "sh600667", "name": "太极实业", "board": "沪主板(±10%)"},
    {"code": "002979", "secid": "0.002979", "tx_sym": "sz002979", "name": "雷赛智能", "board": "深主板(±10%)"},
    {"code": "600206", "secid": "1.600206", "tx_sym": "sh600206", "name": "有研新材", "board": "沪主板(±10%)"},
]


def fetch_em_kline(secid: str, beg: str = "20260301", end: str = "20261231", fqt: int = 1) -> pd.DataFrame:
    """Fetch A-share daily kline from Eastmoney (fqt=1 qfq, fqt=2 hfq)."""
    url = "https://push2his.eastmoney.com/api/qt/stock/kline/get"
    params = {
        "secid": secid,
        "fields1": "f1,f2,f3,f4,f5,f6",
        "fields2": "f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61",
        "klt": "101",
        "fqt": str(fqt),
        "beg": beg,
        "end": end,
    }
    with httpx.Client(headers=HEADERS, timeout=20.0, follow_redirects=True) as client:
        resp = client.get(url, params=params)
        resp.raise_for_status()
        data = resp.json().get("data") or {}
    klines = data.get("klines") or []
    rows = []
    for line in klines:
        parts = line.split(",")
        if len(parts) < 11:
            continue
        rows.append(
            {
                "date": pd.to_datetime(parts[0]),
                "open": float(parts[1]),
                "close": float(parts[2]),
                "high": float(parts[3]),
                "low": float(parts[4]),
                "volume": float(parts[5]),      # hands (手)
                "amount": float(parts[6]),      # CNY
                "amplitude_pct": float(parts[7]),
                "pct_chg": float(parts[8]),
                "chg": float(parts[9]),
                "turnover_pct": float(parts[10]),
            }
        )
    return pd.DataFrame(rows).sort_values("date").reset_index(drop=True)


def fetch_tencent_close_crosscheck(tx_sym: str, count: int = 160) -> pd.DataFrame:
    """Independent dual-source qfq close check from Tencent Finance."""
    url = f"https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={tx_sym},day,,,{count},qfq"
    with httpx.Client(headers=HEADERS, timeout=15.0, follow_redirects=True) as client:
        resp = client.get(url)
        resp.raise_for_status()
        payload = resp.json()
    node = (payload.get("data") or {}).get(tx_sym) or {}
    bars = node.get("qfqday") or node.get("day") or []
    rows = []
    for b in bars:
        if len(b) >= 5:
            rows.append({"date": pd.to_datetime(b[0]), "tx_close": float(b[2])})
    return pd.DataFrame(rows).drop_duplicates("date").sort_values("date").reset_index(drop=True)


def fetch_em_capital_flows(secid: str, lmt: int = 150) -> pd.DataFrame:
    """Fetch daily Main-Force & order-tier net inflows (CNY) from Eastmoney."""
    url = "https://push2his.eastmoney.com/api/qt/stock/fflow/daykline/get"
    params = {
        "lmt": str(lmt),
        "klt": "101",
        "secid": secid,
        "fields1": "f1,f2,f3,f7",
        "fields2": "f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61,f62,f63,f64,f65",
    }
    with httpx.Client(headers=HEADERS, timeout=20.0, follow_redirects=True) as client:
        resp = client.get(url, params=params)
        resp.raise_for_status()
        data = resp.json().get("data") or {}
    klines = data.get("klines") or []
    rows = []
    for line in klines:
        p = line.split(",")
        if len(p) < 7:
            continue
        rows.append(
            {
                "date": pd.to_datetime(p[0]),
                "main_net_cny": float(p[1]),
                "small_net_cny": float(p[2]),
                "mid_net_cny": float(p[3]),
                "large_net_cny": float(p[4]),
                "super_large_net_cny": float(p[5]),
                "main_net_pct": float(p[6]),
            }
        )
    return pd.DataFrame(rows).sort_values("date").reset_index(drop=True)


def fetch_em_snapshot(secid: str) -> dict[str, Any]:
    """Fetch live valuation metrics from Eastmoney."""
    url = "https://push2.eastmoney.com/api/qt/stock/get"
    params = {
        "secid": secid,
        "fields": "f57,f58,f43,f162,f167,f116,f117,f168,f170,f187,f188",
    }
    try:
        with httpx.Client(headers=HEADERS, timeout=15.0, follow_redirects=True) as client:
            resp = client.get(url, params=params)
            resp.raise_for_status()
            d = resp.json().get("data") or {}
        def _scale(val: Any, div: float = 100.0) -> float | None:
            if val is None or val == "-":
                return None
            return round(float(val) / div, 2)
        return {
            "code": d.get("f57"),
            "name": d.get("f58"),
            "latest_price_cny": _scale(d.get("f43"), 100.0),
            "pe_ttm": _scale(d.get("f162"), 100.0),
            "pb": _scale(d.get("f167"), 100.0),
            "total_mktcap_yi": _scale(d.get("f116"), 1e8),
            "float_mktcap_yi": _scale(d.get("f117"), 1e8),
            "turnover_pct": _scale(d.get("f168"), 100.0),
            "pct_chg": _scale(d.get("f170"), 100.0),
        }
    except Exception as exc:
        return {"error": str(exc)}


def fetch_em_announcements(code: str, max_pages: int = 4) -> list[dict[str, Any]]:
    """Fetch last ~6 months of official exchange announcements from Eastmoney/CNINFO."""
    url = "https://np-anotice-stock.eastmoney.com/api/security/ann"
    items: list[dict[str, Any]] = []
    with httpx.Client(headers=HEADERS, timeout=15.0, follow_redirects=True) as client:
        for page in range(1, max_pages + 1):
            params = {
                "sr": "-1",
                "page_size": "50",
                "page_index": str(page),
                "ann_type": "A",
                "client_source": "web",
                "stock_list": code,
                "f_node": "0",
                "s_node": "0",
            }
            try:
                resp = client.get(url, params=params)
                resp.raise_for_status()
                lst = ((resp.json().get("data") or {}).get("list")) or []
            except Exception:
                break
            if not lst:
                break
            for rec in lst:
                nd = str(rec.get("notice_date") or "")[:10]
                if nd and nd < "2026-06-01":
                    return items
                cols = [c.get("column_name", "") for c in (rec.get("columns") or [])]
                items.append(
                    {
                        "date": nd,
                        "title": rec.get("title") or rec.get("title_ch") or "",
                        "category": "/".join(c for c in cols if c),
                        "art_code": rec.get("art_code", ""),
                    }
                )
            time.sleep(0.1)
    return items


def collect_watchlist(out_dir: Path, watchlist: list[dict[str, str]] | None = None) -> dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    wl = watchlist or DEFAULT_WATCHLIST
    summary: dict[str, Any] = {
        "collected_at_utc": datetime.now(timezone.utc).isoformat(),
        "benchmark": {},
        "stocks": {},
    }

    # Fetch CSI 300 benchmark
    try:
        csi = fetch_em_kline("1.000300", beg="20260301", end="20261231", fqt=0)
        csi.to_csv(out_dir / "csi300_kline.csv", index=False)
        csi6 = csi[csi["date"] >= "2026-06-23"]
        summary["benchmark"]["CSI300"] = {
            "ok": True,
            "rows": len(csi),
            "ret_6m_pct": round((csi6["close"].iloc[-1] / csi6["close"].iloc[0] - 1) * 100, 2) if len(csi6) > 1 else None,
        }
    except Exception as exc:
        summary["benchmark"]["CSI300"] = {"ok": False, "error": str(exc)}

    for item in wl:
        code, secid, tx_sym, name = item["code"], item["secid"], item["tx_sym"], item["name"]
        st_info: dict[str, Any] = {"code": code, "name": name, "board": item["board"]}
        try:
            qfq = fetch_em_kline(secid, beg="20260301", end="20261231", fqt=1)
            hfq = fetch_em_kline(secid, beg="20260301", end="20261231", fqt=2)
            qfq["hfq_close"] = hfq["close"].values if len(hfq) == len(qfq) else qfq["close"].values
            flows = fetch_em_capital_flows(secid, lmt=160)
            if not flows.empty:
                qfq = pd.merge(qfq, flows, on="date", how="left")

            # Rolling stats
            qfq["ma20"] = qfq["close"].rolling(20).mean()
            qfq["ma60"] = qfq["close"].rolling(60).mean()
            qfq["vol_ma20"] = qfq["volume"].rolling(20).mean()
            qfq["vol_ratio_20d"] = qfq["volume"] / qfq["vol_ma20"].replace(0, np.nan)
            qfq["ret_hfq"] = qfq["hfq_close"].pct_change()
            qfq["realized_vol_20d_ann"] = qfq["ret_hfq"].rolling(20).std() * np.sqrt(252) * 100.0

            qfq.to_csv(out_dir / f"{code}_daily.csv", index=False)

            # Dual-source close cross-check via Tencent
            try:
                tx = fetch_tencent_close_crosscheck(tx_sym, count=150)
                m = pd.merge(qfq[["date", "close"]], tx, on="date", how="inner")
                if not m.empty:
                    max_diff = float(((m["close"] - m["tx_close"]).abs() / m["close"]).max())
                    st_info["dual_source_max_diff_pct"] = round(max_diff * 100, 4)
                    st_info["dual_source_overlap_days"] = len(m)
            except Exception as exc:
                st_info["dual_source_error"] = str(exc)

            # 6-month window stats (2026-06-23 .. latest)
            df6 = qfq[qfq["date"] >= "2026-06-23"].copy().reset_index(drop=True)
            if not df6.empty:
                high_idx = df6["high"].idxmax()
                low_idx = df6["low"].idxmin()
                latest = df6.iloc[-1]
                st_info["window_6m"] = {
                    "start": str(df6["date"].min().date()),
                    "end": str(df6["date"].max().date()),
                    "days": int(len(df6)),
                    "ret_6m_pct": round((latest["hfq_close"] / df6["hfq_close"].iloc[0] - 1) * 100, 2),
                    "drawdown_from_6m_high_pct": round((latest["close"] / df6["high"].max() - 1) * 100, 2),
                    "rebound_from_6m_low_pct": round((latest["close"] / df6["low"].min() - 1) * 100, 2),
                    "high_6m_date": str(df6.loc[high_idx, "date"].date()),
                    "low_6m_date": str(df6.loc[low_idx, "date"].date()),
                    "latest_pct_chg": round(float(latest["pct_chg"]), 2),
                    "latest_turnover_pct": round(float(latest["turnover_pct"]), 2),
                    "avg_turnover_6m_pct": round(float(df6["turnover_pct"].mean()), 2),
                    "latest_vol_ratio_20d": round(float(latest["vol_ratio_20d"]), 2) if pd.notna(latest["vol_ratio_20d"]) else None,
                    "above_ma20": bool(latest["close"] > latest["ma20"]) if pd.notna(latest["ma20"]) else None,
                    "above_ma60": bool(latest["close"] > latest["ma60"]) if pd.notna(latest["ma60"]) else None,
                    "realized_vol_20d_ann_pct": round(float(latest["realized_vol_20d_ann"]), 1) if pd.notna(latest["realized_vol_20d_ann"]) else None,
                    "main_net_6m_yi": round(float(df6["main_net_cny"].fillna(0).sum()) / 1e8, 2) if "main_net_cny" in df6.columns else None,
                    "main_net_20d_yi": round(float(df6["main_net_cny"].tail(20).fillna(0).sum()) / 1e8, 2) if "main_net_cny" in df6.columns else None,
                    "main_net_5d_yi": round(float(df6["main_net_cny"].tail(5).fillna(0).sum()) / 1e8, 2) if "main_net_cny" in df6.columns else None,
                }

                # Anomaly days (|pct_chg| >= 5% or vol_ratio >= 1.8x)
                anns = fetch_em_announcements(code, max_pages=4)
                (out_dir / f"{code}_announcements.json").write_text(
                    json.dumps(anns, ensure_ascii=False, indent=2), encoding="utf-8"
                )
                ann_by_date: dict[str, list[str]] = {}
                for a in anns:
                    ann_by_date.setdefault(a["date"], []).append(a["title"])

                anomalies = df6[(df6["pct_chg"].abs() >= 5.0) | (df6["vol_ratio_20d"] >= 1.8)].copy()
                # Keep top 12 most impactful anomaly days
                anomalies["impact_score"] = anomalies["pct_chg"].abs() + anomalies["vol_ratio_20d"].fillna(1.0) * 2.0
                top_anom = anomalies.sort_values("impact_score", ascending=False).head(12).sort_values("date")
                anom_list = []
                for _, r in top_anom.iterrows():
                    d0 = str(r["date"].date())
                    d_prev = str((r["date"] - pd.Timedelta(days=1)).date())
                    matched = ann_by_date.get(d0, []) + ann_by_date.get(d_prev, [])
                    anom_list.append(
                        {
                            "date": d0,
                            "pct_chg": round(float(r["pct_chg"]), 2),
                            "turnover_pct": round(float(r["turnover_pct"]), 2),
                            "vol_ratio_20d": round(float(r["vol_ratio_20d"]), 2) if pd.notna(r["vol_ratio_20d"]) else None,
                            "main_net_yi": round(float(r["main_net_cny"]) / 1e8, 2) if pd.notna(r.get("main_net_cny")) else None,
                            "matched_announcements_t0_t1": matched[:3],
                        }
                    )
                st_info["top_anomaly_days"] = anom_list
                st_info["announcements_count_6m"] = len(anns)

            st_info["snapshot"] = fetch_em_snapshot(secid)
            st_info["ok"] = True
        except Exception as exc:
            st_info["ok"] = False
            st_info["error"] = str(exc)

        summary["stocks"][code] = st_info
        time.sleep(0.2)

    (out_dir / "cn_watchlist_audit.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return summary


if __name__ == "__main__":
    res = collect_watchlist(Path("data/raw/cn_ashare"))
    print(json.dumps({k: v.get("window_6m") for k, v in res["stocks"].items()}, ensure_ascii=False, indent=2))
