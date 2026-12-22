"""Generate ultra-readable Chinese interactive HTML dashboard (GitHub Pages ready) & Markdown daily review."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots


def _fmt_krw(v: Any) -> str:
    if v is None or pd.isna(v):
        return "N/A"
    return f"₩{v:,.0f}"


def _fmt_pct(v: Any, signed: bool = True) -> str:
    if v is None or pd.isna(v):
        return "N/A"
    return f"{v:+.2f}%" if signed else f"{v:.2f}%"


def _fmt_t(v: Any, unit: str = "万亿") -> str:
    if v is None or pd.isna(v):
        return "N/A"
    return f"{v:+.2f}{unit}"


def build_price_volume_event_chart(df6: pd.DataFrame, events: list[dict[str, Any]]) -> str:
    fig = make_subplots(
        rows=2,
        cols=1,
        shared_xaxes=True,
        vertical_spacing=0.06,
        row_heights=[0.72, 0.28],
        subplot_titles=("SK海力士 (000660.KS) 近半年股价、均线、回购护盘期与重大事件实证标注", "日成交量与放量异动 (绿色=放量上涨，红色=放量下跌)"),
    )

    # Buyback shading regions (1st: Aug 20 - Oct 21; 2nd: Oct 29 - Dec 18)
    buyback_spans = [
        ("2026-08-20", "2026-10-21", "首轮40万亿回购护盘期"),
        ("2026-10-29", "2026-12-18", "二轮20万亿回购护盘期"),
    ]
    dmin, dmax = str(df6["date"].min().date()), str(df6["date"].max().date())
    for start, end, label in buyback_spans:
        if end >= dmin and start <= dmax:
            fig.add_vrect(
                x0=max(start, dmin),
                x1=min(end, dmax),
                fillcolor="rgba(16, 185, 129, 0.09)",
                line_width=0,
                row=1,
                col=1,
                annotation_text=label,
                annotation_position="top left",
                annotation_font_size=10,
                annotation_font_color="#047857",
            )

    # Candlestick
    fig.add_trace(
        go.Candlestick(
            x=df6["date"],
            open=df6["open"],
            high=df6["high"],
            low=df6["low"],
            close=df6["close"],
            name="KRX日K线",
            increasing_line_color="#dc2626",
            decreasing_line_color="#2563eb",
        ),
        row=1,
        col=1,
    )

    # MA20 & MA60
    fig.add_trace(
        go.Scatter(x=df6["date"], y=df6["ma20"], name="MA20 (月线)", line=dict(color="#f59e0b", width=1.8)),
        row=1,
        col=1,
    )
    fig.add_trace(
        go.Scatter(x=df6["date"], y=df6["ma60"], name="MA60 (季线)", line=dict(color="#7c3aed", width=1.8, dash="dot")),
        row=1,
        col=1,
    )

    # Event markers (select high-impact ones to keep chart uncluttered)
    ev_x, ev_y, ev_text, ev_colors = [], [], [], []
    color_map = {"Positive": "#059669", "Negative": "#dc2626", "Mixed": "#d97706"}
    for ev in events:
        if ev.get("trading_date") and ev.get("close_krw"):
            ev_x.append(ev["trading_date"])
            ev_y.append(ev["close_krw"])
            ev_text.append(
                f"<b>{ev['trading_date']} | {ev['category']}</b><br>{ev['title']}<br>"
                f"T0: {_fmt_pct(ev.get('t0_ret_pct'))} | T+5: {_fmt_pct(ev.get('t_plus_5d_pct'))} | 放量: {ev.get('vol_ratio_20d','N/A')}x"
            )
            ev_colors.append(color_map.get(ev.get("direction", "Mixed"), "#475569"))

    if ev_x:
        fig.add_trace(
            go.Scatter(
                x=ev_x,
                y=ev_y,
                mode="markers",
                name="实锤政策/财报/回购事件",
                marker=dict(size=10, color=ev_colors, symbol="diamond", line=dict(color="#ffffff", width=1.5)),
                hovertemplate="%{text}<extra></extra>",
                text=ev_text,
            ),
            row=1,
            col=1,
        )

    # Volume bars colored by surge type
    vol_colors = []
    for _, r in df6.iterrows():
        st = r.get("surge_type", "Normal")
        if st == "Up-Volume Surge":
            vol_colors.append("#dc2626")  # Asia convention: red up
        elif st == "Down-Volume Surge":
            vol_colors.append("#2563eb")  # blue down surge
        else:
            vol_colors.append("#cbd5e1")

    fig.add_trace(
        go.Bar(
            x=df6["date"],
            y=df6["volume"],
            name="日成交量(股)",
            marker_color=vol_colors,
            hovertemplate="日期: %{x|%Y-%m-%d}<br>成交量: %{y:,.0f}股<extra></extra>",
        ),
        row=2,
        col=1,
    )
    fig.add_trace(
        go.Scatter(x=df6["date"], y=df6["vol_ma20"], name="20日均量", line=dict(color="#0f172a", width=1.4)),
        row=2,
        col=1,
    )

    fig.update_layout(
        height=640,
        template="plotly_white",
        xaxis_rangeslider_visible=False,
        legend=dict(orientation="h", yanchor="bottom", y=1.03, xanchor="left", x=0),
        margin=dict(l=60, r=30, t=70, b=30),
        hovermode="x unified",
    )
    fig.update_yaxes(title_text="股价 (KRW)", tickformat=",", row=1, col=1)
    fig.update_yaxes(title_text="成交量 (股)", tickformat=",", row=2, col=1)
    return fig.to_html(full_html=False, include_plotlyjs=False)


def build_investor_flow_chart(df6: pd.DataFrame) -> str:
    if "foreign_cum_6m_t" not in df6.columns or df6["foreign_net_krw_b"].isna().all():
        return "<p class='muted'>暂无外资/机构筹码数据。</p>"

    fig = make_subplots(
        rows=2,
        cols=1,
        shared_xaxes=True,
        vertical_spacing=0.08,
        row_heights=[0.55, 0.45],
        specs=[[{"secondary_y": True}], [{"secondary_y": False}]],
        subplot_titles=(
            "近半年四方累计资金博弈：外资(红) vs 其他法人/公司回购(绿) vs 散户(橙) vs 机构(蓝) + 外资持股比例",
            "每日外资(红/蓝) vs 其他法人/公司回购(绿) 净买入金额 (十亿韩元)",
        ),
    )

    fig.add_trace(
        go.Scatter(
            x=df6["date"],
            y=df6["foreign_cum_6m_t"],
            name="外资累计净买入(万亿韩元)",
            line=dict(color="#dc2626", width=2.4),
        ),
        row=1,
        col=1,
        secondary_y=False,
    )
    fig.add_trace(
        go.Scatter(
            x=df6["date"],
            y=df6["inst_cum_6m_t"],
            name="机构累计净买入(万亿韩元)",
            line=dict(color="#2563eb", width=2.0),
        ),
        row=1,
        col=1,
        secondary_y=False,
    )
    if "other_corp_cum_6m_t" in df6.columns:
        fig.add_trace(
            go.Scatter(
                x=df6["date"],
                y=df6["other_corp_cum_6m_t"],
                name="其他法人/公司回购累计(万亿韩元)",
                line=dict(color="#059669", width=2.4),
            ),
            row=1,
            col=1,
            secondary_y=False,
        )
    if "retail_cum_6m_t" in df6.columns:
        fig.add_trace(
            go.Scatter(
                x=df6["date"],
                y=df6["retail_cum_6m_t"],
                name="散户累计净买入(万亿韩元)",
                line=dict(color="#f59e0b", width=1.8, dash="dash"),
            ),
            row=1,
            col=1,
            secondary_y=False,
        )
    if "foreign_hold_pct" in df6.columns and df6["foreign_hold_pct"].notna().any():
        fig.add_trace(
            go.Scatter(
                x=df6["date"],
                y=df6["foreign_hold_pct"],
                name="外资持股比例 (%)",
                line=dict(color="#7c3aed", width=1.8, dash="dot"),
            ),
            row=1,
            col=1,
            secondary_y=True,
        )

    bar_colors = ["#dc2626" if (pd.notna(v) and v >= 0) else "#2563eb" for v in df6["foreign_net_krw_b"]]
    fig.add_trace(
        go.Bar(
            x=df6["date"],
            y=df6["foreign_net_krw_b"],
            name="外资日净买入(十亿韩元)",
            marker_color=bar_colors,
        ),
        row=2,
        col=1,
    )
    if "other_corp_net_krw_b" in df6.columns:
        fig.add_trace(
            go.Bar(
                x=df6["date"],
                y=df6["other_corp_net_krw_b"],
                name="其他法人/公司回购日净买入(十亿韩元)",
                marker_color="rgba(5, 150, 105, 0.72)",
            ),
            row=2,
            col=1,
        )

    fig.update_layout(
        height=560,
        template="plotly_white",
        legend=dict(orientation="h", yanchor="bottom", y=1.04, xanchor="left", x=0),
        margin=dict(l=60, r=60, t=70, b=30),
        hovermode="x unified",
    )
    fig.update_yaxes(title_text="累计净买入 (万亿韩元)", row=1, col=1, secondary_y=False)
    fig.update_yaxes(title_text="外资持股比例 (%)", row=1, col=1, secondary_y=True)
    fig.update_yaxes(title_text="十亿韩元 (B KRW)", row=2, col=1)
    return fig.to_html(full_html=False, include_plotlyjs=False)


def build_cross_asset_adr_chart(df6: pd.DataFrame) -> str:
    fig = make_subplots(
        rows=2,
        cols=1,
        shared_xaxes=True,
        vertical_spacing=0.09,
        row_heights=[0.55, 0.45],
        subplot_titles=(
            "近半年相对走势归一化 (起点=100)：SK海力士 vs 三星电子 vs KOSPI vs 费城半导体(SOX) vs 英伟达",
            "纳斯达克 SKHY ADR 对 KRX 普通股溢价率 (%) — 揭示跨市场套利压制",
        ),
    )

    series_cfg = [
        ("close", "SK海力士 (000660)", "#0f172a", 2.6),
        ("Samsung", "三星电子 (005930)", "#2563eb", 1.8),
        ("KOSPI", "韩国KOSPI", "#64748b", 1.6),
        ("SOX", "费城半导体 (SOX)", "#d97706", 1.8),
        ("NVDA", "英伟达 (NVDA)", "#059669", 1.8),
    ]
    for col, label, color, width in series_cfg:
        if col in df6.columns and df6[col].notna().sum() > 5:
            first_valid = df6[col].dropna().iloc[0]
            norm = df6[col] / first_valid * 100.0
            fig.add_trace(
                go.Scatter(x=df6["date"], y=norm, name=label, line=dict(color=color, width=width)),
                row=1,
                col=1,
            )

    if "adr_premium_pct" in df6.columns and df6["adr_premium_pct"].notna().sum() > 3:
        fig.add_trace(
            go.Scatter(
                x=df6["date"],
                y=df6["adr_premium_pct"],
                name="SKHY ADR 溢价率 (%)",
                fill="tozeroy",
                line=dict(color="#9333ea", width=2.0),
                fillcolor="rgba(147, 51, 234, 0.14)",
            ),
            row=2,
            col=1,
        )
        fig.add_hline(y=0, line_dash="dash", line_color="#64748b", row=2, col=1)

    fig.update_layout(
        height=540,
        template="plotly_white",
        legend=dict(orientation="h", yanchor="bottom", y=1.04, xanchor="left", x=0),
        margin=dict(l=60, r=30, t=70, b=30),
        hovermode="x unified",
    )
    fig.update_yaxes(title_text="归一化指数 (起点=100)", row=1, col=1)
    fig.update_yaxes(title_text="ADR溢价率 (%)", row=2, col=1)
    return fig.to_html(full_html=False, include_plotlyjs=False)


def build_factor_ic_and_pillars_chart(summary: dict[str, Any]) -> str:
    ic_rows = [r for r in summary.get("factor_ic", []) if r.get("ic_5d") is not None]
    ic_rows.sort(key=lambda x: abs(x.get("ic_5d") or 0), reverse=True)

    pillars = summary["tactical_score"]["pillars"]
    pillar_labels = [
        ("趋势与均线结构", pillars["trend_price"], 20),
        ("放量与波动风险", pillars["volume_volatility"], 20),
        ("外资/机构与回购筹码", pillars["flows_buyback"], 25),
        ("全球半导体与ADR溢价", pillars["cross_asset_adr"], 15),
        ("新闻与政府政策面", pillars["news_policy"], 20),
    ]

    fig = make_subplots(
        rows=1,
        cols=2,
        horizontal_spacing=0.22,
        subplot_titles=("近半年因子实证有效性 (Spearman IC vs 未来5日/10日收益)", "当日保守战术五维评分拆解 (满分区间见标注)"),
    )

    if ic_rows:
        labels = [r["label"] for r in ic_rows[:12]][::-1]
        ic5 = [r["ic_5d"] for r in ic_rows[:12]][::-1]
        ic10 = [r["ic_10d"] if r["ic_10d"] is not None else 0 for r in ic_rows[:12]][::-1]
        fig.add_trace(
            go.Bar(y=labels, x=ic5, orientation="h", name="5日 Rank IC", marker_color="#2563eb"),
            row=1,
            col=1,
        )
        fig.add_trace(
            go.Bar(y=labels, x=ic10, orientation="h", name="10日 Rank IC", marker_color="#94a3b8"),
            row=1,
            col=1,
        )

    p_names = [f"{x[0]} (±{x[2]})" for x in pillar_labels][::-1]
    p_vals = [x[1] for x in pillar_labels][::-1]
    p_cols = ["#059669" if v >= 0 else "#dc2626" for v in p_vals]
    fig.add_trace(
        go.Bar(
            y=p_names,
            x=p_vals,
            orientation="h",
            name="维度得分",
            marker_color=p_cols,
            text=[f"{v:+.1f}" for v in p_vals],
            textposition="outside",
        ),
        row=1,
        col=2,
    )

    fig.update_layout(
        height=460,
        template="plotly_white",
        barmode="group",
        legend=dict(orientation="h", yanchor="bottom", y=1.05, xanchor="left", x=0),
        margin=dict(l=210, r=40, t=70, b=40),
    )
    fig.update_xaxes(title_text="Spearman Rank IC", row=1, col=1)
    fig.update_xaxes(title_text="得分", range=[-28, 28], row=1, col=2)
    return fig.to_html(full_html=False, include_plotlyjs=False)


def generate_html_dashboard(
    df6: pd.DataFrame,
    summary: dict[str, Any],
    news_items: list[dict[str, Any]],
    audit: dict[str, Any],
    out_html: Path,
) -> None:
    out_html.parent.mkdir(parents=True, exist_ok=True)
    w = summary["window_6m"]
    fl = summary["flows_6m"]
    ts = summary["tactical_score"]
    env = summary["conservative_envelope"]
    ns = summary["news_summary"]

    chart_price = build_price_volume_event_chart(df6, summary.get("event_study", []))
    chart_flow = build_investor_flow_chart(df6)
    chart_cross = build_cross_asset_adr_chart(df6)
    chart_ic = build_factor_ic_and_pillars_chart(summary)

    # Surge stats rows
    surge_rows_html = ""
    surge_name_map = {
        "Up-Volume Surge": "放量上涨 (量比≥1.5x 且 涨)",
        "Down-Volume Surge": "放量下跌 (量比≥1.5x 且 跌)",
        "Normal": "常规量能 (量比<1.5x)",
    }
    for k, label in surge_name_map.items():
        st = summary["surge_stats"].get(k, {})
        surge_rows_html += (
            f"<tr><td><b>{label}</b></td><td>{st.get('count',0)}天</td>"
            f"<td>{_fmt_pct(st.get('avg_t0_ret_pct'))}</td>"
            f"<td>{_fmt_pct(st.get('avg_fwd_1d_pct'))}</td>"
            f"<td>{_fmt_pct(st.get('avg_fwd_5d_pct'))}</td>"
            f"<td>{_fmt_pct(st.get('avg_fwd_10d_pct'))}</td>"
            f"<td>{st.get('win_rate_5d_pct','N/A')}%</td></tr>"
        )

    # Buyback regime rows
    bb_rows_html = ""
    for k, st in summary["buyback_stats"].items():
        bb_rows_html += (
            f"<tr><td><b>{k}</b></td><td>{st.get('days',0)}天</td>"
            f"<td>{_fmt_pct(st.get('avg_daily_ret_pct'))}</td>"
            f"<td>{_fmt_pct(st.get('cum_ret_pct'))}</td>"
            f"<td>{st.get('avg_foreign_daily_krw_b','N/A')} 十亿韩元</td>"
            f"<td>{st.get('avg_vol_ratio','N/A')}x</td></tr>"
        )

    # Event study rows
    ev_rows_html = ""
    for ev in reversed(summary.get("event_study", [])):
        badge_cls = "pos" if ev["direction"] == "Positive" else ("neg" if ev["direction"] == "Negative" else "mix")
        ev_rows_html += (
            f"<tr><td>{ev['trading_date']}</td>"
            f"<td><span class='badge {badge_cls}'>{ev['category']}</span></td>"
            f"<td><b>{ev['title']}</b><br><span class='small-muted'>{ev['detail']}</span></td>"
            f"<td>{_fmt_krw(ev.get('close_krw'))}</td>"
            f"<td>{_fmt_pct(ev.get('t0_ret_pct'))}</td>"
            f"<td>{_fmt_pct(ev.get('t_plus_3d_pct'))}</td>"
            f"<td>{_fmt_pct(ev.get('t_plus_5d_pct'))}</td>"
            f"<td>{ev.get('vol_ratio_20d','N/A')}x</td></tr>"
        )

    # News rows (latest 25)
    news_rows_html = ""
    for item in news_items[:25]:
        tone = item.get("tone", "Neutral")
        badge_cls = "pos" if tone == "Positive" else ("neg" if tone == "Negative" else "mix")
        pub_short = (item.get("published_utc") or "")[:16].replace("T", " ")
        kws = ", ".join(item.get("matched_keywords") or [])
        news_rows_html += (
            f"<tr><td>{pub_short}</td>"
            f"<td><span class='badge {badge_cls}'>{item.get('category')} / {tone}</span></td>"
            f"<td><a href='{item.get('link','#')}' target='_blank' rel='noopener'>{item.get('title','')}</a>"
            f"<br><span class='small-muted'>{item.get('publisher') or item.get('source_feed')} | 关键词: {kws or '-'}</span></td></tr>"
        )

    score_color = "#dc2626" if ts["composite"] <= -10 else ("#059669" if ts["composite"] >= 15 else "#d97706")
    cross_diff = (audit.get("cross_check_fchart_vs_trend") or audit.get("cross_check_naver_vs_yf") or {}).get("max_relative_close_diff")
    cross_str = f"双接口收盘价最大偏差: {cross_diff*100:.3f}%" if cross_diff is not None else "单源行情校验"

    html = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>SK海力士 (000660.KS) 实证因子复盘与保守趋势监控</title>
  <script src="https://cdn.plot.ly/plotly-2.35.2.min.js"></script>
  <style>
    :root {{ --bg:#f8fafc; --card:#ffffff; --ink:#0f172a; --muted:#64748b; --border:#e2e8f0; }}
    * {{ box-sizing:border-box; }}
    body {{ margin:0; font-family:-apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei",sans-serif; background:var(--bg); color:var(--ink); line-height:1.6; }}
    .wrap {{ max-width:1280px; margin:0 auto; padding:24px 20px 64px; }}
    .header {{ background:linear-gradient(135deg,#0f172a 0%,#1e293b 100%); color:#fff; padding:26px 28px; border-radius:14px; margin-bottom:20px; }}
    .header h1 {{ margin:0 0 8px; font-size:24px; }}
    .header p {{ margin:4px 0; color:#cbd5e1; font-size:13.5px; }}
    .grid {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(210px,1fr)); gap:14px; margin-bottom:20px; }}
    .kpi {{ background:var(--card); border:1px solid var(--border); border-radius:12px; padding:16px 18px; box-shadow:0 1px 2px rgba(0,0,0,0.03); }}
    .kpi .label {{ font-size:12.5px; color:var(--muted); margin-bottom:4px; }}
    .kpi .val {{ font-size:22px; font-weight:700; }}
    .kpi .sub {{ font-size:12px; color:var(--muted); margin-top:4px; }}
    .card {{ background:var(--card); border:1px solid var(--border); border-radius:12px; padding:20px 22px; margin-bottom:20px; box-shadow:0 1px 2px rgba(0,0,0,0.03); }}
    .card h2 {{ margin:0 0 12px; font-size:18px; border-left:4px solid #2563eb; padding-left:10px; }}
    .callout {{ background:#fffbeb; border:1px solid #fde68a; border-radius:10px; padding:14px 16px; margin-bottom:18px; font-size:13.5px; color:#78350f; }}
    table {{ width:100%; border-collapse:collapse; font-size:13px; }}
    th, td {{ padding:10px 10px; border-bottom:1px solid var(--border); text-align:left; vertical-align:top; }}
    th {{ background:#f1f5f9; font-weight:600; color:#334155; }}
    tr:hover td {{ background:#f8fafc; }}
    .badge {{ display:inline-block; padding:2px 8px; border-radius:999px; font-size:11.5px; font-weight:600; }}
    .badge.pos {{ background:#dcfce7; color:#166534; }}
    .badge.neg {{ background:#fee2e2; color:#991b1b; }}
    .badge.mix {{ background:#fef3c7; color:#92400e; }}
    .small-muted {{ font-size:12px; color:var(--muted); }}
    .muted {{ color:var(--muted); }}
    a {{ color:#2563eb; text-decoration:none; }}
    a:hover {{ text-decoration:underline; }}
    .scenario-grid {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(280px,1fr)); gap:14px; }}
    .scen {{ border:1px solid var(--border); border-radius:10px; padding:14px 16px; background:#f8fafc; }}
    .scen h3 {{ margin:0 0 6px; font-size:15px; }}
  </style>
</head>
<body>
  <div class="wrap">
    <div class="header">
      <h1>SK海力士 (KRX: 000660 / Nasdaq: SKHY) 实证因子复盘与保守趋势系统</h1>
      <p>数据窗口：{w['start']} 至 {w['end']}（{w['trading_days']}个交易日） | 行情源：{summary['price_source']} | {cross_str}</p>
      <p>更新时间 (UTC)：{summary['generated_at_utc'][:19].replace('T',' ')} | 原则：数据实锤优先、去除幻觉、保守估计、每日自动复盘</p>
    </div>

    <div class="callout">
      <b>核心实证结论（先看这里）：</b> 近半年 SK海力士呈现出罕见的<b>“历史级盈利兑现（Q3营收104.6万亿/OPM 80%/净现金98.7万亿）与股价深幅回调（较6月高点回撤{_fmt_pct(w['drawdown_from_6m_high_pct'], False)}）”剧烈背离</b>。真正主导股价节奏的并非单季业绩，而是<b>① 外资持续巨额净卖出 + SKHY ADR套利分流</b>、<b>② 公司60万亿韩元回购护盘与结束后的“供需真空”</b>，以及<b>③ 美国芯片出口管制与301关税政策窗口</b>。当前二轮回购已于12月16-18日提前结束，外资连续净卖出未见拐点，叠加12月31日中国工厂2027许可续期节点，短期维持<b>保守防御、等待资金拐点</b>立场。
    </div>

    <div class="grid">
      <div class="kpi">
        <div class="label">最新收盘价 (KRX 000660)</div>
        <div class="val">{_fmt_krw(w['latest_close_krw'])}</div>
        <div class="sub">日涨跌 {_fmt_pct(w['latest_daily_ret_pct'])} | 距6月高点 {_fmt_pct(w['drawdown_from_6m_high_pct'], False)}</div>
      </div>
      <div class="kpi">
        <div class="label">保守战术综合评分 (-100~+100)</div>
        <div class="val" style="color:{score_color}">{ts['composite']:+.1f}</div>
        <div class="sub">{ts['regime']}</div>
      </div>
      <div class="kpi">
        <div class="label">外资筹码动向 (近半年 / 近5日)</div>
        <div class="val">{_fmt_t(fl.get('foreign_cum_6m_t'))} / {_fmt_t(fl.get('foreign_cum_5d_t'))}</div>
        <div class="sub">外资连续净买/卖天数: {fl.get('foreign_streak_days','N/A')}天 | 持股 {fl.get('foreign_hold_pct','N/A')}%</div>
      </div>
      <div class="kpi">
        <div class="label">放量与波动状态</div>
        <div class="val">{w.get('latest_vol_ratio_20d','N/A')}x 均量</div>
        <div class="sub">成交额 {w.get('latest_turnover_krw_t','N/A')}万亿韩元 | 20日年化波动 {w.get('latest_realized_vol_20d_ann_pct','N/A')}%</div>
      </div>
      <div class="kpi">
        <div class="label">纳斯达克 SKHY ADR 溢价率</div>
        <div class="val">{_fmt_pct(w.get('latest_adr_premium_pct'))}</div>
        <div class="sub">ADR折合韩元 {_fmt_krw(w.get('latest_adr_krw_equiv'))} | RSI(14)={w.get('latest_rsi14','N/A')}</div>
      </div>
    </div>

    <div class="card">
      <h2>1. 近半年股价、放量异动、公司回购区间与实锤事件图</h2>
      {chart_price}
    </div>

    <div class="card">
      <h2>2. 买卖资金四方博弈图（外资 vs 其他法人/公司回购 vs 散户 vs 机构）</h2>
      <p class="small-muted">注：Naver Mobile KRX 筹码接口直接披露外资、机构与散户三方净买入股数；“其他法人(含SK海力士60万亿韩元回购主体)”按交易所零和恒等式 <code>-(外资+机构+散户)</code> 精确反推。近半年累计：外资 {_fmt_t(fl.get('foreign_cum_6m_t'))} | 其他法人/回购 {_fmt_t(fl.get('other_corp_cum_6m_t'))} | 散户 {_fmt_t(fl.get('retail_cum_6m_t'))} | 机构 {_fmt_t(fl.get('inst_cum_6m_t'))}。</p>
      {chart_flow}
    </div>

    <div class="card">
      <h2>3. 全球半导体联动 & 纳斯达克 SKHY ADR 跨市场溢价</h2>
      <p class="small-muted">6个月日收益相关性：KOSPI={summary['correlations_6m'].get('KOSPI','N/A')} | 三星电子={summary['correlations_6m'].get('Samsung','N/A')} | SOX={summary['correlations_6m'].get('SOX','N/A')} | NVDA={summary['correlations_6m'].get('NVDA','N/A')} | MU={summary['correlations_6m'].get('MU','N/A')} | USD/KRW={summary['correlations_6m'].get('USDKRW','N/A')}</p>
      {chart_cross}
    </div>

    <div class="card">
      <h2>4. 量化因子实证有效性 (Rank IC) 与 保守战术评分拆解</h2>
      <p class="small-muted">注：单股票6个月样本约120个交易日，IC 仅作结构化验证参考，不作过度拟合外推。</p>
      {chart_ic}
      <h3 style="margin-top:16px;font-size:15px;">实证表 A：放量异动后未来收益统计（近半年）</h3>
      <table>
        <thead><tr><th>量能状态</th><th>样本天数</th><th>当日均涨跌</th><th>T+1均收益</th><th>T+5均收益</th><th>T+10均收益</th><th>T+5胜率</th></tr></thead>
        <tbody>{surge_rows_html}</tbody>
      </table>
      <h3 style="margin-top:16px;font-size:15px;">实证表 B：公司回购护盘期 vs 无回购真空期对比</h3>
      <table>
        <thead><tr><th>市场阶段</th><th>交易日数</th><th>日均涨跌</th><th>区间累计涨跌</th><th>外资日均净买入</th><th>平均量比</th></tr></thead>
        <tbody>{bb_rows_html}</tbody>
      </table>
    </div>

    <div class="card">
      <h2>5. 保守未来趋势推演（1个月 & 3个月波动情景 + 硬性证伪条件）</h2>
      <p class="small-muted">基于近20日实测日波动率 ({env['daily_vol_20d_pct']}%)、技术支撑阻力与未决政策日历构建，拒绝拍脑袋单点目标价：</p>
      <div class="scenario-grid">
        <div class="scen">
          <h3>悲观压力情景 (Bear · 30%权重)</h3>
          <p><b>1个月参考区：</b> {_fmt_krw(env['horizon_1m_bear_krw'])} 附近（回测/跌破下半年低点 {_fmt_krw(env['key_support_1_krw'])}）<br>
             <b>3个月参考区：</b> {_fmt_krw(env['horizon_3m_bear_krw'])} – {_fmt_krw(env['key_support_1_krw'])}</p>
          <p class="small-muted"><b>触发实锤：</b>12月31日前2027无锡/大连年度许可延期受阻；外资延续单周>2万亿净卖出；中国云厂LTA大规模砍单获财报证实；USTR 301落地15%+关税。</p>
        </div>
        <div class="scen" style="background:#eff6ff;border-color:#bfdbfe;">
          <h3>基准保守情景 (Base · 50%权重)</h3>
          <p><b>1个月参考区：</b> {_fmt_krw(env['horizon_1m_base_low_krw'])} – {_fmt_krw(env['horizon_1m_base_high_krw'])}<br>
             <b>3个月参考区：</b> {_fmt_krw(env['horizon_3m_base_low_krw'])} – {_fmt_krw(env['horizon_3m_base_high_krw'])}</p>
          <p class="small-muted"><b>核心逻辑：</b>3-4x低估值与98.7万亿净现金封杀极端崩盘，但二轮回购退出+政策窗口期压制估值修复；在 {_fmt_krw(env['key_support_1_krw'])} 至 MA60 ({_fmt_krw(env['key_resistance_ma60_krw'])}) 宽幅箱体筑底磨底。</p>
        </div>
        <div class="scen">
          <h3>右侧修复情景 (Bull · 20%权重)</h3>
          <p><b>1个月参考区：</b> 突破 MA20 ({_fmt_krw(env['key_resistance_ma20_krw'])}) 指向 {_fmt_krw(env['horizon_1m_bull_krw'])}<br>
             <b>3个月参考区：</b> {_fmt_krw(env['horizon_3m_bull_krw'])} 以上</p>
          <p class="small-muted"><b>必须满足的右侧证伪信号（缺一不可）：</b>① 外资连续≥3日转净买入且5日累计>1万亿韩元；② 2027中国工厂许可获批落地；③ Q4财报证实HBM4占比超越HBM3E且2027毛利率维持高位或推出新一轮回购。</p>
        </div>
      </div>
    </div>

    <div class="card">
      <h2>6. 近半年重大实锤事件实证复盘账本（含真实 T0 / T+3 / T+5 市场反馈）</h2>
      <table>
        <thead><tr><th>交易日</th><th>分类</th><th>实锤事件与事实要点</th><th>收盘价</th><th>T0</th><th>T+3</th><th>T+5</th><th>量比</th></tr></thead>
        <tbody>{ev_rows_html}</tbody>
      </table>
    </div>

    <div class="card">
      <h2>7. 每日自动抓取最新新闻与政策监测（共 {ns['total']} 条 | 正面 {ns['positive']} / 负面 {ns['negative']} / 中性混合 {ns['neutral']+ns['mixed']}）</h2>
      <table>
        <thead><tr><th style="width:130px;">发布时间(UTC)</th><th style="width:170px;">分类 / 倾向</th><th>标题与关键词实证</th></tr></thead>
        <tbody>{news_rows_html}</tbody>
      </table>
    </div>
  </div>
</body>
</html>
"""
    out_html.write_text(html, encoding="utf-8")


def generate_markdown_report(
    summary: dict[str, Any],
    news_items: list[dict[str, Any]],
    audit: dict[str, Any],
    out_md: Path,
) -> None:
    out_md.parent.mkdir(parents=True, exist_ok=True)
    w = summary["window_6m"]
    fl = summary["flows_6m"]
    ts = summary["tactical_score"]
    env = summary["conservative_envelope"]
    ns = summary["news_summary"]
    cross = audit.get("cross_check_fchart_vs_trend") or audit.get("cross_check_naver_vs_yf") or {}

    lines = [
        f"# SK海力士 (KRX: 000660 / Nasdaq: SKHY) 实证因子复盘与趋势报告 ({w['end']})",
        "",
        f"> **生成时间 (UTC):** `{summary['generated_at_utc'][:19]}` | **行情源:** {summary['price_source']} | **数据窗口:** {w['start']} 至 {w['end']} ({w['trading_days']} 交易日)",
        f"> **双接口价格校验:** Naver fchart vs Mobile Trend 重叠 {cross.get('overlap_days','N/A')} 天，最大相对收盘偏差 `{round((cross.get('max_relative_close_diff') or 0)*100, 4)}%`",
        "",
        "## 一、核心结论（数据实锤优先，保守估计）",
        "",
        f"- **最新价格与回撤：** 收盘 **{_fmt_krw(w['latest_close_krw'])}**（日涨跌 {_fmt_pct(w['latest_daily_ret_pct'])}），较近半年高点 **{_fmt_krw(w['high_6m_krw'])}**（{w['high_6m_date']}）回撤 **{_fmt_pct(w['drawdown_from_6m_high_pct'], False)}**，距半年低点 **{_fmt_krw(w['low_6m_krw'])}**（{w['low_6m_date']}）空间有限。",
        f"- **保守战术状态：** 综合评分 **{ts['composite']:+.1f} / 100** → **{ts['regime']}**。",
        f"- **核心背离实锤：** 2026年Q2/Q3公司基本面创历史纪录（Q3营收 104.62万亿韩元、营业利润 83.33万亿韩元、OPM 80%、净现金 98.7万亿韩元），但股价半年腰斩以上。实证数据表明主导因子按权重排序为：**① 外资持续大规模净流出 + 纳斯达克 SKHY ADR 套利溢价（当前 {_fmt_pct(w.get('latest_adr_premium_pct'))}）**；**② 公司 60万亿韩元回购护盘期与退出后的供需真空**；**③ 美国对华芯片出口管制（S.6088 待签署 + 12月31日中国厂许可续期）与 USTR 301 关税调查**。",
        "",
        "## 二、关键指标仪表盘",
        "",
        "| 指标维度 | 最新实测值 | 说明 / 参考基准 |",
        "|---|---|---|",
        f"| KRX 最新收盘价 | {_fmt_krw(w['latest_close_krw'])} | MA20={_fmt_krw(w['latest_ma20'])} / MA60={_fmt_krw(w['latest_ma60'])} |",
        f"| 近半年区间涨跌 / 高低点 | {_fmt_pct(w['period_return_pct'])} | 高 {_fmt_krw(w['high_6m_krw'])} ({w['high_6m_date']}) / 低 {_fmt_krw(w['low_6m_krw'])} ({w['low_6m_date']}) |",
        f"| 量能与波动 | {w['latest_vol_ratio_20d']}x 均量 / 成交额 {w['latest_turnover_krw_t']}万亿 | RSI(14)={w['latest_rsi14']} / 20日年化波动={w['latest_realized_vol_20d_ann_pct']}% |",
        f"| 外资净买入 (近半年 / 近20日 / 近5日) | {_fmt_t(fl.get('foreign_cum_6m_t'))} / {_fmt_t(fl.get('foreign_cum_20d_t'))} / {_fmt_t(fl.get('foreign_cum_5d_t'))} | 连续净买/卖: {fl.get('foreign_streak_days')} 天；外资持股 {fl.get('foreign_hold_pct')}% |",
        f"| 其他法人(含公司回购) / 散户 (近半年) | {_fmt_t(fl.get('other_corp_cum_6m_t'))} / {_fmt_t(fl.get('retail_cum_6m_t'))} | 近5日其他法人(回购): {_fmt_t(fl.get('other_corp_cum_5d_t'))} |",
        f"| 机构净买入 (近半年 / 近5日) | {_fmt_t(fl.get('inst_cum_6m_t'))} / {_fmt_t(fl.get('inst_cum_5d_t'))} | 阶段性战术摆动 |",
        f"| 纳斯达克 SKHY ADR 溢价率 | {_fmt_pct(w.get('latest_adr_premium_pct'))} | ADR折合韩元 {_fmt_krw(w.get('latest_adr_krw_equiv'))} |",
        "",
        "## 三、放量与回购护盘实证统计（近半年）",
        "",
        "### 1. 放量异动后未来收益",
        "| 量能状态 | 样本天数 | 当日均涨跌 | T+1均收益 | T+5均收益 | T+10均收益 | T+5胜率 |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for k, label in [
        ("Up-Volume Surge", "放量上涨 (≥1.5x)"),
        ("Down-Volume Surge", "放量下跌 (≥1.5x)"),
        ("Normal", "常规量能 (<1.5x)"),
    ]:
        st = summary["surge_stats"].get(k, {})
        lines.append(
            f"| {label} | {st.get('count',0)} | {_fmt_pct(st.get('avg_t0_ret_pct'))} | "
            f"{_fmt_pct(st.get('avg_fwd_1d_pct'))} | {_fmt_pct(st.get('avg_fwd_5d_pct'))} | "
            f"{_fmt_pct(st.get('avg_fwd_10d_pct'))} | {st.get('win_rate_5d_pct','N/A')}% |"
        )

    lines += [
        "",
        "### 2. 公司回购护盘期 vs 无回购真空期",
        "| 阶段 | 交易日数 | 日均涨跌 | 区间累计涨跌 | 外资日均净买入(十亿韩元) | 平均量比 |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for k, st in summary["buyback_stats"].items():
        lines.append(
            f"| {k} | {st.get('days',0)} | {_fmt_pct(st.get('avg_daily_ret_pct'))} | "
            f"{_fmt_pct(st.get('cum_ret_pct'))} | {st.get('avg_foreign_daily_krw_b','N/A')} | {st.get('avg_vol_ratio','N/A')}x |"
        )

    lines += [
        "",
        "## 四、五维保守战术得分与未来情景边界",
        "",
        f"- **趋势与均线结构:** `{ts['pillars']['trend_price']:+.1f}` / ±20",
        f"- **放量与波动风险:** `{ts['pillars']['volume_volatility']:+.1f}` / ±20",
        f"- **外资/机构与回购筹码:** `{ts['pillars']['flows_buyback']:+.1f}` / ±25",
        f"- **全球半导体与ADR溢价:** `{ts['pillars']['cross_asset_adr']:+.1f}` / ±15",
        f"- **新闻与政府政策面:** `{ts['pillars']['news_policy']:+.1f}` / ±20",
        "",
        "### 保守情景推演（基于近20日实测波动率与关键技术位，非投资建议）",
        f"- **悲观情景 (Bear, 30%)：** 1个月下探 **{_fmt_krw(env['horizon_1m_bear_krw'])}**（考验下半年低点 {_fmt_krw(env['key_support_1_krw'])}），3个月区间 **{_fmt_krw(env['horizon_3m_bear_krw'])} – {_fmt_krw(env['key_support_1_krw'])}**。触发条件：2027中国厂年度许可续期受阻、外资持续大额净流出、USTR 301落地高关税。",
        f"- **基准保守情景 (Base, 50%)：** 1个月 **{_fmt_krw(env['horizon_1m_base_low_krw'])} – {_fmt_krw(env['horizon_1m_base_high_krw'])}**，3个月 **{_fmt_krw(env['horizon_3m_base_low_krw'])} – {_fmt_krw(env['horizon_3m_base_high_krw'])}**。低估值与高现金流托底，但在回购空窗与政策不确定期内难以单边反转，以箱体筑底为主。",
        f"- **右侧修复情景 (Bull, 20%)：** 站稳 MA20（{_fmt_krw(env['key_resistance_ma20_krw'])}）后上看 **{_fmt_krw(env['horizon_1m_bull_krw'])}**（3个月 **{_fmt_krw(env['horizon_3m_bull_krw'])}**+）。硬性证伪前提：外资连续≥3日转净买入且5日净买入>1万亿韩元 + 2027中国厂许可获批 + Q4财报验证HBM4份额与利润率韧性。",
        "",
        f"## 五、当日实时抓取新闻与政策摘要（共 {ns['total']} 条，正面 {ns['positive']} / 负面 {ns['negative']}）",
        "",
    ]
    for item in news_items[:15]:
        pub = (item.get("published_utc") or "")[:10]
        lines.append(f"- `[{pub}]` **[{item.get('category')} | {item.get('tone')}]** [{item.get('title')}]({item.get('link')})")

    out_md.write_text("\n".join(lines) + "\n", encoding="utf-8")


def build_all_reports(raw_dir: Path, proc_dir: Path, docs_dir: Path, reports_dir: Path) -> dict[str, str]:
    df6 = pd.read_csv(proc_dir / "skhynix_factors_6m.csv", parse_dates=["date"])
    summary = json.loads((proc_dir / "factor_summary.json").read_text(encoding="utf-8"))
    news_items = json.loads((raw_dir / "skhynix_news.json").read_text(encoding="utf-8"))
    audit = json.loads((raw_dir / "collection_audit.json").read_text(encoding="utf-8"))

    date_tag = summary["window_6m"]["end"]
    out_html = docs_dir / "index.html"
    out_md_latest = reports_dir / "daily_review_latest.md"
    out_md_dated = reports_dir / f"daily_review_{date_tag}.md"

    generate_html_dashboard(df6, summary, news_items, audit, out_html)
    generate_markdown_report(summary, news_items, audit, out_md_latest)
    generate_markdown_report(summary, news_items, audit, out_md_dated)

    return {
        "dashboard_html": str(out_html),
        "latest_md": str(out_md_latest),
        "dated_md": str(out_md_dated),
    }


if __name__ == "__main__":
    out = build_all_reports(Path("data/raw"), Path("data/processed"), Path("docs"), Path("reports"))
    print(json.dumps(out, ensure_ascii=False, indent=2))
