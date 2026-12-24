"""Zero-Auth Official Macro Liquidity & Volatility Guardrail.

Uses 100% public, zero-API-key official US government & exchange endpoints:
1. FRED public CSV (`fredgraph.csv`): `DFII10` (10Y Real Yield), `T10Y2Y` (10Y-2Y Spread), `WALCL` (Fed Assets).
2. US Treasury FiscalData API: Daily Treasury Statement (`operating_cash_balance` -> TGA liquidity drain/injection).
3. Cboe Global Markets official CSV (`VIX_History.csv`): VIX close & historical percentile since 1990.
"""

from __future__ import annotations

import io
from datetime import datetime, timezone
from typing import Any

import httpx
import pandas as pd

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36"
    )
}


def fetch_fred_series(series_id: str) -> dict[str, Any]:
    url = f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={series_id}"
    try:
        with httpx.Client(headers=HEADERS, timeout=15.0, follow_redirects=True) as client:
            resp = client.get(url)
            resp.raise_for_status()
        df = pd.read_csv(io.StringIO(resp.text))
        date_col, val_col = df.columns[0], df.columns[1]
        df[val_col] = pd.to_numeric(df[val_col], errors="coerce")
        df = df.dropna(subset=[val_col]).tail(60).reset_index(drop=True)
        if df.empty:
            return {"ok": False, "error": "empty series"}
        latest = float(df[val_col].iloc[-1])
        prev5 = float(df[val_col].iloc[-6]) if len(df) >= 6 else float(df[val_col].iloc[0])
        return {
            "ok": True,
            "date": str(df[date_col].iloc[-1])[:10],
            "latest": round(latest, 3),
            "chg_5obs": round(latest - prev5, 3),
        }
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def fetch_treasury_tga() -> dict[str, Any]:
    """Fetch Daily Treasury General Account (TGA) closing/opening balance from FiscalData API."""
    url = "https://api.fiscaldata.treasury.gov/services/api/fiscal_service/v1/accounting/dts/operating_cash_balance"
    params = {"sort": "-record_date", "page[size]": "40"}
    try:
        with httpx.Client(headers=HEADERS, timeout=15.0, follow_redirects=True) as client:
            resp = client.get(url, params=params)
            resp.raise_for_status()
            rows = resp.json().get("data") or []
        tga_rows = [
            r for r in rows
            if "Treasury General Account" in str(r.get("account_type") or "")
        ]
        if not tga_rows:
            return {"ok": False, "error": "no TGA rows"}
        # Post-2022 DTS uses open_today_bal as prior-day closing balance
        vals = []
        for r in tga_rows:
            bal = r.get("close_today_bal") if r.get("close_today_bal") not in (None, "null") else r.get("open_today_bal")
            if bal not in (None, "null"):
                vals.append((str(r["record_date"])[:10], float(bal) / 1000.0))  # million -> billion USD
        if not vals:
            return {"ok": False, "error": "no numeric TGA values"}
        latest_dt, latest_bn = vals[0]
        prev5_bn = vals[min(4, len(vals) - 1)][1]
        return {
            "ok": True,
            "date": latest_dt,
            "tga_bn_usd": round(latest_bn, 1),
            "chg_5d_bn_usd": round(latest_bn - prev5_bn, 1),
        }
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def fetch_cboe_vix() -> dict[str, Any]:
    """Fetch Cboe VIX daily history since 1990 and compute historical percentile."""
    url = "https://cdn.cboe.com/api/global/us_indices/daily_prices/VIX_History.csv"
    try:
        with httpx.Client(headers=HEADERS, timeout=15.0, follow_redirects=True) as client:
            resp = client.get(url)
            resp.raise_for_status()
        df = pd.read_csv(io.StringIO(resp.text))
        df["CLOSE"] = pd.to_numeric(df["CLOSE"], errors="coerce")
        df = df.dropna(subset=["CLOSE"]).reset_index(drop=True)
        if df.empty:
            return {"ok": False, "error": "empty VIX history"}
        latest = float(df["CLOSE"].iloc[-1])
        prev5 = float(df["CLOSE"].iloc[-6]) if len(df) >= 6 else latest
        pct_rank_all = float((df["CLOSE"] <= latest).mean() * 100.0)
        pct_rank_1y = float((df["CLOSE"].tail(252) <= latest).mean() * 100.0)
        return {
            "ok": True,
            "date": str(df["DATE"].iloc[-1]),
            "vix_close": round(latest, 2),
            "chg_5d": round(latest - prev5, 2),
            "pct_rank_since_1990": round(pct_rank_all, 1),
            "pct_rank_1y": round(pct_rank_1y, 1),
        }
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def collect_macro_guardrail() -> dict[str, Any]:
    vix = fetch_cboe_vix()
    real_yield = fetch_fred_series("DFII10")
    spread_10_2 = fetch_fred_series("T10Y2Y")
    walcl = fetch_fred_series("WALCL")
    tga = fetch_treasury_tga()

    warnings: list[str] = []
    risk_pts = 0
    if vix.get("ok"):
        if vix["vix_close"] >= 25.0 or vix["pct_rank_since_1990"] >= 85.0:
            risk_pts += 2
            warnings.append(f"VIX偏高({vix['vix_close']}, 1990年以来{vix['pct_rank_since_1990']}%分位)")
        elif vix["vix_close"] >= 20.0:
            risk_pts += 1
            warnings.append(f"VIX温和抬升({vix['vix_close']})")

    if real_yield.get("ok") and real_yield["chg_5obs"] >= 0.15:
        risk_pts += 1
        warnings.append(f"10Y实际利率5日急升({real_yield['chg_5obs']:+.2f}%)")

    if tga.get("ok") and tga["chg_5d_bn_usd"] >= 50.0:
        risk_pts += 1
        warnings.append(f"财政部TGA 5日抽水 +{tga['chg_5d_bn_usd']}B USD")

    if risk_pts >= 2:
        light = "🔴 宏观风控红灯：海外波动率/流动性收紧，禁止加仓 07709.HK"
    elif risk_pts == 1:
        light = "🟡 宏观风控黄灯：利率/波动率边际承压，07709 严控仓位≤3成"
    else:
        light = "🟢 宏观风控绿灯：VIX与美元流动性平稳，无系统性抽水警报"

    return {
        "collected_at_utc": datetime.now(timezone.utc).isoformat(),
        "macro_light": light,
        "warnings": warnings,
        "cboe_vix": vix,
        "fred_dfii10_real_yield": real_yield,
        "fred_t10y2y_spread": spread_10_2,
        "fred_walcl_assets_mn": walcl,
        "treasury_tga": tga,
    }


if __name__ == "__main__":
    import json
    print(json.dumps(collect_macro_guardrail(), ensure_ascii=False, indent=2))
