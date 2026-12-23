---
name: quant-validation-and-risk
description: >-
  Walk-Forward out-of-sample (OOS) backtesting, anti-overfitting validation, and
  maximum-drawdown (MDD) risk control workflow using src/framework/risk_engine.py.
  Use whenever testing trading signals, combining factors, calibrating prediction win
  rates, or designing drawdown-controlled allocation rules.
---

# 防过拟合样本外回测与最大回撤风控 SOP

## 核心认知边界

金融市场信噪比极低，**“样本内过度拟合”只会带来极高的实盘亏损风险**。真正可持续的高胜率与低回撤来自：
1. **逻辑先于拟合：** 每个因子必须有清晰经济学或资金行为机制（如筹码流出、回购托底、估值安全边际、财报现金流质量）；
2. **严格样本外验证（Walk-Forward OOS）：** 只能用历史滚动窗口训练/定阈值，在未来未见样本上测试；
3. **风控优先于预测：** 胜率 55%–62% 配合严格波动率目标仓位 + 硬回撤熔断，长期表现远胜追求虚幻的“90% 预测胜率”。

## 标准执行步骤

1. **数据对齐与防未来函数检查：**
   - 确认所有特征均使用截至 $t$ 日收盘已知信息，交易执行统一在 $t+1$ 日（禁止用当日收盘价算信号又按当日收盘价成交）。
2. **调用风控回测引擎：**
   - 运行 `src/framework/risk_engine.py`（或调用 MCP 工具 `evaluate_strategy_risk`），传入市场类型（`CN_ASHARE` / `KR` / `US`）、信号列、目标年化波动率（如 `15%–20%`）与硬性最大回撤熔断线（如 `-10%` 或 `-12%`）。
3. **必须报告的 6 项硬核指标：**
   - 样本外累计收益 vs 基准买入持有（Buy & Hold）
   - 样本外最大回撤 (MDD) vs 基准最大回撤
   - 夏普比率 (Sharpe) & 卡玛比率 (Calmar = 年化收益 / |MDD|)
   - 交易胜率 (Win Rate) & 盈亏比 (Profit Factor)
   - 真实交易成本拖累（手续费 + 印花税 + 滑点）
   - 风险暴露比例（仓位在场时间占比）
4. **拒绝过拟合红线：**
   - 单标的样本 < 60 个交易日或交易笔数 < 15 笔时，禁止宣称“统计显著高胜率”；
   - 参数敏感性测试：将核心窗口参数微调 ±20%，若绩效断崖式崩溃，判定为过拟合，直接废弃。
