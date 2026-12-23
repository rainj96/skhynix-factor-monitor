---
name: cn-ashare-research
description: >-
  Standard operating procedure for China A-share (沪深北 A 股) market factor research,
  capital flow analysis, sector rotation, and trading-rule-aware quantitative validation.
  Use whenever the user asks to research Chinese A-share stocks, indices, sectors,
  northbound/margin flows, or A-share policy catalysts.
---

# 中国 A 股实证研究与因子分析 SOP

## 1. 优先数据源与工具（先查 `knowledge/tools_registry.json`）

1. **首选免费开源库：** `akshare`（东方财富/新浪/交易所公开接口，覆盖 A 股日线前/后复权、融资融券、龙虎榜、板块资金流、宏观/SHIBOR/PMI、业绩预告）；备选 `baostock`（历史复权日线稳定，适合批量长周期回测）。
2. **A 股复权硬性纪律（防踩坑）：**
   - **看图与支撑阻力位：** 用 **前复权 (`qfq`)**；
   - **策略回测与因子收益计算：** 必须用 **后复权 (`hfq`)** 或基于复权因子计算真实收益率，严禁拿未复权或动态前复权价格直接做多期回测导致除权跳空假信号。

## 2. A 股核心影响因子体系（实锤优先）

分析单只 A 股或行业板块时，按以下 5 维度逐一核实数据：
1. **制度与微观交易结构：** T+1 交易制度、涨跌停板限制（主板 ±10%、创业板/科创板 ±20%、北交所 ±30%）、停牌与 ST/*ST 风险、解禁与大股东减持计划（巨潮资讯公告）。
2. **资金筹码面：** 融资融券余额变化、龙虎榜机构/游资席位净买入、大宗交易折溢价、ETF 申赎份额变化、主力/北向（季度披露持股变化）动向。
3. **放量与换手率异动：** 换手率（比纯成交量更适合 A 股，需区分流通股本与自由流通股本）、量比、涨停炸板率、高位巨量长阴/低位缩量企稳结构。
4. **政策与宏观流动性：** 央行货币政策（LPR/MLF/降准）、财政/产业专项补贴、证监会交易监管政策、社融/PMI/PPI 周期位置。
5. **基本面与预期差：** 业绩预告/快报超预期幅度、机构一致预期盈利（EPS）近 30/90 天上调或下调方向。
6. **历史异动当日新闻与公告强制归因：** 凡单日涨跌幅 ≥ ±5%（或涨跌停）或放量 ≥ 1.8 倍 20 日均量的交易日，必须自动关联当日及前一日盘后公司公告（巨潮/东财）与行业突发新闻，区分“业绩/订单实锤驱动”与“纯题材/情绪脉冲驱动”。

## 3. A 股回测与风控硬性参数

调用 `src/framework/risk_engine.py` 验证 A 股策略时，必须开启 `market="CN_ASHARE"`：
- 强制 **T+1 信号滞后执行**（收盘产生的信号最早次日开盘/收盘成交，无未来函数）；
- 计入真实交易摩擦：**卖出印花税 `0.05%` + 双边佣金 `0.03%` + 双边滑点 `0.05%`**；
- 剔除涨跌停一字板无法成交日与 ST 标的干扰，并输出 **Walk-Forward 样本外最大回撤 (MDD) 与胜率**。
