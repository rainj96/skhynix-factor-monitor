"""Evidence-first data collectors for SK Hynix (KRX: 000660 / Nasdaq: SKHY).

Zero paid API keys, resilient to Yahoo 429 rate limits:
1. Naver fchart XML: 000660 OHLCV, 005930 (Samsung) close, KOSPI index close.
2. Naver Mobile JSON API (`/trend`): Exact daily Foreign, Institutional, Retail net buy/sell volume,
   foreign holding %, AND derived Other Corp (기타법인 = SK Hynix treasury buyback) net buy/sell volume.
3. Naver Mobile JSON API (`/integration`): Live valuation snapshot (PER, Forward PER, PBR, market cap, target price).
4. Naver World Stock JSON / Stooq CSV / yfinance: NVDA, MU, SKHY (Nasdaq ADR), ^SOX, USD/KRW.
5. Naver Stock News JSON + Google News RSS (via httpx timeout-safe fetch).
"""

from __future__ import annotations

import json
import re
import time
import urllib.parse
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import feedparser
import httpx
import numpy as np
import pandas as pd
import yfinance as yf

TICKER_KRX = "000660"

MOBILE_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) "
        "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.5 Mobile/15E148 Safari/604.1"
    ),
    "Referer": f"https://m.stock.naver.com/domestic/stock/{TICKER_KRX}/total",
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7",
}

DESKTOP_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36"
    ),
    "Referer": f"https://finance.naver.com/item/main.naver?code={TICKER_KRX}",
    "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7",
}


def _parse_int(val: Any) -> float:
    if val is None:
        return np.nan
    cleaned = re.sub(r"[^0-9\-]", "", str(val))
    if cleaned in ("", "-"):
        return np.nan
    return float(cleaned)


def _parse_pct(val: Any) -> float:
    if val is None:
        return np.nan
    cleaned = re.sub(r"[^0-9.\-]", "", str(val))
    if cleaned in ("", "-", "."):
        return np.nan
    return float(cleaned)


def fetch_naver_fchart(symbol: str, count: int = 240) -> pd.DataFrame:
    """Fetch daily OHLCV for a KRX ticker or index (e.g., 000660, 005930, KOSPI) from Naver fchart XML."""
    url = (
        f"https://fchart.stock.naver.com/sise.nhn"
        f"?symbol={symbol}&timeframe=day&count={count}&requestType=0"
    )
    with httpx.Client(headers=DESKTOP_HEADERS, timeout=20.0, follow_redirects=True) as client:
        resp = client.get(url)
        resp.raise_for_status()

    root = ET.fromstring(resp.text)
    rows = []
    for item in root.findall(".//item"):
        parts = item.attrib.get("data", "").split("|")
        if len(parts) < 6:
            continue
        date_str, o, h, l, c, v = parts[:6]
        rows.append(
            {
                "date": pd.to_datetime(date_str, format="%Y%m%d"),
                "open": float(o) if o != "null" else np.nan,
                "high": float(h) if h != "null" else np.nan,
                "low": float(l) if l != "null" else np.nan,
                "close": float(c) if c != "null" else np.nan,
                "volume": float(v) if v != "null" else np.nan,
            }
        )
    df = pd.DataFrame(rows).drop_duplicates("date").sort_values("date").reset_index(drop=True)
    return df


def fetch_naver_investor_flows_json(target_days: int = 150, page_size: int = 60) -> pd.DataFrame:
    """Fetch exact daily Foreign, Inst, Retail & Other Corp (buyback) net volume via bizdate cursor pagination."""
    rows: list[dict[str, Any]] = []
    seen_dates: set[str] = set()
    cursor_bizdate: str | None = None
    with httpx.Client(headers=MOBILE_HEADERS, timeout=15.0, follow_redirects=True) as client:
        for _ in range(6):
            url = f"https://m.stock.naver.com/api/stock/{TICKER_KRX}/trend?pageSize={page_size}"
            if cursor_bizdate:
                url += f"&bizdate={cursor_bizdate}"
            try:
                resp = client.get(url)
                resp.raise_for_status()
                payload = resp.json()
            except Exception:
                break
            if not isinstance(payload, list) or not payload:
                break
            added = 0
            oldest_bd = None
            for rec in payload:
                bd = str(rec.get("bizdate") or "")
                if not re.match(r"^\d{8}$", bd):
                    continue
                oldest_bd = bd if oldest_bd is None or bd < oldest_bd else oldest_bd
                if bd in seen_dates:
                    continue
                seen_dates.add(bd)
                f_q = _parse_int(rec.get("foreignerPureBuyQuant"))
                i_q = _parse_int(rec.get("organPureBuyQuant"))
                r_q = _parse_int(rec.get("individualPureBuyQuant"))
                other_q = -(
                    (0.0 if np.isnan(f_q) else f_q)
                    + (0.0 if np.isnan(i_q) else i_q)
                    + (0.0 if np.isnan(r_q) else r_q)
                )
                rows.append(
                    {
                        "date": pd.to_datetime(bd, format="%Y%m%d"),
                        "trend_close": _parse_int(rec.get("closePrice")),
                        "trend_volume": _parse_int(rec.get("accumulatedTradingVolume")),
                        "foreign_net_vol": f_q,
                        "inst_net_vol": i_q,
                        "retail_net_vol": r_q,
                        "other_corp_net_vol": other_q,
                        "foreign_hold_pct": _parse_pct(rec.get("foreignerHoldRatio")),
                    }
                )
                added += 1
            if added == 0 or len(rows) >= target_days or not oldest_bd:
                break
            # Step 1 calendar day before oldest_bd for next page
            prev_day = (pd.to_datetime(oldest_bd, format="%Y%m%d") - timedelta(days=1)).strftime("%Y%m%d")
            cursor_bizdate = prev_day
            time.sleep(0.1)

    if not rows:
        return pd.DataFrame()
    return pd.DataFrame(rows).drop_duplicates("date").sort_values("date").reset_index(drop=True)


def fetch_naver_integration_snapshot() -> dict[str, Any]:
    """Fetch valuation & consensus snapshot from Naver mobile JSON API."""
    url = f"https://m.stock.naver.com/api/stock/{TICKER_KRX}/integration"
    try:
        with httpx.Client(headers=MOBILE_HEADERS, timeout=20.0, follow_redirects=True) as client:
            resp = client.get(url)
            resp.raise_for_status()
            data = resp.json()
        total_infos = {item.get("code"): item.get("value") for item in data.get("totalInfos", [])}
        consensus = data.get("consensusInfo") or {}
        return {
            "fetched_at_utc": datetime.now(timezone.utc).isoformat(),
            "stock_name": data.get("stockName"),
            "total_infos": total_infos,
            "consensus": consensus,
            "deal_trend_latest": (data.get("dealTrendInfos") or [])[:10],
            "source": url,
        }
    except Exception as exc:
        return {"error": str(exc), "source": url}


def fetch_naver_world_stock(reuters_code: str, days: int = 300) -> pd.Series:
    """Fetch daily closes for US stocks/ADRs via Naver World Stock chart JSON (zero Yahoo 429 risk)."""
    end_dt = datetime.now(timezone.utc) + timedelta(days=1)
    start_dt = end_dt - timedelta(days=days)
    url = (
        f"https://api.stock.naver.com/chart/foreign/item/{reuters_code}/day"
        f"?startDateTime={start_dt.strftime('%Y%m%d')}0000&endDateTime={end_dt.strftime('%Y%m%d')}2359"
    )
    with httpx.Client(headers=MOBILE_HEADERS, timeout=20.0, follow_redirects=True) as client:
        resp = client.get(url)
        resp.raise_for_status()
        data = resp.json()
    if not isinstance(data, list) or not data:
        return pd.Series(dtype="float64")
    dates = []
    closes = []
    for row in data:
        d = row.get("localDate")
        c = row.get("closePrice")
        if d and c is not None:
            dates.append(pd.to_datetime(str(d), format="%Y%m%d"))
            closes.append(float(c))
    s = pd.Series(closes, index=dates).sort_index()
    return s[~s.index.duplicated(keep="last")]


def fetch_stooq_close(stooq_symbol: str) -> pd.Series:
    """Fallback daily close fetcher from Stooq CSV."""
    url = f"https://stooq.com/q/d/l/?s={stooq_symbol}&i=d"
    with httpx.Client(headers=DESKTOP_HEADERS, timeout=20.0, follow_redirects=True) as client:
        resp = client.get(url)
        resp.raise_for_status()
    from io import StringIO
    df = pd.read_csv(StringIO(resp.text))
    if df.empty or "Date" not in df.columns or "Close" not in df.columns:
        return pd.Series(dtype="float64")
    df["Date"] = pd.to_datetime(df["Date"])
    s = df.set_index("Date")["Close"].astype(float).sort_index()
    return s.tail(260)


def fetch_naver_world_index(symbol: str, days: int = 300) -> pd.Series:
    """Fetch daily closes for global indices (e.g., .SOX) from Naver World Index chart API."""
    end_dt = datetime.now(timezone.utc) + timedelta(days=1)
    start_dt = end_dt - timedelta(days=days)
    url = (
        f"https://api.stock.naver.com/chart/foreign/index/{symbol}/day"
        f"?startDateTime={start_dt.strftime('%Y%m%d')}0000&endDateTime={end_dt.strftime('%Y%m%d')}2359"
    )
    with httpx.Client(headers=MOBILE_HEADERS, timeout=15.0, follow_redirects=True) as client:
        resp = client.get(url)
        resp.raise_for_status()
        data = resp.json()
    if not isinstance(data, list) or not data:
        return pd.Series(dtype="float64")
    dates, closes = [], []
    for row in data:
        d, c = row.get("localDate"), row.get("closePrice")
        if d and c is not None:
            dates.append(pd.to_datetime(str(d), format="%Y%m%d"))
            closes.append(float(c))
    s = pd.Series(closes, index=dates).sort_index()
    return s[~s.index.duplicated(keep="last")]


def fetch_naver_usdkrw(pages: int = 18) -> pd.Series:
    """Fetch daily USD/KRW exchange rate from Naver Market Index API (zero Yahoo 429)."""
    dates, closes = [], []
    with httpx.Client(headers=MOBILE_HEADERS, timeout=15.0, follow_redirects=True) as client:
        for page in range(1, pages + 1):
            url = f"https://m.stock.naver.com/front-api/marketIndex/prices?category=exchange&reutersCode=FX_USDKRW&page={page}"
            try:
                resp = client.get(url)
                resp.raise_for_status()
                items = (resp.json() or {}).get("result") or []
            except Exception:
                break
            if not items:
                break
            for it in items:
                dt_str = str(it.get("localTradedAt") or "")[:10]
                px = _parse_pct(it.get("closePrice"))
                if re.match(r"^\d{4}-\d{2}-\d{2}$", dt_str) and not np.isnan(px):
                    dates.append(pd.to_datetime(dt_str))
                    closes.append(px)
            time.sleep(0.05)
    if not dates:
        return pd.Series(dtype="float64")
    s = pd.Series(closes, index=dates).sort_index()
    return s[~s.index.duplicated(keep="last")]


def fetch_peers_resilient(days: int = 300) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Fetch cross-asset peers using 100% rate-limit-free Naver APIs + Stooq fallback."""
    close_dict: dict[str, pd.Series] = {}
    provenance: dict[str, str] = {}

    # 1. Korean peers from Naver fchart
    for label, sym in [("Samsung", "005930"), ("KOSPI", "KOSPI")]:
        try:
            df_k = fetch_naver_fchart(sym, count=240)
            if not df_k.empty:
                close_dict[label] = df_k.set_index("date")["close"]
                provenance[label] = f"naver_fchart:{sym}"
        except Exception:
            pass

    # 2. US equities & SKHY ADR from Naver World Stock API -> fallback Stooq
    us_map = [
        ("SKHY_ADR", "SKHY.O", "skhy.us"),
        ("NVDA", "NVDA.O", "nvda.us"),
        ("MU", "MU.O", "mu.us"),
    ]
    for label, naver_code, stooq_code in us_map:
        loaded = False
        try:
            s = fetch_naver_world_stock(naver_code, days=days)
            if len(s) >= 10:
                close_dict[label] = s
                provenance[label] = f"naver_world:{naver_code}"
                loaded = True
        except Exception:
            pass
        if not loaded:
            try:
                s = fetch_stooq_close(stooq_code)
                if len(s) >= 10:
                    close_dict[label] = s
                    provenance[label] = f"stooq:{stooq_code}"
            except Exception:
                pass
        time.sleep(0.1)

    # 3. PHLX Semiconductor Index (.SOX) from Naver World Index API
    try:
        s_sox = fetch_naver_world_index(".SOX", days=days)
        if len(s_sox) >= 10:
            close_dict["SOX"] = s_sox
            provenance["SOX"] = "naver_world_index:.SOX"
    except Exception:
        pass

    # 4. USD/KRW FX from Naver Market Index API
    try:
        s_fx = fetch_naver_usdkrw(pages=18)
        if len(s_fx) >= 10:
            close_dict["USDKRW"] = s_fx
            provenance["USDKRW"] = "naver_fx:FX_USDKRW"
    except Exception:
        pass

    peers_df = pd.DataFrame(close_dict)
    peers_df.index.name = "date"
    peers_df = peers_df.sort_index().reset_index()
    return peers_df, {"tickers_loaded": list(close_dict.keys()), "provenance": provenance}


CATEGORY_RULES = {
    "Policy/Geopolitics": [
        "export", "tariff", "chips act", "k-chips", "veu", "wuxi", "dalian", "china", "sanction",
        "washington", "commerce", "customs", "subsidy", "policy", "match act", "301", "232",
        "관세", "수출통제", "수출규제", "미국", "중국", "우시", "다롄", "정부", "정책", "보조금",
        "k칩스", "세액공제", "반도체특별법", "통상", "규제", "허가",
    ],
    "HBM/AI/Nvidia": [
        "hbm", "hbm3e", "hbm4", "nvidia", "rubin", "blackwell", "ai", "dram", "ddr5", "nand",
        "essd", "엔비디아", "인공지능", "고대역폭", "메모리", "서버", "d램", "낸드",
    ],
    "Earnings/Financials": [
        "earnings", "revenue", "operating profit", "margin", "quarter", "q1", "q2", "q3", "q4",
        "guidance", "dividend", "buyback", "실적", "매출", "영업이익", "배당", "자사주", "컨센서스", "소각",
    ],
    "CapEx/Supply": [
        "yongin", "cheongju", "m15x", "m17", "fab", "capex", "investment", "indiana", "capacity",
        "용인", "청주", "투자", "증설", "공장", "클러스터", "착공", "생산능력", "인디애나",
    ],
    "Flows/Ratings": [
        "foreign", "institutional", "target price", "upgrade", "downgrade", "short", "volume", "adr", "skhy",
        "외국인", "기관", "순매수", "순매도", "목표주가", "투자의견", "거래량", "수급", "공매도", "나스닥",
    ],
    "Competitor": [
        "samsung", "micron", "cxmt", "ymtc", "tsmc", "삼성전자", "마이크론", "경쟁", "창신",
    ],
}

POSITIVE_KEYWORDS = [
    "record", "beat", "surge", "rally", "expand", "growth", "profit", "buyback", "dividend",
    "booked", "mass production", "hbm4", "upgrade", "strong", "rebound", "inflow",
    "역대 최대", "호실적", "상향", "순매수", "급등", "양산", "자사주", "배당", "강세", "수혜",
    "증설", "독주", "반등", "상승", "돌파", "최대", "신고가",
]

NEGATIVE_KEYWORDS = [
    "control", "restrict", "ban", "tariff", "revoke", "veu", "probe", "lawsuit", "slump", "drop",
    "plunge", "sell-off", "outflow", "cut", "downgrade", "oversupply", "peak", "warning", "delay",
    "slide", "fall", "curb", "curbs", "sanction", "crackdown",
    "규제", "통제", "관세", "취소", "하락", "급락", "순매도", "우려", "피크아웃", "하향",
    "리스크", "위축", "차질", "매도", "충격", "약세", "이탈", "제재", "불확실",
]


def classify_news_item(title: str) -> tuple[str, str, list[str]]:
    low = (title or "").lower()
    cat_scores: dict[str, int] = {}
    matched_terms: list[str] = []
    for cat, kws in CATEGORY_RULES.items():
        hits = [kw for kw in kws if kw in low]
        if hits:
            cat_scores[cat] = len(hits)
            matched_terms.extend(hits[:3])
    category = max(cat_scores, key=cat_scores.get) if cat_scores else "General"

    pos_hits = [kw for kw in POSITIVE_KEYWORDS if kw in low]
    neg_hits = [kw for kw in NEGATIVE_KEYWORDS if kw in low]
    if len(pos_hits) > len(neg_hits):
        tone = "Positive"
    elif len(neg_hits) > len(pos_hits):
        tone = "Negative"
    elif pos_hits and neg_hits:
        tone = "Mixed"
    else:
        tone = "Neutral"
    return category, tone, sorted(set(matched_terms))


def fetch_news_items() -> list[dict[str, Any]]:
    """Fetch KR & EN news via timeout-safe httpx from Naver Stock News JSON + Google News RSS."""
    items: list[dict[str, Any]] = []
    seen_titles: set[str] = set()

    with httpx.Client(headers=MOBILE_HEADERS, timeout=12.0, follow_redirects=True) as client:
        # 1. Naver mobile stock news JSON (2 pages = up to ~60 KR articles)
        for page in (1, 2):
            try:
                url = f"https://m.stock.naver.com/api/news/stock/{TICKER_KRX}?pageSize=30&page={page}"
                resp = client.get(url)
                if resp.status_code != 200:
                    continue
                payload = resp.json()
                for cluster in payload if isinstance(payload, list) else []:
                    for art in cluster.get("items", []):
                        title = (art.get("title") or "").strip()
                        norm = re.sub(r"\s+", " ", title.lower())
                        if not title or norm in seen_titles:
                            continue
                        seen_titles.add(norm)
                        dt_raw = str(art.get("datetime") or "")
                        try:
                            pub_dt = (
                                pd.to_datetime(dt_raw[:12], format="%Y%m%d%H%M")
                                .tz_localize("Asia/Seoul")
                                .tz_convert("UTC")
                                .isoformat()
                            )
                        except Exception:
                            pub_dt = dt_raw
                        category, tone, matched = classify_news_item(title)
                        items.append(
                            {
                                "published_utc": pub_dt,
                                "source_feed": "NaverStockNews",
                                "publisher": art.get("officeName", ""),
                                "title": title,
                                "link": f"https://n.news.naver.com/mnews/article/{art.get('officeId','')}/{art.get('articleId','')}",
                                "category": category,
                                "tone": tone,
                                "matched_keywords": matched,
                            }
                        )
            except Exception:
                continue

        # 2. Google News RSS (KR + EN, strict 5s timeout so geo-blocks never hang CI)
        rss_queries = [
            ("GoogleNews-KR", "https://news.google.com/rss/search?q=" + urllib.parse.quote("SK하이닉스") + "&hl=ko&gl=KR&ceid=KR:ko"),
            ("GoogleNews-EN", "https://news.google.com/rss/search?q=" + urllib.parse.quote('"SK Hynix"') + "&hl=en-US&gl=US&ceid=US:en"),
            ("GoogleNews-Policy", "https://news.google.com/rss/search?q=" + urllib.parse.quote('"SK Hynix" (export OR tariff OR China OR HBM OR Nvidia)') + "&hl=en-US&gl=US&ceid=US:en"),
        ]
        for feed_name, url in rss_queries:
            try:
                resp = client.get(url, headers=DESKTOP_HEADERS, timeout=5.0)
                if resp.status_code != 200:
                    continue
                parsed = feedparser.parse(resp.text)
                for entry in parsed.entries[:25]:
                    title = (entry.get("title") or "").strip()
                    norm = re.sub(r"\s+", " ", title.lower())
                    if not title or norm in seen_titles:
                        continue
                    seen_titles.add(norm)
                    pub = entry.get("published") or entry.get("updated") or ""
                    try:
                        pub_dt = pd.to_datetime(pub, utc=True).isoformat()
                    except Exception:
                        pub_dt = pub
                    category, tone, matched = classify_news_item(title)
                    items.append(
                        {
                            "published_utc": pub_dt,
                            "source_feed": feed_name,
                            "publisher": (entry.get("source") or {}).get("title", ""),
                            "title": title,
                            "link": entry.get("link", ""),
                            "category": category,
                            "tone": tone,
                            "matched_keywords": matched,
                        }
                    )
            except Exception:
                continue

    items.sort(key=lambda x: x.get("published_utc", ""), reverse=True)
    return items


def collect_all(out_dir: Path) -> dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    audit: dict[str, Any] = {
        "collected_at_utc": datetime.now(timezone.utc).isoformat(),
        "sources": {},
    }

    # 1. Naver OHLCV (fchart XML)
    try:
        naver_ohlcv = fetch_naver_fchart(TICKER_KRX, count=240)
        naver_ohlcv.to_csv(out_dir / "skhynix_ohlcv_naver.csv", index=False)
        audit["sources"]["naver_ohlcv"] = {
            "ok": True,
            "rows": len(naver_ohlcv),
            "start": str(naver_ohlcv["date"].min().date()),
            "end": str(naver_ohlcv["date"].max().date()),
            "latest_close_krw": float(naver_ohlcv["close"].iloc[-1]),
        }
    except Exception as exc:
        naver_ohlcv = pd.DataFrame()
        audit["sources"]["naver_ohlcv"] = {"ok": False, "error": str(exc)}

    # 2. Naver Mobile JSON 4-Player Investor Flows (Foreign, Inst, Retail, Other Corp/Buyback)
    try:
        flows = fetch_naver_investor_flows_json(target_days=150, page_size=60)
        flows.to_csv(out_dir / "skhynix_investor_flows.csv", index=False)
        audit["sources"]["naver_flows_json"] = {
            "ok": not flows.empty,
            "rows": len(flows),
            "start": str(flows["date"].min().date()) if not flows.empty else None,
            "end": str(flows["date"].max().date()) if not flows.empty else None,
        }
        # Cross-verify fchart close vs trend_close on overlapping dates
        if not naver_ohlcv.empty and not flows.empty:
            m = pd.merge(naver_ohlcv[["date", "close"]], flows[["date", "trend_close"]], on="date", how="inner")
            if not m.empty:
                max_diff = float(((m["close"] - m["trend_close"]).abs() / m["close"]).max())
                audit["cross_check_fchart_vs_trend"] = {
                    "overlap_days": len(m),
                    "max_relative_close_diff": round(max_diff, 6),
                    "latest_fchart_close": float(m["close"].iloc[-1]),
                    "latest_trend_close": float(m["trend_close"].iloc[-1]),
                }
    except Exception as exc:
        audit["sources"]["naver_flows_json"] = {"ok": False, "error": str(exc)}

    # 3. Naver Integration Valuation Snapshot
    snapshot = fetch_naver_integration_snapshot()
    (out_dir / "skhynix_snapshot.json").write_text(json.dumps(snapshot, ensure_ascii=False, indent=2), encoding="utf-8")
    audit["sources"]["naver_snapshot"] = {"ok": "error" not in snapshot}

    # 4. Cross-Asset Peers & SKHY Nasdaq ADR
    try:
        peers_df, peer_meta = fetch_peers_resilient(days=300)
        peers_df.to_csv(out_dir / "peers_close.csv", index=False)
        audit["sources"]["peers"] = {"ok": not peers_df.empty, **peer_meta}
    except Exception as exc:
        audit["sources"]["peers"] = {"ok": False, "error": str(exc)}

    # 5. News items
    news = fetch_news_items()
    (out_dir / "skhynix_news.json").write_text(json.dumps(news, ensure_ascii=False, indent=2), encoding="utf-8")
    audit["sources"]["news"] = {"ok": len(news) > 0, "count": len(news)}

    (out_dir / "collection_audit.json").write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
    return audit


if __name__ == "__main__":
    result = collect_all(Path("data/raw"))
    print(json.dumps(result, ensure_ascii=False, indent=2))
