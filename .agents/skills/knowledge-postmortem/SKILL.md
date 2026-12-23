---
name: knowledge-postmortem
description: >-
  End-of-task compounding memory workflow to record verified data tools, API pitfalls,
  accounting traps, market playbooks, and timestamped predictions into the project
  knowledge base (or via the fin-memory MCP server). Use after completing any major
  financial research, debugging, or backtesting task.
---

# 任务复盘、知识沉淀与胜率校准 SOP

每次完成一项金融研究、数据采集或回测任务后，执行以下 4 步沉淀（优先调用 `fin-memory` MCP Server 工具，也可直接更新 `knowledge/` 文件）：

1. **沉淀踩坑经验 (`knowledge/pitfalls.jsonl`)：**
   - 记录本次遇到的任何接口失效、限流、海外 IP 拦截、财报口径陷阱、旧闻时间陷阱、复权/汇率/ADR 换算陷阱；
   - 字段规范：`date`, `market`, `topic`, `symptom`, `root_cause`, `solution`, `severity`。
2. **更新已验证工具库 (`knowledge/tools_registry.json`)：**
   - 登记本次实测通过或已失效的开源 GitHub 仓库、免费 API、网页端点，注明实测日期与鉴权/限流情况。
3. **登记可验证预测账本 (`knowledge/predictions_ledger.jsonl`)：**
   - 将本次给出的明确方向、情景区间与证伪条件落盘，包含到期复盘日期（如 1 个月/3 个月后）；
   - 下次任务若发现有到期预测，自动拉取真实收盘价评分（Hit / Miss / Partial）并更新累计真实胜率！
4. **提炼跨市场规律 (`knowledge/market_playbooks.md`)：**
   - 将经数据实证反复验证的市场规律（例如“高 ADR 溢价均值回归”、“回购真空期斜率翻倍”、“A 股扣非与现金流背离排雷”）沉淀为简明规则，供未来任务直接调用。
