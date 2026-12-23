---
name: gold-macro-research
description: >-
  Global macro and multi-factor research SOP for Gold (XAU/USD, COMEX GC, SHFE AU9999,
  Gold ETFs & Gold Miners). Covers real-rate vs sovereign-credit regime switching,
  central bank reserve flows, USD/fiscal deficit, geopolitical risk premiums, and
  crowding/drawdown risk control. Use whenever the user asks to analyze gold prices,
  gold allocation, or global macro safe-haven trends.
---

# 全球宏观与黄金（Gold）多因子研究 SOP

黄金本质上是**“无息主权信用对冲资产 + 全球流动性与地缘风险温度计”**，不能用股票 PE/EPS 框架分析，必须严格按**宏观定价体制切换（Regime Switching）**与**资金拥挤度**拆解。

---

## 一、黄金六大核心宏观因子体系（实锤优先）

1. **实际利率与美联储周期（传统定价锚）：**
   - 核心指标：美国 **10年期 TIPS 实际收益率 (`DFII10`)**、10年期美债名义收益率 (`DGS10`) 与盈亏平衡通胀预期 (`T10YIE`)、CME FedWatch 降息/加息路径。
   - 规律：正常通胀/信用稳定期，黄金与 10Y TIPS 实际利率呈显著负相关；**但当主权债务/地缘信用冲击占主导时，黄金会脱离实际利率走出“高利率下照涨”的新体制**。
2. **美元信用与美国财政赤字（中长期主轴）：**
   - 核心指标：美元指数 (`DXY`)、美国联邦财政赤字占 GDP 比重、美债利息支出占财政收入比重、全球外汇储备中美元占比变化。
3. **全球央行购金（结构性底部托盘）：**
   - 核心指标：世界黄金协会（WGC）季度全球央行净购金量、**中国央行（PBOC）月度黄金储备增减公告**、新兴市场央行（波兰、印度、土耳其等）持续购金节奏。
   - 逻辑：央行购金对价格不敏感，是黄金中长期回撤的“硬底”——**只要央行购金未系统性逆转，黄金大跌后具备强支撑**。
4. **地缘政治与贸易关税冲击（事件脉冲与风险溢价）：**
   - 核心指标：中东/俄乌冲突升级、美国关税（如 232/301 条款）与金融制裁风险、原油价格与全球避险指数（VIX）。
   - **重要纪律：** 地缘突发冲突引发的脉冲式暴涨极易在 3–10 个交易日内回吐，必须区分**一次性情绪脉冲**与**改变全球外汇储备结构的长期制裁冲击**。
5. **资金持仓与交易拥挤度（短中期择时与防回撤核心）：**
   - 核心指标：全球最大黄金 ETF **SPDR GLD 持仓吨数变化**、**CFTC COMEX 黄金管理基金（Managed Money）净多头持仓分位数**、**上海金（AU9999）相对伦敦金（XAU/USD）折溢价**（反映中国本土实物买盘强弱）。
   - 防回撤铁律：当 CFTC 净多头处于 **>85% 历史拥挤分位** 且 20 日均线乖离率过大时，切忌追高，极易遭遇美元反弹引发的 `-5% ~ -12%` 获利踩踏。
6. **人民币汇率与内外盘工具选择（针对中国投资者）：**
   - 买 **沪金 / A 股黄金 ETF（如 `518880`）** 实际同时持有 **`伦敦金(USD) + 美元兑人民币(USD/CNY)`** 双重敞口：人民币贬值时沪金抗跌/超涨，人民币大幅升值时沪金跑输外盘。
   - **黄金实物/ETF vs 黄金矿业股（如紫金/山东黄金）：** 黄金股叠加股市大盘 Beta 与矿企成本/品位/地缘风险，波动率是金价的 2–3 倍，想做纯粹宏观避险必须用 **黄金 ETF / 伦敦金**，不能把黄金股等同于黄金。

---

## 二、标准分析输出与风控纪律

1. **必须先判定当前黄金所处的“主导定价体制”：**
   - 体制 A：美联储宽松 / 实际利率下行驱动；
   - 体制 B：央行购金 + 财政/地缘信用对冲驱动；
   - 体制 C：高拥挤度获利了结 / 强美元压制回撤期。
2. **历史异动必配当日宏观新闻：** 凡金价单日涨跌 ≥ ±2%（黄金 2% 即相当于股票 6%–8% 异动），必须匹配当日美联储官员讲话、美国 CPI/非农/PCE 数据、地缘突发事件或 PBOC 购金数据。
3. **接入 `src/framework/risk_engine.py`：** 对黄金趋势/均值回归策略做严格样本外回测与最大回撤控制（目标年化波动率 `10%–15%`，硬回撤熔断 `-8%`）。

---

## 三、已核验的零鉴权开源数据源（可直接接入每日自动化脚本）

| 维度 | 零鉴权接口 / 标的 | 防踩坑说明 |
|---|---|---|
| **美债实际利率 & 美元宏观** | FRED Direct CSV: `https://fred.stlouisfed.org/graph/fredgraph.csv?id=DFII10,DGS10,T10YIE,DTWEXBGS,DFF` | 单次拉取 10Y TIPS 实际利率、10Y 名义利率、通胀预期、广义美元指数、联邦基金利率；将 `"."` 替换为 `NaN` |
| **COMEX / 沪金 / 上海金** | 东财 `push2his`：`101.GC00Y` (COMEX金)、`113.aum` (沪金主连)、`118.AU9999` (上海金现) | 可直接每日计算“上海金相对外盘实物溢价” |
| **海外云端备份源** | Naver Market Index JSON (`CMDT_GC` 黄金、`FX_USDX` 美元指数) | 免鉴权且对 GitHub Actions 友好 |
| **CFTC 持仓拥挤度** | CFTC Socrata SODA API (`72hh-3qpy` / `kh3c-gbw2`, `commodity_name=GOLD`) | 周二持仓于周五 15:30 ET 披露，回测信号必须对齐至**次周一 T+1**，严禁未来函数 |
| **全球央行储备** | IMF IFS SDMX API / DBnomics (`IMF/IFS/...`) + PBOC 月度公告 | WGC 无公开 REST API，底层官方储备数据均源于 IMF IFS |
