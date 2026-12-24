"""Build clean, mobile-friendly Multi-Market Smart-Money & 07709.HK Re-Entry Dashboard (HTML + Markdown).

Outputs:
- docs/smart_money.html (published on GitHub Pages alongside index.html)
- reports/smart_money_daily.md (concise daily decision brief)
"""

from __future__ import annotations

import html
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _esc(val: Any) -> str:
    return html.escape(str(val if val is not None else "—"))


def build_multi_market_reports(
    proc_dir: Path = Path("data/processed"),
    docs_dir: Path = Path("docs"),
    reports_dir: Path = Path("reports"),
) -> dict[str, str]:
    data_path = proc_dir / "smart_money_monitor.json"
    if not data_path.exists():
        raise FileNotFoundError(f"Missing {data_path}; run smart_money_monitor first.")
    data = json.loads(data_path.read_text(encoding="utf-8"))

    docs_dir.mkdir(parents=True, exist_ok=True)
    reports_dir.mkdir(parents=True, exist_ok=True)

    radar = data.get("radar_07709") or {}
    sb = data.get("southbound_hk_flows") or {}
    ashares = data.get("ashare_watchlist") or []
    hks = data.get("hk_watchlist") or []
    bms = data.get("ashare_benchmarks") or {}
    sectors = data.get("ashare_sector_sentiment") or []
    sec_sum = data.get("ashare_sentiment_summary") or {}
    macro = data.get("macro_guardrail") or {}
    gen_time = str(data.get("generated_at_utc", ""))[:19].replace("T", " ") + " UTC"
    cal_path = proc_dir / "factor_calibration.json"
    cal = json.loads(cal_path.read_text(encoding="utf-8")) if cal_path.exists() else {}
    ledger_sum = cal.get("ledger_summary") or {}
    fw_rows = cal.get("self_iterating_factor_weights") or []

    vix = macro.get("cboe_vix") or {}
    ry = macro.get("fred_dfii10_real_yield") or {}
    sp = macro.get("fred_t10y2y_spread") or {}
    tga = macro.get("treasury_tga") or {}
    macro_line = (
        f"{macro.get('macro_light', '—')} | "
        f"VIX: {vix.get('vix_close', '—')} (1990以来 {vix.get('pct_rank_since_1990', '—')}% 分位) | "
        f"10Y实际利率(DFII10): {ry.get('latest', '—')}% | 10Y-2Y利差: {sp.get('latest', '—')}% | "
        f"财政部TGA: {tga.get('tga_bn_usd', '—')}B (5日 {tga.get('chg_5d_bn_usd', '—')}B)"
    )

    # 1. Markdown report
    md_lines = [
        f"# 大A + 07709.HK 聪明钱与风控每日决策雷达",
        f"- 更新时间：`{gen_time}`",
        f"- **宏观流动性与VIX风控**：{macro_line}",
        f"- 南向资金最新净流入：`{sb.get('latest_net_yi', 'N/A')} 亿元`（5日累计 `{sb.get('sum_5d_yi', 'N/A')} 亿元`，日期 `{sb.get('latest_date', 'N/A')}`）",
        "",
        "## 一、07709.HK（南方2x海力士）切回信号雷达（对比 03096.HK 美元货币避风港）",
        f"- **综合结论**：**{radar.get('verdict', 'N/A')}**",
        f"- **右侧共振得分**：`{radar.get('right_side_score', '0/4')}` | 07709最新价：`{radar.get('price_07709_hkd', 'N/A')} HKD` (MA20: `{radar.get('ma20_07709_hkd', 'N/A')}` | YZ年化波动率: `{radar.get('vol_yz_20d_ann_pct', 'N/A')}%`)",
        "",
        "| 触发器 | 状态 | 当前实测值 | 达标门槛 |",
        "| :--- | :---: | :--- | :--- |",
    ]
    for t in radar.get("triggers", []):
        st = "✅ 达标" if t.get("passed") else "❌ 未达标"
        md_lines.append(f"| {t['name']} | {st} | {t['current']} | {t['threshold']} |")

    if sectors:
        md_lines += [
            "",
            "## 二、大A 分板块情绪与快钱轮动雷达（零688限制 · 按5日快钱强度排序）",
            f"- **大A情绪温度计**：**{sec_sum.get('temperature', 'N/A')}**（站上MA20板块：`{sec_sum.get('sectors_above_ma20', 'N/A')}`，强势方向：`{', '.join(sec_sum.get('top_momentum_sectors', [])) or '无'}`）",
            "",
            "| 板块ETF | 风格 | 今日涨跌 | 5日涨幅 | 20日涨幅 | 量能比(分位) | CMF20资金 | 情绪阶段 | OOS MDD vs 死拿 |",
            "| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |",
        ]
        for sec in sectors:
            if not sec.get("ok"):
                continue
            md_lines.append(
                f"| {sec['name']}({sec['code']}) | {sec['style']} | {sec['pct_chg']:+.2f}% | {sec['ret_5d_pct']:+.2f}% | "
                f"{sec['ret_20d_pct']:+.2f}% | {sec['vol_ratio_20d']}x ({sec['vol_pct_rank_6m']}%) | "
                f"{sec['cmf_20d']:+.3f} | {sec['sentiment_tag']} | {sec['oos_mdd_pct']}% vs {sec['bh_mdd_pct']}% |"
            )

    md_lines += [
        "",
        "## 三、重点持仓与备选个股红绿灯（含工商银行防守底仓）",
        "| 标的 | 定位 | 现价 / 涨跌 | 信号灯 | 5日主力(亿) | 龙虎榜机构90d(万) | 券商一致PE(今年/明年) | 拥挤度/状态 | OOS策略MDD vs 死拿MDD | 操作建议 |",
        "| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :--- |",
    ]
    for s in ashares:
        if not s.get("ok"):
            continue
        q = s["quant"]
        oos = q["oos_backtest"]
        lhb = s.get("lhb_institution_90d") or {}
        bc = s.get("broker_consensus") or {}
        pe_str = (
            f"{bc.get('pe_this_year', '—')} / {bc.get('pe_next_year', '—')} ({bc.get('org_count', 0)}家)"
            if bc.get("available")
            else "暂无覆盖"
        )
        md_lines.append(
            f"| {s['name']}({s['code']}) | {s['role']} | {q['latest_close']} ({q['latest_pct_chg']:+.2f}%) | "
            f"{q['traffic_light']} | {s.get('main_flow_5d_yi', '—')} | {lhb.get('inst_net_buy_90d_wan', 0.0)} | "
            f"{pe_str} | {q['crowding_flag']} / KER {q['ker_14d']} | "
            f"{oos['strategy_mdd_pct']}% vs {oos['bh_mdd_pct']}% | {q['action_advice']} |"
        )

    if fw_rows:
        md_lines += [
            "",
            "## 三、预测胜率账本与自我迭代因子权重",
            f"- 预测账本：总计 `{ledger_sum.get('total_predictions', 0)}` 条 | 已结单 `{ledger_sum.get('closed_count', 0)}` 条 | 胜率 `{ledger_sum.get('closed_win_rate_pct', '待首批到期')}` | 下批到期 `{', '.join(ledger_sum.get('next_due_dates', []))}`",
            "",
            "| 因子 | 10日滚动IC | 校准后权重 | 状态 |",
            "| :--- | :---: | :---: | :---: |",
        ]
        for fw in fw_rows:
            md_lines.append(f"| {fw['factor']} | {fw['ic_value']:+.3f} | {fw['calibrated_weight_pct']}% | {fw['status']} |")

    md_path = reports_dir / "smart_money_daily.md"
    md_path.write_text("\n".join(md_lines) + "\n", encoding="utf-8")

    # 2. Standalone responsive dark HTML dashboard
    trigger_rows = ""
    for t in radar.get("triggers", []):
        badge = '<span class="badge green">达标</span>' if t.get("passed") else '<span class="badge red">未达标</span>'
        trigger_rows += (
            f"<tr><td>{_esc(t['name'])}</td><td>{badge}</td>"
            f"<td>{_esc(t['current'])}</td><td class='muted'>{_esc(t['threshold'])}</td></tr>"
        )

    ashare_rows = ""
    for s in ashares:
        if not s.get("ok"):
            continue
        q = s["quant"]
        oos = q["oos_backtest"]
        lhb = s.get("lhb_institution_90d") or {}
        bc = s.get("broker_consensus") or {}
        pe_str = (
            f"{bc.get('pe_this_year', '—')}x / {bc.get('pe_next_year', '—')}x ({bc.get('org_count', 0)}家)"
            if bc.get("available")
            else "—"
        )
        pct_cls = "up" if q["latest_pct_chg"] >= 0 else "down"
        ashare_rows += f"""
        <tr>
          <td><strong>{_esc(s['name'])}</strong><div class="sub">{_esc(s['code'])} · {_esc(s['role'])}</div></td>
          <td>{_esc(q['latest_close'])} <span class="{pct_cls}">({q['latest_pct_chg']:+.2f}%)</span><div class="sub">距6M高点 {q['dd_from_6m_high_pct']:+.1f}%</div></td>
          <td><strong>{_esc(q['traffic_light'])}</strong><div class="sub">{_esc(q['regime_label'])}</div></td>
          <td>5日: {_esc(s.get('main_flow_5d_yi'))}亿<div class="sub">20日: {_esc(s.get('main_flow_20d_yi'))}亿</div></td>
          <td>{_esc(lhb.get('inst_net_buy_90d_wan', 0.0))}万<div class="sub">{_esc(lhb.get('appearances_90d', 0))}次上榜</div></td>
          <td>{_esc(pe_str)}</td>
          <td>YZ波动 {q['vol_yz_20d_ann_pct']}%<div class="sub">KER {q['ker_14d']} · CHOP {q['chop_14d']} · 量能分位 {q['vol_pct_rank_6m']}%</div></td>
          <td><strong>{oos['strategy_mdd_pct']}%</strong> vs {oos['bh_mdd_pct']}%<div class="sub">胜率 {oos['win_rate_pct']}% · 盈亏比 {oos['profit_factor']}</div></td>
          <td>{_esc(q['action_advice'])}</td>
        </tr>"""

    hk_cards = ""
    for h in hks:
        if not h.get("ok"):
            continue
        pct_cls = "up" if h["pct_chg"] >= 0 else "down"
        hk_cards += f"""
        <div class="card">
          <div class="sub">{_esc(h['code'])} · {_esc(h['role'])}</div>
          <div class="big">{_esc(h['name'])}</div>
          <div class="metric">{_esc(h['close'])} <span class="{pct_cls}">({h['pct_chg']:+.2f}%)</span></div>
          <div class="sub">MA20: {_esc(h.get('ma20'))} · YZ波动: {_esc(h.get('vol_yz_20d_ann_pct'))}% · KER: {_esc(h.get('ker_14d'))} · CHOP: {_esc(h.get('chop_14d'))}</div>
        </div>"""

    sec_html_rows = ""
    for sec in sectors:
        if not sec.get("ok"):
            continue
        p_cls = "up" if sec["pct_chg"] >= 0 else "down"
        r5_cls = "up" if sec["ret_5d_pct"] >= 0 else "down"
        sec_html_rows += (
            f"<tr><td><strong>{_esc(sec['name'])}</strong><div class='sub'>{_esc(sec['code'])} · {_esc(sec['style'])}</div></td>"
            f"<td class='{p_cls}'>{sec['pct_chg']:+.2f}%</td>"
            f"<td class='{r5_cls}'><strong>{sec['ret_5d_pct']:+.2f}%</strong></td>"
            f"<td>{sec['ret_20d_pct']:+.2f}%</td>"
            f"<td>{sec['vol_ratio_20d']}x <span class='sub'>({sec['vol_pct_rank_6m']}%)</span></td>"
            f"<td>{sec['cmf_20d']:+.3f}</td>"
            f"<td><strong>{_esc(sec['sentiment_tag'])}</strong></td>"
            f"<td><strong>{sec['oos_mdd_pct']}%</strong> vs {sec['bh_mdd_pct']}%</td></tr>"
        )
    sector_panel_html = ""
    if sec_html_rows:
        sector_panel_html = f"""
  <div class="panel">
    <h2 style="margin-top:0;font-size:18px;">二、大A 分板块情绪与快钱轮动雷达（零688限制 · 按5日快钱强弱排序）</h2>
    <div class="verdict">{_esc(sec_sum.get('temperature'))} &nbsp; <span class="sub">(站上MA20板块: {_esc(sec_sum.get('sectors_above_ma20'))})</span></div>
    <div class="scroll">
      <table>
        <thead><tr><th>板块ETF</th><th>今日</th><th>5日快钱</th><th>20日趋势</th><th>量能比(6M分位)</th><th>CMF20</th><th>情绪阶段</th><th>OOS MDD vs 死拿</th></tr></thead>
        <tbody>{sec_html_rows}</tbody>
      </table>
    </div>
  </div>"""

    bm_summary = " | ".join(
        f"{v.get('name')}: {v.get('close')} ({v.get('pct_chg', 0):+.2f}%, CHOP {v.get('chop_14d')})"
        for v in bms.values()
        if "close" in v
    )

    fw_html_rows = "".join(
        f"<tr><td>{_esc(fw['factor'])}</td><td>{fw['ic_value']:+.3f}</td>"
        f"<td><strong>{fw['calibrated_weight_pct']}%</strong></td><td>{_esc(fw['status'])}</td></tr>"
        for fw in fw_rows
    )
    cal_panel_html = ""
    if ledger_sum or fw_rows:
        win_txt = f"{ledger_sum.get('closed_win_rate_pct')}%" if ledger_sum.get("closed_win_rate_pct") is not None else "待首批预测到期自动打分"
        cal_panel_html = f"""
  <div class="panel">
    <h2 style="margin-top:0;font-size:18px;">三、预测胜率账本与自我迭代因子权重</h2>
    <div class="sub" style="margin-bottom:10px;">
      账本总计 <strong>{_esc(ledger_sum.get('total_predictions', 0))}</strong> 条 · 已核验 <strong>{_esc(ledger_sum.get('closed_count', 0))}</strong> 条 ·
      实盘胜率 <strong>{_esc(win_txt)}</strong> · 下批到期 <strong>{_esc(', '.join(ledger_sum.get('next_due_dates', [])))}</strong>
    </div>
    <div class="scroll">
      <table>
        <thead><tr><th>因子名称</th><th>10日滚动 Spearman IC</th><th>自迭代权重</th><th>状态</th></tr></thead>
        <tbody>{fw_html_rows}</tbody>
      </table>
    </div>
  </div>"""

    html_doc = f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<title>FinResearch OS — 大A + 07709.HK 聪明钱与风控雷达</title>
<style>
  :root {{ --bg:#0b1220; --panel:#111a2e; --border:#1f2d4d; --text:#e5edf7; --muted:#93a4c3; --green:#22c55e; --red:#ef4444; --amber:#f59e0b; }}
  * {{ box-sizing:border-box; }}
  body {{ margin:0; font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif; background:var(--bg); color:var(--text); line-height:1.5; }}
  .wrap {{ max-width:1280px; margin:0 auto; padding:20px; }}
  .nav {{ display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:12px; margin-bottom:18px; }}
  .nav a {{ color:#60a5fa; text-decoration:none; font-size:14px; border:1px solid var(--border); padding:6px 12px; border-radius:8px; }}
  .panel {{ background:var(--panel); border:1px solid var(--border); border-radius:12px; padding:18px; margin-bottom:18px; }}
  .grid {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(240px,1fr)); gap:12px; margin-bottom:18px; }}
  .card {{ background:#0e172a; border:1px solid var(--border); border-radius:10px; padding:14px; }}
  .big {{ font-size:16px; font-weight:700; margin:4px 0; }}
  .metric {{ font-size:20px; font-weight:700; margin:4px 0; }}
  .sub {{ font-size:12px; color:var(--muted); }}
  .up {{ color:#f87171; }} .down {{ color:#4ade80; }}
  .verdict {{ font-size:17px; font-weight:700; padding:12px 14px; border-radius:10px; background:#172554; border-left:4px solid #38bdf8; margin-bottom:14px; }}
  table {{ width:100%; border-collapse:collapse; font-size:13px; }}
  th, td {{ text-align:left; padding:10px 8px; border-bottom:1px solid var(--border); vertical-align:top; }}
  th {{ color:var(--muted); font-weight:600; }}
  .badge {{ display:inline-block; padding:2px 8px; border-radius:999px; font-size:12px; font-weight:600; }}
  .badge.green {{ background:rgba(34,197,94,.18); color:#86efac; }}
  .badge.red {{ background:rgba(239,68,68,.18); color:#fca5a5; }}
  .scroll {{ overflow-x:auto; }}
</style>
</head>
<body>
<div class="wrap">
  <div class="nav">
    <div>
      <h1 style="margin:0;font-size:22px;">FinResearch OS · 大A + 07709.HK 聪明钱与风控雷达</h1>
      <div class="sub">更新时间: {_esc(gen_time)} · 大A基准: {_esc(bm_summary)} · 南向最新: {_esc(sb.get('latest_net_yi'))}亿 (5日 {_esc(sb.get('sum_5d_yi'))}亿)</div>
    </div>
    <div><a href="./index.html">← 返回 SK海力士 6M 深度看板</a></div>
  </div>

  <div class="panel" style="padding:12px 16px;">
    <div style="font-weight:700;margin-bottom:4px;">{_esc(macro.get('macro_light', '宏观流动性与VIX风控'))}</div>
    <div class="sub">
      Cboe VIX: <strong>{_esc(vix.get('vix_close'))}</strong> (1990以来 {_esc(vix.get('pct_rank_since_1990'))}% 分位) ·
      FRED 10Y实际利率: <strong>{_esc(ry.get('latest'))}%</strong> ·
      10Y-2Y利差: <strong>{_esc(sp.get('latest'))}%</strong> ·
      财政部TGA: <strong>{_esc(tga.get('tga_bn_usd'))}B</strong> (5日 {_esc(tga.get('chg_5d_bn_usd'))}B USD)
    </div>
  </div>

  <div class="panel">
    <h2 style="margin-top:0;font-size:18px;">一、07709.HK 切回触发雷达（03096.HK 美元货币避风港 → 07709.HK）</h2>
    <div class="verdict">{_esc(radar.get('verdict'))} &nbsp; <span class="sub">(右侧共振得分 {_esc(radar.get('right_side_score'))})</span></div>
    <div class="scroll">
      <table>
        <thead><tr><th>定量触发器</th><th>状态</th><th>最新实测</th><th>达标条件</th></tr></thead>
        <tbody>{trigger_rows}</tbody>
      </table>
    </div>
  </div>

  <div class="grid">{hk_cards}</div>

  {sector_panel_html}

  <div class="panel">
    <h2 style="margin-top:0;font-size:18px;">三、大A 持仓(工商银行)与个股参考红绿灯（严禁688 · 含OOS回撤风控）</h2>
    <div class="scroll">
      <table>
        <thead>
          <tr>
            <th>标的与定位</th><th>现价 / 涨跌</th><th>信号灯 / 状态</th><th>主力资金</th>
            <th>龙虎榜机构(90d)</th><th>券商一致PE</th><th>GitHub量化模块</th>
            <th>OOS策略MDD vs 死拿</th><th>风控操作建议</th>
          </tr>
        </thead>
        <tbody>{ashare_rows}</tbody>
      </table>
    </div>
    <div class="sub" style="margin-top:10px;">注：A股红涨绿跌；OOS回测强制执行 T+1、A股双边真实佣金/印花税/滑点、Yang-Zhang 20日波动率定仓与 CHOP&gt;61.8 震荡屏蔽。</div>
  </div>
  {cal_panel_html}
</div>
</body>
</html>
"""
    html_path = docs_dir / "smart_money.html"
    html_path.write_text(html_doc, encoding="utf-8")
    return {"html": str(html_path), "markdown": str(md_path)}


if __name__ == "__main__":
    print(json.dumps(build_multi_market_reports(), ensure_ascii=False, indent=2))
